r"""
RAG 实验室规章制度向量知识库服务（KB Service · 第 22 章核心！）

大白话理解 RAG（Retrieval-Augmented Generation，检索增强生成）：
1. 痛点：通用大模型根本不知道“我们学校化学实验室能不能带零食”、“过期未审核预约怎么处理”
   这类私有内部规章制度，直接问它就会一本正经地胡说八道（幻觉）。
2. 做法（两步走）：
   - 【离线入库】：把 `backend/data/kb/*.md` 里的规章制度文档，用本地中文向量模型
     `BAAI/bge-small-zh-v1.5` 转成 512 维数字向量，持久化存进本地 `ChromaDB` 向量数据库；
   - 【在线检索】：用户每次提问时，把问题也转成向量，在 ChromaDB 里按**余弦相似度**找出最相关的
     Top-K 文档片段，拼进大模型的 `system` 提示词里——让大模型“照着开卷资料回答”，消灭幻觉！

🔥 相比原版课程的 5 大工程升级：
1. 强制绑定 D 盘 `HF_HOME`（`D:\cache\hf`）并优先离线加载本地已缓存模型，秒级启动绝不写 C 盘；
2. 显式指定 `hnsw:space = "cosine"`，相似度公式精确为 `1.0 - cosine_distance`（而非模糊的 L2 变换）；
3. 按 BGE 官方最佳实践给短查询追加指令前缀 `"为这个句子生成表示以用于检索相关文章："`，显著提升中文召回率；
4. 基于文件 MD5 哈希做**增量同步**：修改或新增 `.md` 文档重启即自动 `upsert`，删除文档自动 `delete`，
   彻底解决原版 `if col.count() == 0:` 改完文档死活不生效的大坑！
5. 双重检查线程锁 + 供 `lifespan` 通过 `asyncio.to_thread(warmup)` 预热，既线程安全又不卡事件循环。
"""

import hashlib
import logging
import threading
from typing import Any

import chromadb
from chromadb.api.models.Collection import Collection
from chromadb.utils import embedding_functions

from app.config import CHROMA_DIR, KB_DIR, settings

logger = logging.getLogger("uvicorn.error")

# BGE 中文向量模型官方推荐的短查询检索指令前缀（文档入库时不加，仅查询时加）
BGE_QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："

# 各模型使用独立的余弦索引，避免查询向量与旧模型的文档向量混用。
COLLECTION_PREFIX = "lab_kb_cosine"

# 全局懒加载单例与初始化互斥锁
_init_lock = threading.Lock()
_collection: Collection | None = None
_embedding_fn: Any = None


def _file_md5(content: str) -> str:
    """计算文档内容的 MD5 摘要，用于判断知识库文件是否有改动。"""
    return hashlib.md5(content.encode("utf-8")).hexdigest()


def get_embedding_fn():
    r"""
    懒加载本地中文向量化模型（BAAI/bge-small-zh-v1.5，512 维）。
    优先以 `local_files_only=True` 从 D 盘 `D:\cache\hf` 秒速离线加载，
    若本机确实尚未缓存，再自动回退在线下载到 D 盘缓存目录。
    """
    global _embedding_fn
    if _embedding_fn is not None:
        return _embedding_fn

    model_name = settings.EMBEDDING_MODEL_NAME
    try:
        _embedding_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=model_name,
            normalize_embeddings=True,
            local_files_only=True,
        )
        logger.info("已从本地缓存（HF_HOME=%s）离线加载向量模型：%s", settings.HF_HOME, model_name)
    except Exception:
        logger.info("本地未命中缓存，开始下载向量模型到 %s：%s", settings.HF_HOME, model_name)
        _embedding_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=model_name,
            normalize_embeddings=True,
        )
    return _embedding_fn


