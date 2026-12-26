"""Webhook alerting service supporting Feishu, WeCom, Telegram, and generic signed webhooks."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select

from ..db.engine import Database
from ..db.models import AlertWebhook
from ..security.keystore import Keystore
from .http_factory import get_shared_ssl_context

logger = logging.getLogger(__name__)


def _feishu_sign(timestamp: str, secret: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(string_to_sign.encode("utf-8"), b"", digestmod=hashlib.sha256).digest()
    return base64.b64encode(hmac_code).decode("ascii")


def build_webhook_payload(
    channel: str,
    *,
    event_type: str,
    title: str,
    message: str,
    severity: str = "warning",
    meta: dict[str, Any] | None = None,
    secret: str | None = None,
    telegram_chat_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Build `(json_body, extra_headers)` for the target webhook channel."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    headers = {"Content-Type": "application/json"}

    if channel == "feishu":
        color = {"critical": "red", "error": "red", "warning": "orange", "info": "blue"}.get(
            severity, "orange"
        )
        body: dict[str, Any] = {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "template": color,
                    "title": {"tag": "plain_text", "content": f"[Kanadroute] {title}"},
                },
                "elements": [
                    {
                        "tag": "markdown",
                        "content": f"**事件**: `{event_type}`\n**时间**: {now_iso}\n\n{message}",
                    }
                ],
            },
        }
        if secret:
            ts = str(int(time.time()))
            body["timestamp"] = ts
            body["sign"] = _feishu_sign(ts, secret)
        return body, headers

    if channel == "wecom":
        body = {
            "msgtype": "markdown",
            "markdown": {
                "content": (
                    f"### [Kanadroute] {title}\n"
                    f"> 事件：`{event_type}` | 级别：{severity}\n"
                    f"> 时间：{now_iso}\n\n{message}"
                )
            },
        }
        return body, headers

    if channel == "telegram":
        text = f"*[Kanadroute] {title}*\nEvent: `{event_type}` ({severity})\nTime: {now_iso}\n\n{message}"
        body = {
            "chat_id": telegram_chat_id or "",
            "text": text,
            "parse_mode": "Markdown",
        }
        return body, headers

    # generic signed JSON webhook
    body = {
        "source": "kanadroute",
        "event_type": event_type,
        "severity": severity,
        "title": title,
        "message": message,
        "meta": meta or {},
        "timestamp": now_iso,
    }
    if secret:
        raw = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        sig = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
        headers["X-Kanadroute-Signature"] = f"sha256={sig}"
    return body, headers


class AlertService:
    """Rate-limited alert dispatcher across configured webhook channels."""

    def __init__(self, db: Database, keystore: Keystore) -> None:
        self._db = db
        self._keystore = keystore
        self._last_sent: dict[str, float] = {}
        self._http = httpx.AsyncClient(
            verify=get_shared_ssl_context(http2=False),
            timeout=httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0),
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def emit(
        self,
        event_type: str,
        title: str,
        message: str,
        *,
        severity: str = "warning",
        meta: dict[str, Any] | None = None,
    ) -> int:
        async with self._db.session() as session:
            hooks = (
                await session.execute(select(AlertWebhook).where(AlertWebhook.enabled.is_(True)))
            ).scalars().all()

        sent_count = 0
        now_mono = time.monotonic()
        for hook in hooks:
            events = hook.events if isinstance(hook.events, list) else []
            if "*" not in events and event_type not in events:
                continue
            rate_key = f"{hook.id}:{event_type}"
            last = self._last_sent.get(rate_key, 0.0)
            if hook.min_interval_seconds > 0 and now_mono - last < hook.min_interval_seconds:
                continue
            ok, _ = await self.send_one(
                hook,
                event_type=event_type,
                title=title,
                message=message,
                severity=severity,
                meta=meta,
            )
            if ok:
                self._last_sent[rate_key] = now_mono
                sent_count += 1
                async with self._db.session() as session:
                    db_hook = await session.get(AlertWebhook, hook.id)
                    if db_hook is not None:
                        db_hook.last_triggered_at = datetime.now(timezone.utc)
                        await session.commit()
        return sent_count

    async def send_one(
        self,
        hook: AlertWebhook,
        *,
        event_type: str,
        title: str,
        message: str,
        severity: str = "info",
        meta: dict[str, Any] | None = None,
    ) -> tuple[bool, str]:
        try:
            url = self._keystore.decrypt_text(hook.url_encrypted)
            secret = (
                self._keystore.decrypt_text(hook.secret_encrypted)
                if hook.secret_encrypted
                else None
            )
            payload, headers = build_webhook_payload(
                hook.channel,
                event_type=event_type,
                title=title,
                message=message,
                severity=severity,
                meta=meta,
                secret=secret,
                telegram_chat_id=hook.telegram_chat_id,
            )
            resp = await self._http.post(url, json=payload, headers=headers)
            if 200 <= resp.status_code < 300:
                return True, f"HTTP {resp.status_code}"
            return False, f"HTTP {resp.status_code}: {resp.text[:200]}"
        except Exception as exc:
            logger.warning("Alert webhook '%s' failed: %s", hook.name, exc)
            return False, str(exc)
