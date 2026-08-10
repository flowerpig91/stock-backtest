from __future__ import annotations

import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

from monitor.database import mysql_queries as db
from monitor.database.models import Position
from monitor import plan_execution_service


class UserDataIsolationTests(unittest.TestCase):
    def _connection(self, results):
        connection = Mock()
        connection.execute.side_effect = results

        @contextmanager
        def scope():
            yield connection

        return connection, scope

    def test_position_read_is_scoped_by_user_and_code(self):
        result = Mock()
        result.fetchone.return_value = None
        connection, scope = self._connection([result])
        with patch.object(db, "get_conn", scope):
            self.assertIsNone(db.get_position(17, "513100"))
        sql, params = connection.execute.call_args.args
        self.assertIn("user_id=? AND code=?", sql)
        self.assertEqual(params, (17, "513100"))

    def test_position_upsert_uses_user_composite_identity(self):
        connection, scope = self._connection([Mock()])
        with patch.object(db, "get_conn", scope):
            db.upsert_position(
                Position("513100", 100, 1.25, instrument_id=99), 18)
        sql, params = connection.execute.call_args.args
        self.assertIn("ON CONFLICT(user_id,code)", sql)
        self.assertEqual(params[-2:], (18, 99))

    def test_cash_write_locks_owner_and_reads_only_owner_balance(self):
        owner, previous, inserted = Mock(), Mock(), Mock()
        owner.fetchone.return_value = {"id": 23}
        previous.fetchone.return_value = {"balance": 1000.0}
        connection, scope = self._connection([owner, previous, inserted])
        with patch.object(db, "get_conn", scope):
            balance = db.insert_cash(23, "deposit", 500, "deposit")
        self.assertEqual(balance, 1500)
        calls = connection.execute.call_args_list
        self.assertIn("users WHERE id=? FOR UPDATE", calls[0].args[0])
        self.assertEqual(calls[0].args[1], (23,))
        self.assertIn("account_funds WHERE user_id=?", calls[1].args[0])
        self.assertEqual(calls[1].args[1], (23,))
        self.assertEqual(calls[2].args[1][-1], 23)

    def test_trade_query_always_contains_user_filter(self):
        result = Mock()
        result.fetchall.return_value = []
        connection, scope = self._connection([result])
        with patch.object(db, "get_conn", scope):
            self.assertEqual(db.get_trades(29, code="510300"), [])
        sql, params = connection.execute.call_args.args
        self.assertIn("user_id=?", sql)
        self.assertEqual(params[:2], [29, "510300"])

    def test_plan_execution_query_is_scoped_by_user(self):
        result = Mock()
        result.fetchall.return_value = []
        connection, scope = self._connection([result])
        with patch.object(plan_execution_service.db, "get_conn", scope):
            rows = plan_execution_service.list_execution_instances(
                31, code="513100")
        self.assertEqual(rows, [])
        sql, params = connection.execute.call_args.args
        self.assertIn("user_id=?", sql)
        self.assertEqual(params[:2], [31, "513100"])


if __name__ == "__main__":
    unittest.main()
