import logging
import os

try:
    import redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry
except ImportError:
    redis = None

logger = logging.getLogger(__name__)


def get_redis_client():
    """
    创建并返回一个 Redis 客户端。
    连接参数取自环境变量，并带有默认值。
    """
    if redis is None:
        return None
    redis_host = os.getenv("REDIS_HOST", "localhost")
    redis_port = int(os.getenv("REDIS_PORT", 6379))
    try:
        # decode_responses=True 使客户端返回字符串而不是字节。
        # 连不上是很常见的情况（本地没起 Redis），必须快速失败：
        # 默认的退避重试会白等 4 秒，用户只看到界面迟迟不出来。
        client = redis.Redis(
            host=redis_host,
            port=redis_port,
            db=0,
            decode_responses=True,
            socket_connect_timeout=0.5,
            socket_timeout=1.0,
            retry=Retry(NoBackoff(), 0),
        )
        client.ping()  # 检查连接是否可用
        return client
    except Exception as e:
        # 降级到本地文件存储是正常路径，不需要 emoji 也不需要堆栈
        logger.debug("Redis 不可用（%s:%s）：%s；已降级为本地存储", redis_host, redis_port, e)
        return None


# 用于整个应用程序的全局客户端实例。
# 这避免了每次都创建一个新连接。
redis_client = get_redis_client()
