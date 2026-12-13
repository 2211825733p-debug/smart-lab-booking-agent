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

    # 运行环境：dev（本地开发）/ prod（生产环境，缺强密钥或用默认口令将拒绝启动！）
    APP_ENV: str = "dev"
    # 空值仅适合本地单进程开发，Compose 默认使用 Redis。
    REDIS_URL: str = ""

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
    # 是否在后端启动后于后台异步预热 RAG 模型（设为 false 可延迟到首次检索时加载，避免离线/CI 冒烟触发外网下载）
    RAG_WARMUP_ON_STARTUP: bool = True

    # 指定从后端根目录的 .env 文件读取配置，忽略暂未定义的额外配置项
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


# 全局配置单例
settings = Settings()

DEFAULT_DEV_JWT_SECRET = "dev-secret-key-change-me"
DEFAULT_DEV_DB_URL = "mysql+pymysql://root:123456@127.0.0.1:3306/lab_agent"


def validate_runtime_security(cfg: Settings | None = None) -> None:
    """
    生产环境启动安全闸门（修复审计发现 #3）：
    当 APP_ENV=prod / production 时，禁止使用源码中可预测的默认 JWT 密钥、过短密钥或默认数据库口令，
    发现任何一项直接抛出 RuntimeError 阻止带病上线！
    """
    target = cfg or settings
    if (target.APP_ENV or "").strip().lower() not in ("prod", "production"):
        return

    secret = (target.JWT_SECRET_KEY or "").strip()
    if not secret or secret == DEFAULT_DEV_JWT_SECRET or len(secret) < 32:
        raise RuntimeError(
            "生产环境安全拦截：JWT_SECRET_KEY 未配置强随机密钥（长度须 >= 32 且不能为默认值）"
        )
    if (target.DATABASE_URL or "").strip() == DEFAULT_DEV_DB_URL:
        raise RuntimeError("生产环境安全拦截：禁止使用源码默认的开发数据库连接串")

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

# 公开静态目录 /uploads 后缀白名单（修复审计发现 #2）：
# 因为 /uploads 通过 StaticFiles 公开展示（仅用于用户头像、实验室封面、设备实拍图），
# 因此白名单严格收窄为公开图片格式，禁止把可能含敏感内容的 PDF / Office / ZIP 放入公开目录！
ALLOWED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
}

# 允许的图片 MIME 类型白名单（配合后缀做双层校验）
ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
}
