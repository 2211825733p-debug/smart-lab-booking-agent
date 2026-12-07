"""
全局配置加载模块
作用：
1. 基于 pydantic-settings 自动读取 backend/.env 中的环境变量
2. 集中定义文件上传目录（位于 D 盘项目 backend/uploads 下）、大小上限与后缀白名单
"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# 定位后端项目根目录（D:\projects\my-lab-agent\backend）
BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """应用运行配置项，字段名与 .env 文件中的大写键名一一对应。"""

    # MySQL 数据库连接地址（PyMySQL 驱动）
    DATABASE_URL: str = "mysql+pymysql://root:123456@127.0.0.1:3306/lab_agent"

    # JWT 鉴权相关配置
    JWT_SECRET_KEY: str = "dev-secret-key-change-me"
    JWT_EXPIRE_HOURS: int = 24
    JWT_ALGORITHM: str = "HS256"

    # 指定从后端根目录的 .env 文件读取配置，忽略暂未定义的额外配置项
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


# 全局配置单例
settings = Settings()

# ==================== 文件上传相关常量（第 10 章新增） ====================
# 上传文件统一保存在 D 盘当前项目的 backend/uploads 目录中（绝不写 C 盘）
UPLOAD_DIR = BASE_DIR / "uploads"
# 启动导入配置时自动确保 uploads 目录存在（exist_ok=True 表示已存在不报错）
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# 单个文件最大允许 10MB（头像/封面图及常见文档完全够用；1024*1024 = 1MB）
MAX_FILE_SIZE = 10 * 1024 * 1024

# 后缀白名单（安全原则：只允许明确放行的扩展名，拒绝 .exe / .sh / .py / .html 等危险可执行文件）
ALLOWED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".zip",
}
