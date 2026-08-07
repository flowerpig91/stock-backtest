from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from monitor.database import orm_base


class TransactionScopeTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.factory = Mock(return_value=self.session)
        self.token = orm_base._current_session.set(None)

    def tearDown(self):
        orm_base._current_session.reset(self.token)

    def test_nested_scopes_commit_once(self):
        with patch.object(orm_base, "get_engine"), patch.object(
            orm_base, "_session_factory", self.factory
        ):
            with orm_base.transaction_scope() as outer:
                with orm_base.session_scope() as inner:
                    self.assertIs(inner, outer)
        self.session.commit.assert_called_once_with()
        self.session.rollback.assert_not_called()
        self.session.close.assert_called_once_with()

    def test_failure_rolls_back_whole_scope(self):
        with patch.object(orm_base, "get_engine"), patch.object(
            orm_base, "_session_factory", self.factory
        ):
            with self.assertRaisesRegex(RuntimeError, "cash failed"):
                with orm_base.transaction_scope():
                    with orm_base.session_scope():
                        raise RuntimeError("cash failed")
        self.session.commit.assert_not_called()
        self.session.rollback.assert_called_once_with()
        self.session.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
