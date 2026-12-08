# FastAPI 后端生产镜像（Python 3.12 Slim）
FROM python:3.12-slim

WORKDIR /app

# 禁用缓冲输出，确保容器日志实时可见
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/app/data/hf_cache

# 先安装依赖，充分利用 Docker 分层缓存
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 拷贝后端业务源码、知识库 Markdown 与初始化脚本
COPY app ./app
COPY data/kb ./data/kb
COPY init_admin.py init_demo_data.py ./

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
