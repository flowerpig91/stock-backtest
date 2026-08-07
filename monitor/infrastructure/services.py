"""Redis-backed infrastructure behind cache/lock/queue capability interfaces.

Redis is optional.  With no REDIS_URL (or while Redis is unavailable), cache
operations become misses and queue/lock operations use process-local fallbacks.
MySQL remains the source of truth and application requests never fail merely
because Redis is down.
"""
from __future__ import annotations

import json
import logging
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator, Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from monitor import config

logger = logging.getLogger(__name__)


class CacheService(Protocol):
    def get_json(self, key: str) -> Any | None: ...
    def set_json(self, key: str, value: Any, ttl_seconds: int) -> bool: ...
    def delete(self, key: str) -> bool: ...


class DistributedLock(Protocol):
    @contextmanager
    def acquire(self, key: str, ttl_seconds: int = 60,
                blocking_timeout: float = 0) -> Iterator[bool]: ...


class JobQueue(Protocol):
    def enqueue(self, queue: str, payload: dict) -> str: ...
    def dequeue(self, queue: str, timeout_seconds: int = 0) -> dict | None: ...


class NullCacheService:
    def get_json(self, key: str) -> Any | None:
        return None

    def set_json(self, key: str, value: Any, ttl_seconds: int) -> bool:
        return False

    def delete(self, key: str) -> bool:
        return False


class LocalDistributedLock:
    """Single-process fallback; it does not claim cross-process guarantees."""
    def __init__(self):
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}

    @contextmanager
    def acquire(self, key: str, ttl_seconds: int = 60,
                blocking_timeout: float = 0) -> Iterator[bool]:
        del ttl_seconds
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        acquired = lock.acquire(
            blocking=blocking_timeout > 0,
            timeout=blocking_timeout if blocking_timeout > 0 else -1,
        ) if blocking_timeout > 0 else lock.acquire(blocking=False)
        try:
            yield acquired
        finally:
            if acquired:
                lock.release()


class LocalJobQueue:
    """Development fallback queue. Jobs are intentionally process-local."""
    def __init__(self):
        self._guard = threading.Lock()
        self._queues: dict[str, list[dict]] = {}

    def enqueue(self, queue: str, payload: dict) -> str:
        job = {"job_id": str(payload.get("job_id") or uuid.uuid4().hex), **payload}
        with self._guard:
            self._queues.setdefault(queue, []).append(job)
        return str(job["job_id"])

    def dequeue(self, queue: str, timeout_seconds: int = 0) -> dict | None:
        del timeout_seconds
        with self._guard:
            rows = self._queues.get(queue) or []
            return rows.pop(0) if rows else None


class RedisCacheService:
    def __init__(self, client):
        self.client = client

    def get_json(self, key: str) -> Any | None:
        try:
            raw = self.client.get(_key("cache", key))
            return json.loads(raw) if raw is not None else None
        except Exception as exc:  # noqa: BLE001
            _warn_once("Redis缓存读取失败，回源 MySQL", exc)
            return None

    def set_json(self, key: str, value: Any, ttl_seconds: int) -> bool:
        try:
            self.client.set(_key("cache", key), json.dumps(
                value, ensure_ascii=False, separators=(",", ":")), ex=ttl_seconds)
            return True
        except Exception as exc:  # noqa: BLE001
            _warn_once("Redis缓存写入失败，本次跳过缓存", exc)
            return False

    def delete(self, key: str) -> bool:
        try:
            return bool(self.client.delete(_key("cache", key)))
        except Exception as exc:  # noqa: BLE001
            _warn_once("Redis缓存删除失败", exc)
            return False


class RedisDistributedLock:
    _RELEASE_SCRIPT = (
        "if redis.call('get', KEYS[1]) == ARGV[1] then "
        "return redis.call('del', KEYS[1]) else return 0 end"
    )

    def __init__(self, client, fallback: LocalDistributedLock | None = None):
        self.client = client
        self.fallback = fallback or LocalDistributedLock()

    @contextmanager
    def acquire(self, key: str, ttl_seconds: int = 60,
                blocking_timeout: float = 0) -> Iterator[bool]:
        token = uuid.uuid4().hex
        redis_key = _key("lock", key)
        try:
            lock = self.client.lock(redis_key, timeout=ttl_seconds,
                                    blocking_timeout=blocking_timeout,
                                    thread_local=False)
            acquired = bool(lock.acquire())
        except Exception as exc:  # noqa: BLE001
            _warn_once("Redis锁不可用，降级为进程内锁", exc)
            with self.fallback.acquire(key, ttl_seconds, blocking_timeout) as acquired:
                yield acquired
            return
        try:
            yield acquired
        finally:
            if acquired:
                try:
                    lock.release()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Redis锁释放失败：%s", exc)


