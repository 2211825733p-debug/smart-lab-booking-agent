"""
安全与认证自动化回归测试（backend/tests/test_security_and_auth.py）
覆盖审计项：
1. 生产环境默认密钥/数据库口令启动拦截（审计 #3）
2. bcrypt UTF-8 72 字节中文密码校验防 500
3. token_version 会话吊销：退出登录 / 改密 / 管理员重置密码后旧 JWT 立即 401（审计 #6）
4. 公开静态目录 /uploads 仅允许图片后缀与图片 MIME 类型（审计 #2）
"""

import json
import threading
import uuid

import pytest

from app.config import Settings, UPLOAD_DIR, validate_runtime_security
from app.database import SessionLocal
from app.models.user import User
from app.services import auth_service
from tests.conftest import asgi_raw_request, asgi_request, login_and_get_token


def test_prod_runtime_security_rejects_default_secrets():
    """生产模式下若仍使用默认 JWT 密钥或过短密钥，必须直接抛 RuntimeError 拒绝启动。"""
    bad_cfg = Settings(APP_ENV="prod", JWT_SECRET_KEY="dev-secret-key-change-me")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_runtime_security(bad_cfg)

    good_cfg = Settings(
        APP_ENV="prod",
        JWT_SECRET_KEY="A" * 40,
        DATABASE_URL="mysql+pymysql://prod_user:StrongPass!99@10.0.0.5:3306/lab_agent",
    )
    validate_runtime_security(good_cfg)


def test_bcrypt_utf8_72_byte_chinese_password_rejected_with_422():
    """25 个汉字在 UTF-8 下占 75 字节（>72），必须由 Pydantic 返回 422 而非触发 bcrypt 500。"""
    _, _, body = asgi_request(
        "POST",
        "/api/auth/register",
        {"username": f"u_{uuid.uuid4().hex[:8]}", "password": "密" * 25, "name": "测试"},
    )
    assert body["code"] == 422


