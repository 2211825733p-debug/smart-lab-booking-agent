r"""
初始化默认测试账号脚本（第 05 节辅助脚本）
作用：在尚未开发注册接口前，向 MySQL 的 users 表写入默认管理员（admin）与学生（student）账号
用法（先填好 backend/.env 中的 MySQL 密码，并在 MySQL 创建 lab_agent 库，然后运行）：
    cd D:\projects\my-lab-agent\backend
    .\.venv\Scripts\python.exe init_admin.py
"""

import sys

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import AIReceipt, Equipment, Lab, Reservation, User  # noqa: F401
from app.utils.password import hash_password


def _guard_non_prod(allow_prod: bool = False) -> None:
    """生产环境禁止默认写入弱口令演示账号（admin/admin123、student/123456）。"""
    env = (settings.APP_ENV or "").strip().lower()
    if env in ("prod", "production") and not allow_prod:
        raise RuntimeError(
            "安全拦截：APP_ENV 为生产环境，拒绝初始化默认弱口令演示账号！"
            "请自行创建强口令管理员账号（或仅在受控演练时显式传入 --allow-prod）。"
        )


def init_default_users(*, allow_prod: bool = False) -> None:
    """自动建表并插入默认测试账号（已存在则跳过，支持重复运行）。"""
    _guard_non_prod(allow_prod=allow_prod)
    # 确保 users 表已创建
    Base.metadata.create_all(bind=engine)

    default_accounts = [
        ("admin", "admin123", "管理员", "admin"),
        ("student", "123456", "测试学生", "student"),
    ]

    with SessionLocal() as db:
        for username, raw_password, name, role in default_accounts:
            exists = db.query(User).filter(User.username == username).first()
            if exists:
                print(f"[跳过] 账号 '{username}' 已存在")
                continue

            # 使用 bcrypt 对密码加密后再入库
            user = User(
                username=username,
                password=hash_password(raw_password),
                name=name,
                role=role,
                status=1,
            )
            db.add(user)
            print(f"[创建成功] 账号: {username} | 初始密码: {raw_password} | 角色: {role}")

        db.commit()


if __name__ == "__main__":
    init_default_users(allow_prod="--allow-prod" in sys.argv[1:])