class RedisJobQueue:
    def __init__(self, client, fallback: LocalJobQueue | None = None):
        self.client = client
        self.fallback = fallback or LocalJobQueue()

    def enqueue(self, queue: str, payload: dict) -> str:
        job = {"job_id": str(payload.get("job_id") or uuid.uuid4().hex), **payload}
        try:
            self.client.rpush(_key("queue", queue), json.dumps(
                job, ensure_ascii=False, separators=(",", ":")))
            return str(job["job_id"])
        except Exception as exc:  # noqa: BLE001
            _warn_once("Redis队列不可用，降级为进程内队列", exc)
            return self.fallback.enqueue(queue, job)

    def dequeue(self, queue: str, timeout_seconds: int = 0) -> dict | None:
        try:
            redis_key = _key("queue", queue)
            if timeout_seconds > 0:
                row = self.client.blpop(redis_key, timeout=timeout_seconds)
                raw = row[1] if row else None
            else:
                raw = self.client.lpop(redis_key)
            return json.loads(raw) if raw is not None else None
        except Exception as exc:  # noqa: BLE001
            _warn_once("Redis队列读取失败，降级为进程内队列", exc)
            return self.fallback.dequeue(queue)


@dataclass
class _Services:
    cache: CacheService
    lock: DistributedLock
    queue: JobQueue
    client: Any | None = None


_services: _Services | None = None
_services_guard = threading.Lock()
_warned: set[str] = set()


def _key(capability: str, key: str) -> str:
    return f"{config.REDIS_KEY_PREFIX}:{capability}:{key}"


def _redis_url_with_db(url: str, db: int) -> str:
    """让独立 REDIS_DB 配置覆盖 URL 中可能携带的 DB。"""
    parsed = urlsplit(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.pop("db", None)
    if parsed.scheme in {"redis", "rediss"}:
        return urlunsplit((parsed.scheme, parsed.netloc, f"/{db}",
                           urlencode(query), parsed.fragment))
    # redis-py 的 unix URL 通过 query 参数指定 logical database。
    query["db"] = str(db)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path,
                       urlencode(query), parsed.fragment))


def _warn_once(message: str, exc: Exception) -> None:
    if message not in _warned:
        _warned.add(message)
        logger.warning("%s：%s", message, exc)


def _build_services() -> _Services:
    local_lock, local_queue = LocalDistributedLock(), LocalJobQueue()
    if not config.REDIS_URL:
        return _Services(NullCacheService(), local_lock, local_queue)
    try:
        import redis
        connection_url = _redis_url_with_db(config.REDIS_URL, config.REDIS_DB)
        client = redis.Redis.from_url(
            connection_url, decode_responses=True,
            socket_connect_timeout=config.REDIS_CONNECT_TIMEOUT_SECONDS,
            socket_timeout=config.REDIS_SOCKET_TIMEOUT_SECONDS,
            health_check_interval=30,
        )
        client.ping()
        logger.info("Redis已连接：%s（db=%d）",
                    config.REDIS_URL.split("@")[-1], config.REDIS_DB)
        return _Services(
            RedisCacheService(client),
            RedisDistributedLock(client, local_lock),
            RedisJobQueue(client, local_queue),
            client,
        )
    except Exception as exc:  # noqa: BLE001
        _warn_once("Redis初始化失败，使用无缓存/进程内降级实现", exc)
        return _Services(NullCacheService(), local_lock, local_queue)


def _get_services() -> _Services:
    global _services
    if _services is None:
        with _services_guard:
            if _services is None:
                _services = _build_services()
    return _services


def get_cache_service() -> CacheService:
    return _get_services().cache


def get_distributed_lock() -> DistributedLock:
    return _get_services().lock


def get_job_queue() -> JobQueue:
    return _get_services().queue


def redis_health() -> dict:
    if not config.REDIS_URL:
        return {"enabled": False, "status": "disabled"}
    services = _get_services()
    if services.client is None:
        return {"enabled": True, "status": "degraded"}
    try:
        services.client.ping()
        return {"enabled": True, "status": "ok"}
    except Exception:  # noqa: BLE001
        return {"enabled": True, "status": "degraded"}


def reset_services() -> None:
    """Reset singleton state after configuration changes in tests."""
    global _services
    with _services_guard:
        if _services and _services.client is not None:
            try:
                _services.client.close()
            except Exception:  # noqa: BLE001
                pass
        _services = None
        _warned.clear()
