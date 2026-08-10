from __future__ import annotations

import unittest
from unittest.mock import Mock

from monitor.database.sqlalchemy_compat import ResultAdapter


class SqlAlchemyCompatibilityTests(unittest.TestCase):
    def test_result_adapter_exposes_affected_row_count(self):
        result = Mock(rowcount=1, lastrowid=None)
        adapter = ResultAdapter(result)
        self.assertEqual(adapter.rowcount, 1)

    def test_zero_affected_rows_remains_distinguishable(self):
        result = Mock(rowcount=0, lastrowid=None)
        adapter = ResultAdapter(result)
        self.assertEqual(adapter.rowcount, 0)


if __name__ == "__main__":
    unittest.main()
