r"""
初始化默认测试账号脚本（第 05 节辅助脚本）
作用：在尚未开发注册接口前，向 MySQL 的 users 表写入默认管理员（admin）与学生（student）账号
用法（先填好 backend/.env 中的 MySQL 密码，并在 MySQL 创建 lab_agent 库，然后运行）：
    cd D:\projects\my-lab-agent\backend
    .\.venv\Scripts\python.exe init_admin.py
"""

from app.database import Base, SessionLocal, engine
from app.models.user import User
from app.utils.password import hash_password


def init_default_users() -> None:
    """自动建表并插入默认测试账号（已存在则跳过，支持重复运行）。"""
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
    init_default_users()