def test_jwt_revocation_on_logout_password_change_and_admin_reset():
    """验证 token_version 机制：退出登录、修改密码、管理员重置密码均会令旧 JWT 瞬间失效。"""
    uname = f"sec_{uuid.uuid4().hex[:8]}"
    created_user_id: int | None = None
    try:
        # 注册临时测试学生账号
        _, _, reg = asgi_request(
            "POST",
            "/api/auth/register",
            {"username": uname, "password": "init_pass_123", "name": "安全测试学生"},
        )
        assert reg["code"] == 200, reg
        created_user_id = reg["data"]["id"]

        # 1. 登录后主动退出登录 -> 旧 Token 立刻 401！
        token1 = login_and_get_token(uname, "init_pass_123")
        _, _, me_ok = asgi_request("GET", "/api/user/me", token=token1)
        assert me_ok["code"] == 200

        _, _, logout_res = asgi_request("POST", "/api/auth/logout", token=token1)
        assert logout_res["code"] == 200

        st_after_logout, _, body_after_logout = asgi_request("GET", "/api/user/me", token=token1)
        assert st_after_logout == 401 and body_after_logout["code"] == 401

        # 2. 重新登录后修改密码 -> 改密前的 Token 立刻 401！
        token2 = login_and_get_token(uname, "init_pass_123")
        _, _, pwd_res = asgi_request(
            "PUT",
            "/api/user/password",
            {"old_password": "init_pass_123", "new_password": "new_pass_456"},
            token=token2,
        )
        assert pwd_res["code"] == 200

        st_after_pwd, _, _ = asgi_request("GET", "/api/user/me", token=token2)
        assert st_after_pwd == 401

        # 3. 用新密码登录，再由管理员一键重置密码 -> 旧 Token 再次立刻 401！
        token3 = login_and_get_token(uname, "new_pass_456")
        admin_token = login_and_get_token("admin", "admin123")
        _, _, reset_res = asgi_request(
            "PUT", f"/api/user/{created_user_id}/reset-password", token=admin_token
        )
        assert reset_res["code"] == 200

        st_after_reset, _, _ = asgi_request("GET", "/api/user/me", token=token3)
        assert st_after_reset == 401

        # 4. 5 线程并发吊销（logout）：验证数据库原子自增 token_version = token_version + 1 无丢失更新！
        db_before = SessionLocal()
        try:
            u_before = db_before.get(User, created_user_id)
            start_tv = u_before.token_version
        finally:
            db_before.close()

        barrier = threading.Barrier(5)

        def concurrent_logout():
            db_t = SessionLocal()
            try:
                u_t = db_t.get(User, created_user_id)
                barrier.wait()
                auth_service.logout(db_t, u_t)
            finally:
                db_t.close()

        threads = [threading.Thread(target=concurrent_logout) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        db_after = SessionLocal()
        try:
            u_after = db_after.get(User, created_user_id)
            assert u_after.token_version == start_tv + 5, (
                f"期望原子自增 5 次达到 {start_tv + 5}，实际 {u_after.token_version}"
            )
        finally:
            db_after.close()
    finally:
        if created_user_id is not None:
            db = SessionLocal()
            try:
                db.query(User).filter(User.id == created_user_id).delete(synchronize_session=False)
                db.commit()
            finally:
                db.close()


def test_public_upload_only_allows_images():
    """验证 /api/files/upload 拒绝 PDF 等非图片文件与伪造 MIME，仅允许合法图片上传。"""
    token = login_and_get_token("student", "123456")
    boundary = "----TestBoundary7MA4YWxkTrZu0gW"

    def build_multipart(filename: str, content_type: str, data: bytes) -> bytes:
        return (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode("utf-8")

    # 1. PDF 文件必须被拒绝（防止私有文档进公开 /uploads 目录）
    _, _, pdf_raw = asgi_raw_request(
        "POST",
        "/api/files/upload",
        body_bytes=build_multipart("secret.pdf", "application/pdf", b"%PDF-1.4 dummy"),
        content_type=f"multipart/form-data; boundary={boundary}",
        token=token,
    )
    assert json.loads(pdf_raw)["code"] == 400, pdf_raw

    # 2. 伪造 .png 后缀 + 伪造 image/png MIME，但实际内容为非图片字节 -> 魔数校验必须 400 拦截！
    _, _, spoof_raw = asgi_raw_request(
        "POST",
        "/api/files/upload",
        body_bytes=build_multipart("evil.png", "image/png", b"MZ\x90\x00not_a_real_png_script"),
        content_type=f"multipart/form-data; boundary={boundary}",
        token=token,
    )
    spoof_json = json.loads(spoof_raw)
    assert spoof_json["code"] == 400 and "伪造" in spoof_json["message"], spoof_json

    # 2.5 后缀与 MIME 交叉错配（.jpg 配 image/png）-> 严格配对校验必须 400 拦截！
    _, _, mismatch_raw = asgi_raw_request(
        "POST",
        "/api/files/upload",
        body_bytes=build_multipart("cross.jpg", "image/png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16),
        content_type=f"multipart/form-data; boundary={boundary}",
        token=token,
    )
    assert json.loads(mismatch_raw)["code"] == 400, mismatch_raw

    # 3. 合法 PNG（真实 PNG 文件头魔数）上传成功并清理磁盘测试文件
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    _, _, png_raw = asgi_raw_request(
        "POST",
        "/api/files/upload",
        body_bytes=build_multipart("avatar.png", "image/png", png_bytes),
        content_type=f"multipart/form-data; boundary={boundary}",
        token=token,
    )
    png_json = json.loads(png_raw)
    assert png_json["code"] == 200, png_json
    saved_file = UPLOAD_DIR / png_json["data"]["disk_name"]
    try:
        assert saved_file.exists()
    finally:
        saved_file.unlink(missing_ok=True)


def test_health_endpoint_checks_real_database():
    """验证 /api/health 执行真实 MySQL SELECT 1 探活并返回 database=connected。"""
    st, _, body = asgi_request("GET", "/api/health")
    assert st == 200 and body["code"] == 200
    assert body["data"]["database"] == "connected"
