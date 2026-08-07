from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from monitor.infrastructure.services import (
    LocalDistributedLock,
    LocalJobQueue,
    NullCacheService,
    RedisCacheService,
    RedisJobQueue,
    _redis_url_with_db,
)
from monitor.market_data.query_service import MarketDataQueryService


class RedisInfrastructureTests(unittest.TestCase):
    def test_redis_db_overrides_url_path(self):
        self.assertEqual(
            _redis_url_with_db("redis://user:pass@localhost:6379/0", 6),
            "redis://user:pass@localhost:6379/6",
        )

    def test_redis_db_preserves_url_options(self):
        self.assertEqual(
            _redis_url_with_db("rediss://localhost:6379/1?socket_timeout=2", 3),
            "rediss://localhost:6379/3?socket_timeout=2",
        )

    def test_null_cache_is_safe_miss(self):
        cache = NullCacheService()
        self.assertIsNone(cache.get_json("missing"))
        self.assertFalse(cache.set_json("key", {"price": 1}, 60))

    def test_redis_cache_serializes_json_with_ttl(self):
        client = Mock()
        client.get.return_value = '{"price":1.23}'
        cache = RedisCacheService(client)

        self.assertEqual(cache.get_json("quote"), {"price": 1.23})
        self.assertTrue(cache.set_json("quote", {"price": 1.24}, 90))
        args, kwargs = client.set.call_args
        self.assertIn("cache:quote", args[0])
        self.assertEqual(kwargs["ex"], 90)

    def test_local_lock_rejects_second_holder(self):
        locks = LocalDistributedLock()
        with locks.acquire("sync:1") as first:
            with locks.acquire("sync:1") as second:
                self.assertTrue(first)
                self.assertFalse(second)

    def test_local_queue_is_fifo(self):
        queue = LocalJobQueue()
        first = queue.enqueue("market", {"value": 1})
        second = queue.enqueue("market", {"value": 2})
        self.assertNotEqual(first, second)
        self.assertEqual(queue.dequeue("market")["value"], 1)
        self.assertEqual(queue.dequeue("market")["value"], 2)
        self.assertIsNone(queue.dequeue("market"))

    def test_redis_queue_uses_local_fallback_on_failure(self):
        client = Mock()
        client.rpush.side_effect = ConnectionError("down")
        queue = RedisJobQueue(client)
        job_id = queue.enqueue("market", {"code": "513100"})
        row = queue.dequeue("market")
        self.assertEqual(row["job_id"], job_id)
        self.assertEqual(row["code"], "513100")

    def test_query_service_reads_cache_before_mysql(self):
        cache = Mock()
        cache.get_json.return_value = {"code": "513100", "price": 1.5}
        service = MarketDataQueryService(cache_factory=lambda: cache)
        with patch("monitor.market_data.query_service.db.get_price_on_or_before") as mysql:
            self.assertEqual(service.get_price_on_or_before("513100", "2999-01-01"), 1.5)
            mysql.assert_not_called()

    def test_query_service_falls_back_to_mysql_only(self):
        cache = Mock()
        cache.get_json.return_value = None
        service = MarketDataQueryService(cache_factory=lambda: cache)
        with patch("monitor.market_data.query_service.db.get_price_on_or_before",
                   return_value=1.2) as mysql:
            self.assertEqual(service.get_price_on_or_before("513100", "2999-01-01"), 1.2)
            mysql.assert_called_once_with("513100", "2999-01-01")

    def test_quote_cache_skips_missing_price(self):
        cache = Mock()
        cache.set_json.return_value = True
        service = MarketDataQueryService(cache_factory=lambda: cache)
        written = service.cache_quotes({
            "513100": {"code": "513100", "price": 1.5},
            "510300": {"code": "510300", "price": None},
        }, ttl_seconds=30)
        self.assertEqual(written, 1)
        cache.set_json.assert_called_once()


if __name__ == "__main__":
    unittest.main()
