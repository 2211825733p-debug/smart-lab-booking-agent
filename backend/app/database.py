"""
数据库连接与 ORM 基类模块
作用：
1. 创建 SQLAlchemy 数据库引擎（engine）与会话工厂（SessionLocal）
2. 提供 FastAPI 依赖注入函数 get_db()，自动管理每次请求的数据库会话打开与关闭
3. 定义所有数据表的公共基类 Base（统一提供 id、create_time、update_time 字段）
"""

from collections.abc import Generator
from datetime import datetime

from sqlalchemy import DateTime, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.config import settings

# 创建数据库引擎：pool_pre_ping=True 可在取连接前自动探活，避免 MySQL 长时间空闲断连报错
engine = create_engine(settings.DATABASE_URL, pool_pre_ping=True)

# 创建数据库会话工厂：每次请求通过 SessionLocal() 获取独立会话，autoflush=False 避免查询前隐式刷新
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def get_db() -> Generator[Session, None, None]:
    """
    FastAPI 数据库会话依赖函数。
    用法：在接口参数中声明 db: Session = Depends(get_db)
    效果：请求进入时创建会话，接口执行完毕（无论成功或报错）都会在 finally 中安全关闭连接。
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class Base(DeclarativeBase):
    """所有 ORM 数据模型的公共基类，子类继承后自动拥有主键与创建/更新时间字段。"""

    # 主键 ID，自增；sort_order=-1 让建表时 id 排在最前面
    id: Mapped[int] = mapped_column(
        primary_key=True, autoincrement=True, comment="主键ID", sort_order=-1
    )
    # 记录创建时间：插入数据时自动写入当前时间
    create_time: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, comment="创建时间", sort_order=1
    )
    # 记录更新时间：插入及每次更新数据时自动刷新为当前时间
    update_time: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.now,
        onupdate=datetime.now,
        comment="更新时间",
        sort_order=2,
    )
