"""
JWT（JSON Web Token）登录通行证签发与解析工具模块

什么是 JWT？（大白话）
- 就像游乐园手环/电子工牌：登录成功时后端用“只有服务器知道的密钥（JWT_SECRET_KEY）”盖章签发一串加密签名文本；
- 前端每次发请求都把这串 Token 放在请求头里亮出来；
- 后端拿到后用同一把密钥验章——如果没被篡改且没过期，就能直接认出你是谁（user_id），不需要在服务器内存里存 Session！

JWT 字符串由点号分隔的三段组成：Header（算法信息）.Payload（携带的数据，如 user_id 和过期时间）.Signature（防伪签名）
注意：Payload 只是 Base64 编码，任何人都能解码看到内容，所以绝对不要把密码等敏感信息放进 JWT！
"""

from datetime import datetime, timedelta, timezone

import jwt

from app.config import settings


def create_access_token(user_id: int, token_version: int = 1) -> str:
    """
    为登录成功的用户签发一个带过期时间与会话版本号（tv）的 JWT Token。

    参数：
        user_id: 数据库中用户的主键 ID
        token_version: 用户当前的 token_version（改密/重置密码/退出登录时递增，立即废除旧 Token！）
    返回：
        签发好的 JWT 字符串（形如 "eyJhbGciOi..."）
    """
    # 计算过期时间：必须使用 UTC 标准时间（timezone.utc），避免服务器本地时区与 PyJWT 校验标准不一致导致提前过期
    expire = datetime.now(timezone.utc) + timedelta(hours=settings.JWT_EXPIRE_HOURS)

    # payload（载荷）：要写进电子工牌的信息
    # - "user_id"：自定义字段，用来记住是谁登录的
    # - "tv"：token_version，鉴权时与数据库 users.token_version 核对，不一致即强制失效
    # - "exp"：JWT 官方固定保留字段名（Expiration Time），不能乱改名；PyJWT 解析时会自动校验是否已超过这个时间
    payload = {
        "user_id": user_id,
        "tv": token_version,
        "exp": expire,
    }

    # 使用 .env 中的密钥和算法（HS256）生成防伪签名并拼成最终 Token 字符串
    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_access_token(token: str) -> dict:
    """
    校验并解析客户端传来的 JWT Token。

    参数：
        token: 前端请求头中提取出的 JWT 字符串
    返回：
        解析后的 payload 字典（例如 {"user_id": 1, "exp": 1765000000}）
    异常：
        如果 Token 已过期（ExpiredSignatureError）、被篡改或格式非法（InvalidTokenError），PyJWT 会自动抛出异常
    """
    # 注意 algorithms 参数必须传列表（如 ["HS256"]），这是 PyJWT 安全规范，防止“算法降级攻击”
    return jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )
