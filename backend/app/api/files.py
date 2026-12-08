"""
文件上传 API 路由模块（第 10 章）
接口路径：POST /api/files/upload
4 层安全防护：
1. 必须登录（Depends(get_current_user)），防止陌生人恶意刷爆硬盘
2. 后缀白名单校验（只允许图片与常见办公文档）
3. 边流式分块写入、边累计字节数校验大小上限（防止超大文件一次性读入内存导致 OOM 崩溃）
4. 时间戳 + UUID 重命名，同时用 os.path.basename 剥离路径前缀，彻底杜绝 ../../ 路径穿越攻击
"""

import asyncio
import os
from pathlib import Path
import time
import uuid

from fastapi import APIRouter, Depends, File, UploadFile

from app.common.exceptions import BusinessException
from app.common.response import Response
from app.config import (
    ALLOWED_EXTENSIONS,
    MAX_FILE_SIZE,
    UPLOAD_DIR,
)
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.files import FileUploadResponse

router = APIRouter(prefix="/files", tags=["文件管理"])

# 每次从上传流读取 64KB 写入磁盘，既省内存又高效
CHUNK_SIZE = 64 * 1024

# 扩展名与 MIME 类型严格一一配对表（防止 .jpg 配 image/png 等跨类型混搭）
EXT_TO_MIME: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def _matches_image_magic(ext: str, header: bytes) -> bool:
    """
    通过真实文件头魔数（Magic Bytes）验证字节内容与所宣称图片后缀一致（二轮审计加固 #2）：
    - JPEG: FF D8 FF
    - PNG : 89 50 4E 47 0D 0A 1A 0A
    - GIF : GIF87a / GIF89a
    - WebP: RIFF....WEBP
    彻底防止把可执行文件/脚本改名成 .png 并伪造 image/png MIME 绕过上传校验！
    """
    if ext in (".jpg", ".jpeg"):
        return header.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".gif":
        return header.startswith((b"GIF87a", b"GIF89a"))
    if ext == ".webp":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP"
    return False


@router.post("/upload", summary="上传公开图片（需登录，后缀 + MIME + 文件头魔数三重校验）")
async def upload_file(
    # UploadFile = File(...) 是 FastAPI 接收 multipart/form-data 文件表单的标准写法（需安装 python-multipart）
    file: UploadFile = File(...),
    # 必须登录才能上传，防匿名滥用
    current_user: User = Depends(get_current_user),
):
    """
    接收前端上传的图片并保存到 backend/uploads/ 目录，返回可直接访问的 /uploads/xxx 路径。
    """
    if not file.filename:
        raise BusinessException(message="上传文件名不能为空", code=400)

    # 1. 只取纯文件名（剥掉可能夹带的目录路径如 ../../evil.jpg），再提取小写后缀 + 非空 MIME 校验
    original_name = os.path.basename(file.filename)
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise BusinessException(
            message=f"公开图片上传仅支持 jpg/png/gif/webp 格式，不支持：{ext or '无后缀'}",
            code=400,
        )
    content_type = (file.content_type or "").strip().lower()
    expected_mime = EXT_TO_MIME.get(ext)
    if not content_type or content_type != expected_mime:
        raise BusinessException(
            message=f"文件内容类型（{content_type or '空'}）与扩展名 {ext} 不匹配",
            code=400,
        )

    # 2. 生成全站唯一磁盘文件名（毫秒时间戳 + 8 位随机十六进制 UUID + 原后缀），防同名覆盖
    disk_name = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}{ext}"
    save_path = UPLOAD_DIR / disk_name

    # 3. 流式分块读取：先累积至少 16 字节（或至 EOF）再校验文件头魔数，并用 to_thread 避免同步写盘阻塞事件循环
    total_size = 0
    header_checked = False
    head_buf = bytearray()
    try:
        with open(save_path, "wb") as f:
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total_size += len(chunk)
                if total_size > MAX_FILE_SIZE:
                    raise BusinessException(
                        message=f"文件过大，不能超过 {MAX_FILE_SIZE // 1024 // 1024}MB",
                        code=400,
                    )
                if not header_checked:
                    head_buf.extend(chunk)
                    if len(head_buf) >= 16:
                        if not _matches_image_magic(ext, bytes(head_buf[:16])):
                            raise BusinessException(
                                message="文件内容与图片格式不符（疑似伪造扩展名），拒绝上传",
                                code=400,
                            )
                        await asyncio.to_thread(f.write, bytes(head_buf))
                        head_buf.clear()
                        header_checked = True
                else:
                    await asyncio.to_thread(f.write, chunk)

            # 文件总大小在 1~15 字节之间时，在循环结束后补做魔数校验并落盘
            if not header_checked and head_buf:
                if not _matches_image_magic(ext, bytes(head_buf)):
                    raise BusinessException(
                        message="文件内容与图片格式不符（疑似伪造扩展名），拒绝上传",
                        code=400,
                    )
                await asyncio.to_thread(f.write, bytes(head_buf))
                head_buf.clear()
    except Exception:
        # 无论超限还是写入中途异常，都立刻删掉残留的半截文件，保持磁盘干净
        if save_path.exists():
            save_path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    if total_size == 0:
        save_path.unlink(missing_ok=True)
        raise BusinessException(message="不能上传空文件", code=400)

    # 4. 返回统一响应格式，url 会与 main.py 挂载的 /uploads 静态路由及前端 Vite 代理完美配合
    return Response.success(
        data=FileUploadResponse(
            original_name=original_name,
            disk_name=disk_name,
            size=total_size,
            url=f"/uploads/{disk_name}",
        ),
        message="上传成功",
    )
