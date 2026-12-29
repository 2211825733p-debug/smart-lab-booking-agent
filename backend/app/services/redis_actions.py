"""待确认卡片的 Redis 共享存储实现（使用 WATCH/MULTI/EXEC 保证多实例下只能消费一次）。"""

from functools import lru_cache
import json

from app.common.exceptions import BusinessException

try:
    from redis import Redis
    from redis.exceptions import RedisError, WatchError
except ModuleNotFoundError:
    Redis = None  # type: ignore[assignment]

    class RedisError(Exception):
        """未安装 redis 可选依赖时的占位异常类。"""

    class WatchError(RedisError):
        """未安装 redis 可选依赖时的占位事务冲突异常。"""


@lru_cache(maxsize=1)
def client(url: str):
    """按 Redis URL 创建并缓存短超时客户端，避免故障时长时间拖住请求。"""
    if Redis is None:
        raise BusinessException("缺少 Redis 驱动，请安装 backend/requirements.txt", 503)
    return Redis.from_url(url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)


def key(action_id: str) -> str:
    """生成带版本前缀的待确认单 Redis 键名。"""
    return f"lab:pending:v1:{action_id}"


def store(url: str, record: dict, ttl: int) -> None:
    """使用 SET NX EX 原子写入待确认单，确保 ID 不冲突且按 TTL 自动过期。"""
    try:
        created = client(url).set(key(record["action_id"]), json.dumps(record), nx=True, ex=ttl)
    except (RedisError, ValueError) as err:
        raise BusinessException("确认服务暂不可用，请稍后重试", 503) from err
    if not created:
        raise BusinessException("确认单创建失败，请重新生成", 503)


def take(url: str, action_id: str, user_id: int, version: int):
    """
    通过 Redis 乐观锁（WATCH -> 核对归属与会话版本 -> MULTI/DELETE）原子消费确认单。
    他人越权返回 403 且不会删掉原用户的确认单；并发重复点击只有一个线程拿到记录。
    """
    name = key(action_id)
    try:
        with client(url).pipeline() as pipe:
            pipe.watch(name)
            value = pipe.get(name)
            if value is None:
                return None
            record = json.loads(value)
            if record["user_id"] != user_id:
                raise BusinessException("无权处理他人的待执行操作", 403)
            if record["token_version"] != version:
                return None
            pipe.multi()
            pipe.delete(name)
            return record if pipe.execute()[0] == 1 else None
    except WatchError:
        # 被另一个确认/放弃请求抢先消费，或等待期间已到期
        return None
    except (RedisError, ValueError, KeyError, TypeError) as err:
        raise BusinessException("确认服务暂不可用，请稍后重试", 503) from err
