# FastAPI 后端生产镜像（Python 3.12 Slim）
FROM python:3.12-slim

WORKDIR /app

# 禁用缓冲输出，确保容器日志实时可见
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/app/data/hf_cache

# 先通过 PyTorch 官方 CPU 源安装纯 CPU 版 torch，避免 Linux 容器拉取体积庞大的 CUDA 依赖，
# 同时利用独立镜像层缓存加速后续构建，且完整保留本地 sentence-transformers + BGE RAG 能力
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch

# 再安装其余后端依赖（sentence-transformers 将直接复用上方已安装的 CPU 版 torch）
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 拷贝后端业务源码、知识库 Markdown 与初始化脚本
COPY app ./app
COPY data/kb ./data/kb
COPY init_admin.py init_demo_data.py ./

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
