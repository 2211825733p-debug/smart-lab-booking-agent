"""
密码哈希与校验工具模块
核心安全原则：数据库里绝不能存明文密码！
bcrypt 特点：
1. 单向不可逆：只能把明文变成乱码（哈希），无法从乱码反推原密码
2. 随机加盐（gensalt）：哪怕两个人都设密码 "123456"，加密出来的哈希也完全不同，防止彩虹表撞库
"""

import bcrypt


def hash_password(password: str) -> str:
    """
    将明文密码加密为 bcrypt 哈希字符串（用于注册、初始化账号、修改密码）。

    参数：
        password: 用户输入的明文密码（str）
    返回：
        可直接写入 MySQL 的 UTF-8 哈希字符串（形如 "$2b$12$..."）
    """
    # 1. bcrypt 库只接收字节串（bytes），所以先用 .encode("utf-8") 把字符串转成 bytes
    # 2. bcrypt.gensalt() 每次调用都会生成一段随机盐值并混入计算
    hashed_bytes = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    # 3. 存数据库需要普通字符串，再用 .decode("utf-8") 转回 str
    return hashed_bytes.decode("utf-8")


def verify_password(password: str, hashed_password: str) -> bool:
    """
    校验用户输入的明文密码与数据库里的哈希值是否匹配（用于登录、改密校验原密码）。
    注意：bcrypt 不是“把密文解密成明文再比对”，而是用哈希里自带的盐重新算一次再对比。

    参数：
        password: 用户刚输入的明文密码
        hashed_password: 数据库里取出的 bcrypt 哈希字符串
    返回：
        True=密码正确，False=密码错误或哈希格式异常
    """
    if not password or not hashed_password:
        return False
    try:
        # 两个参数都必须先转成 utf-8 字节串再交由 bcrypt.checkpw 比对
        return bcrypt.checkpw(password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        # 兜底保护：如果数据库里被手动填入了明文或损坏的字符串，checkpw 会抛 ValueError，
        # 捕获后返回 False，避免接口直接报 500 内部错误
        return False
