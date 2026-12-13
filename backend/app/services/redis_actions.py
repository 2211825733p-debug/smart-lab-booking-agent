"""待确认卡片由 Redis 保存，使用 WATCH 保证两个应用实例只能消费一次。"""
from functools import lru_cache
import json

from redis import Redis
from redis.exceptions import RedisError, WatchError

from app.common.exceptions import BusinessException


@lru_cache(maxsize=1)
def client(url: str):
    return Redis.from_url(url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)


def key(action_id: str) -> str:
    return f"lab:pending:v1:{action_id}"


def store(url: str, record: dict, ttl: int):
    try:
        created = client(url).set(key(record["action_id"]), json.dumps(record), nx=True, ex=ttl)
    except (RedisError, ValueError) as err:
        raise BusinessException("确认服务暂不可用，请稍后重试", 503) from err
    if not created:
        raise BusinessException("确认单创建失败，请重新生成", 503)


def take(url: str, action_id: str, user_id: int, version: int):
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
        # 被另一个确认/放弃请求消费，或等待中到期。
        return None
    except (RedisError, ValueError, KeyError, TypeError) as err:
        raise BusinessException("确认服务暂不可用，请稍后重试", 503) from err
