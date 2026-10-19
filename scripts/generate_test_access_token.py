"""Generate a short-lived ETF Keep access token for local API testing.

This helper uses the application's real JWT signer and an existing active user.
It does not create users or sessions and does not write to the database.

Usage:
    .venv/bin/python scripts/generate_test_access_token.py user@example.com
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = ROOT / ".venv" / "bin" / "python"
VENV_ROOT = ROOT / ".venv"

# 允许开发者直接使用系统 python3 启动。项目虚拟环境存在时自动切换，避免
# 因 SQLAlchemy/PyMySQL 只安装在 .venv 中而得到难以理解的导入错误。
if (VENV_PYTHON.is_file()
        and Path(sys.prefix).resolve() != VENV_ROOT.resolve()
        and os.environ.get("ETF_KEEP_TOKEN_HELPER_REEXEC") != "1"):
    environment = dict(os.environ)
    environment["ETF_KEEP_TOKEN_HELPER_REEXEC"] = "1"
    os.execve(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv], environment)

sys.path.insert(0, str(ROOT))

from monitor import auth  # noqa: E402


def generate_test_access_token(email: str) -> str:
    """Return a real short-lived JWT for an existing active user.

    The token deliberately has no session id, so generating it has no database
    side effects. Request authentication still loads the user from MySQL and
    rejects deleted or inactive accounts.
    """
    normalized = email.strip().lower()
    if not normalized:
        raise ValueError("email 不能为空")
    user = auth.get_user_by_email(normalized)
    if user is None:
        raise ValueError("用户不存在，请使用已注册邮箱")
    if user.status != "active":
        raise ValueError("用户不是 active 状态")
    token, _expires_in = auth.create_access_token(user, session_id=None)
    return token


def main() -> int:
    parser = argparse.ArgumentParser(
        description="为本地 API 调试生成短期 ETF Keep Access Token")
    parser.add_argument("email", help="数据库中已注册且为 active 的邮箱")
    args = parser.parse_args()
    try:
        print(generate_test_access_token(args.email))
    except (RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
