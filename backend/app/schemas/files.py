"""
文件上传模块的 Pydantic 响应数据结构（第 10 章）
作用：约定上传成功后返回给前端的文件元信息（原文件名、磁盘唯一名、字节大小、可访问 URL）
"""

from pydantic import BaseModel


class FileUploadResponse(BaseModel):
    """文件上传接口返回的 data 结构。"""

    # 用户电脑上的原始文件名（例如 "我的头像.png"）
    original_name: str
    # 服务器重命名后的唯一文件名（例如 "1765000000000_a1b2c3d4.png"），防止重名覆盖和路径穿越
    disk_name: str
    # 实际写入磁盘的文件大小（单位：字节）
    size: int
    # 前端可直接放进 <img :src="url"> 显示的相对访问路径（例如 "/uploads/xxx.png"）
    url: str
