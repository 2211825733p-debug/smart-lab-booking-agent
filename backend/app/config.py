"""
全局配置加载模块
作用：
1. 基于 pydantic-settings 自动读取 backend/.env 中的环境变量
2. 集中定义文件上传目录（位于 D 盘项目 backend/uploads 下）、大小上限与后缀白名单
"""

import os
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

    # 大模型 API 配置（第 20 章新增，兼容任何 OpenAI 协议服务商：DeepSeek / 通义千问 / 智谱 / 硅基流动等）
    # 设为默认空串而非必填，避免未填 Key 时整个后端启动崩溃，改在真正调 AI 接口时给出清晰中文引导
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = "https://api.deepseek.com/v1"
    LLM_MODEL: str = "deepseek-chat"
    LLM_TIMEOUT: float = 60.0

    # RAG 向量知识库与本地 HuggingFace 模型缓存配置（第 22 章新增，严格落盘 D 盘不占 C 盘！）
    HF_HOME: str = r"D:\cache\hf"
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-small-zh-v1.5"

    # 指定从后端根目录的 .env 文件读取配置，忽略暂未定义的额外配置项
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


# 全局配置单例
settings = Settings()

# 强制在任何 HuggingFace / sentence-transformers 库导入前绑定 D 盘缓存目录，杜绝误写 C 盘！
os.environ.setdefault("HF_HOME", settings.HF_HOME)

# ==================== RAG 知识库路径常量（第 22 章新增） ====================
# 原始规章制度 Markdown 文档目录（D:\projects\my-lab-agent\backend\data\kb）
KB_DIR = BASE_DIR / "data" / "kb"
# ChromaDB 持久化向量库目录（D:\projects\my-lab-agent\backend\data\chroma，不提交 Git）
CHROMA_DIR = BASE_DIR / "data" / "chroma"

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
