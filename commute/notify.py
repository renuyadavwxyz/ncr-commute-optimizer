"""Send the recommendation somewhere you will see it. All channels are optional.

  Telegram: TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID
  ntfy.sh:  NTFY_TOPIC (and optionally NTFY_SERVER, default https://ntfy.sh)
"""

from __future__ import annotations

import os
import urllib.parse
import urllib.request


def _post(url: str, data: bytes, headers: dict | None = None) -> None:
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read()


def send(message: str) -> list[str]:
    """Send to every configured channel. Returns the channels that succeeded."""
    sent = []
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat:
        try:
            _post(f"https://api.telegram.org/bot{token}/sendMessage",
                  urllib.parse.urlencode({"chat_id": chat, "text": message}).encode())
            sent.append("telegram")
        except Exception as exc:  # noqa: BLE001 — a failed alert must not fail data collection
            print(f"[notify] telegram failed: {exc}")
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
        try:
            _post(f"{server}/{topic}", message.encode(), {"Title": "Best time to leave", "Tags": "car"})
            sent.append("ntfy")
        except Exception as exc:  # noqa: BLE001
            print(f"[notify] ntfy failed: {exc}")
    return sent
