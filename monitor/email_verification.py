"""邮箱验证码验证边界。

MVP 使用固定验证码，未来邮件服务只替换 issue/verify 的实现，不改变认证 API。
"""
from __future__ import annotations

import os
import re
import threading
import time
from collections import defaultdict, deque

EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
WINDOW_SECONDS = int(os.getenv("ETF_EMAIL_CODE_RATE_WINDOW_SECONDS", "600"))
MAX_ISSUES = int(os.getenv("ETF_EMAIL_CODE_MAX_ISSUES", "5"))
MAX_FAILURES = int(os.getenv("ETF_EMAIL_CODE_MAX_FAILURES", "5"))

_lock = threading.Lock()
_issues: dict[str, deque[float]] = defaultdict(deque)
_failures: dict[str, deque[float]] = defaultdict(deque)
_grants: dict[str, float] = {}


class VerificationRateLimited(ValueError):
    pass


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise ValueError("请输入有效的邮箱地址")
    return email


def _verification_code() -> str:
    code = os.getenv("ETF_EMAIL_VERIFICATION_CODE", "").strip()
    if not code:
        raise RuntimeError(
            "请配置 ETF_EMAIL_VERIFICATION_CODE；生产环境应接入真实邮件服务"
        )
    return code


def _check_limit(store: dict[str, deque[float]], key: str, maximum: int) -> None:
    now = time.monotonic()
    values = store[key]
    while values and now - values[0] >= WINDOW_SECONDS:
        values.popleft()
    if len(values) >= maximum:
        raise VerificationRateLimited("操作过于频繁，请稍后再试")
    values.append(now)


def issue_code(email: str, client_key: str, purpose: str) -> None:
    """记录发送请求。MVP 不发送邮件，也绝不在响应中返回固定验证码。"""
    normalized = normalize_email(email)
    with _lock:
        _check_limit(_issues, f"email:{normalized}", MAX_ISSUES)
        _check_limit(_issues, f"client:{client_key}", MAX_ISSUES * 3)
        _grants[f"{normalized}:{client_key}:{purpose}"] = (
            time.monotonic() + WINDOW_SECONDS)


def verify_code(email: str, code: str, client_key: str, purpose: str) -> bool:
    normalized = normalize_email(email)
    key = f"{normalized}:{client_key}:{purpose}"
    with _lock:
        expires_at = _grants.get(key)
    if expires_at is None or expires_at <= time.monotonic():
        return False
    if code.strip() == _verification_code():
        with _lock:
            _failures.pop(key, None)
            _grants.pop(key, None)
        return True
    with _lock:
        _check_limit(_failures, key, MAX_FAILURES)
    return False


def reset_for_tests() -> None:
    with _lock:
        _issues.clear()
        _failures.clear()
        _grants.clear()