def _sync_kb_documents(col: Collection) -> None:
    """
    按文件内容 MD5 与 ChromaDB 做增量同步：
    - 新增或内容发生变化的 `.md` 文件 -> 自动 upsert 重新向量化入库；
    - 磁盘上已删除的 `.md` 文件 -> 自动从向量库移除；
    - 未发生任何变化的文件 -> 跳过，0 额外计算开销！
    """
    existing = col.get(include=["metadatas"])
    existing_ids = existing.get("ids") or []
    existing_metas = existing.get("metadatas") or []
    existing_md5_map: dict[str, str] = {
        doc_id: (meta or {}).get("md5", "")
        for doc_id, meta in zip(existing_ids, existing_metas)
    }

    disk_ids: set[str] = set()
    upsert_ids: list[str] = []
    upsert_docs: list[str] = []
    upsert_metas: list[dict[str, str]] = []

    for path in sorted(KB_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8").strip()
        if not text:
            continue
        doc_id = path.stem
        disk_ids.add(doc_id)
        md5 = _file_md5(text)
        # 仅当新文档或内容哈希发生变化时才重新算向量
        if existing_md5_map.get(doc_id) != md5:
            upsert_ids.append(doc_id)
            upsert_docs.append(text)
            upsert_metas.append({"source": path.name, "md5": md5})

    # 清理已被删除的旧文档向量
    removed_ids = [doc_id for doc_id in existing_ids if doc_id not in disk_ids]
    if removed_ids:
        col.delete(ids=removed_ids)
        logger.info("RAG 知识库已清理已删除文档：%s", removed_ids)

    if upsert_ids:
        col.upsert(ids=upsert_ids, documents=upsert_docs, metadatas=upsert_metas)
        logger.info("RAG 知识库已增量更新 %d 篇文档：%s", len(upsert_ids), upsert_ids)


def get_collection() -> Collection:
    """
    线程安全地获取（或初始化）ChromaDB 持久化集合，并自动与 `data/kb/*.md` 同步。
    """
    global _collection
    if _collection is not None:
        return _collection

    with _init_lock:
        # 双重检查：避免多个并发请求同时进来重复初始化
        if _collection is not None:
            return _collection

        KB_DIR.mkdir(parents=True, exist_ok=True)
        CHROMA_DIR.mkdir(parents=True, exist_ok=True)

        client = chromadb.PersistentClient(path=str(CHROMA_DIR))
        model_key = hashlib.sha256(settings.EMBEDDING_MODEL_NAME.encode("utf-8")).hexdigest()[:16]
        # 显式指定余弦距离空间（hnsw:space=cosine），让 distance = 1 - cosine_similarity
        col = client.get_or_create_collection(
            name=f"{COLLECTION_PREFIX}_{model_key}",
            embedding_function=get_embedding_fn(),
            metadata={"hnsw:space": "cosine"},
        )
        _sync_kb_documents(col)
        _collection = col
        logger.info("ChromaDB 向量知识库就绪（共 %d 篇文档，目录：%s）", col.count(), CHROMA_DIR)
        return _collection


def warmup() -> None:
    """
    启动预热函数（由 FastAPI lifespan 放进线程池调用）：
    把模型加载、文档同步与首次向量检索的耗时付在服务启动阶段，避免第一个提问的用户干等几秒。
    """
    col = get_collection()
    if col.count() > 0:
        col.query(query_texts=[f"{BGE_QUERY_INSTRUCTION}实验室预约规则"], n_results=1)
        logger.info("RAG 向量模型与知识库预热完成")


def search_docs(
    query: str,
    top_k: int = 2,
    min_score: float = 0.45,
) -> list[dict[str, Any]]:
    """
    检索与用户问题最相关的知识库文档，返回结构化命中列表（含文件名、余弦相似度、正文）。

    参数：
        query: 用户原始提问
        top_k: 最多返回几篇最相关文档（默认 2 篇，避免塞入过多无关文本稀释注意力）
        min_score: 余弦相似度门槛（低于此值视为无关噪声直接丢弃，例如“今天天气怎么样”）
    """
    cleaned_query = (query or "").strip()
    if not cleaned_query or top_k <= 0:
        return []

    col = get_collection()
    total_docs = col.count()
    if total_docs == 0:
        return []

    # 小查询仍多取几个候选，同时允许调用方请求超过 5 篇文档。
    candidate_limit = min(max(5, top_k), total_docs)
    query_with_instruction = f"{BGE_QUERY_INSTRUCTION}{cleaned_query}"
    res = col.query(
        query_texts=[query_with_instruction],
        n_results=candidate_limit,
        include=["documents", "metadatas", "distances"],
    )

    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    distances = (res.get("distances") or [[]])[0]

    hits: list[dict[str, Any]] = []
    for doc, meta, dist in zip(docs, metas, distances):
        # 在 cosine 距离空间下：cosine_similarity = 1 - cosine_distance（范围约 0~1，越接近 1 越相关）
        score = round(1.0 - float(dist), 4)
        if score < min_score:
            continue
        source = (meta or {}).get("source") or "未知文档"
        hits.append({"source": source, "score": score, "content": doc})

    hits.sort(key=lambda item: item["score"], reverse=True)
    return hits[:top_k]


def search(query: str, top_k: int = 2, min_score: float = 0.45) -> str:
    """
    检索知识库并格式化为可直接拼接进大模型 System Prompt 的资料文本。
    若无命中（例如闲聊“你好”），返回空字符串，绝不强行注入噪声文档！
    """
    hits = search_docs(query=query, top_k=top_k, min_score=min_score)
    if not hits:
        return ""

    parts = [f"【资料来源：{hit['source']}（相关度 {hit['score']:.2f}）】\n{hit['content']}" for hit in hits]
    return "\n\n".join(parts)
