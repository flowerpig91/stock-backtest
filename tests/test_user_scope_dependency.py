from __future__ import annotations

import asyncio
import unittest
from unittest.mock import patch

from monitor.database.orm_models import UserOrm
from monitor.user_scope import current_user_id
from web import deps


def _user(user_id: int) -> UserOrm:
    return UserOrm(
        id=user_id, username=f"user{user_id}", password_hash="x",
        display_name="", role="user", status="active",
        created_at="2026-08-09 00:00:00",
    )


class UserScopeDependencyTests(unittest.IsolatedAsyncioTestCase):
    @patch("web.deps.auth.decode_access_token")
    @patch("web.deps.auth.get_user")
    async def test_scope_is_cleaned_in_same_async_context(self, get_user, decode):
        decode.return_value = {"sub": "7"}
        get_user.return_value = _user(7)
        dependency = deps.current_user("Bearer token")

        user = await dependency.__anext__()
        self.assertEqual(user.id, 7)
        self.assertEqual(current_user_id(), 7)

        await dependency.aclose()
        self.assertIsNone(current_user_id())

    @patch("web.deps.auth.decode_access_token",
           side_effect=lambda token: {"sub": token})
    @patch("web.deps.auth.get_user", side_effect=_user)
    async def test_concurrent_tasks_keep_user_scopes_isolated(
            self, _get_user, _decode):
        async def observe(user_id: int) -> tuple[int, int | None]:
            dependency = deps.current_user(f"Bearer {user_id}")
            await dependency.__anext__()
            await asyncio.sleep(0)
            value = current_user_id()
            await dependency.aclose()
            return user_id, value

        self.assertEqual(
            set(await asyncio.gather(observe(7), observe(9))),
            {(7, 7), (9, 9)},
        )
        self.assertIsNone(current_user_id())


if __name__ == "__main__":
    unittest.main()
