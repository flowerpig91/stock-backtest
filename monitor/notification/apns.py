"""Apple Push Notification HTTP/2 provider adapter (token authentication)."""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from monitor import config


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _provider_token() -> str:
    header = _b64(json.dumps(
        {"alg": "ES256", "kid": config.APNS_KEY_ID},
        separators=(",", ":")).encode())
    claims = _b64(json.dumps(
        {"iss": config.APNS_TEAM_ID, "iat": int(time.time())},
        separators=(",", ":")).encode())
    signing_input = f"{header}.{claims}".encode()
    key = serialization.load_pem_private_key(
        Path(config.APNS_PRIVATE_KEY_PATH).read_bytes(), password=None)
    signature = key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(signature)
    raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{header}.{claims}.{_b64(raw)}"


def send(*, device_token: str, environment: str, title: str, body: str,
         notification_id: int) -> tuple[bool, str | None, str | None]:
    """返回 success、provider_message_id、error。"""
    if not config.apns_configured():
        return False, None, "APNs未配置"
    try:
        import httpx
        host = ("https://api.sandbox.push.apple.com" if environment == "sandbox"
                else "https://api.push.apple.com")
        payload = {
            "aps": {"alert": {"title": title, "body": body},
                    "sound": "default", "mutable-content": 1},
            "notification_id": notification_id,
            "deep_link": f"etfkeep://notifications/{notification_id}",
        }
        with httpx.Client(http2=True, timeout=15) as client:
            response = client.post(
                f"{host}/3/device/{device_token}", json=payload,
                headers={
                    "authorization": f"bearer {_provider_token()}",
                    "apns-topic": config.APNS_BUNDLE_ID,
                    "apns-push-type": "alert", "apns-priority": "10",
                })
        if response.status_code == 200:
            return True, response.headers.get("apns-id"), None
        reason = response.json().get("reason", response.text)
        return False, response.headers.get("apns-id"), str(reason)
    except Exception as exc:  # delivery worker records and retries
        return False, None, str(exc)
