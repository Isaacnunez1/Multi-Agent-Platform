"""Tell you when the team is done, on your phone too.

Phone notifications use ntfy (https://ntfy.sh), a free notification app: QoreBit makes a private,
hard-to-guess channel name; you subscribe to it in the ntfy app on your phone. Only short
messages are sent ("Atlas finished: make a website"), never your files or code.
"""

import secrets
import threading
import urllib.request

SERVER = "https://ntfy.sh"


def new_topic() -> str:
    return "qorebit-" + secrets.token_urlsafe(18).replace("_", "").replace("-", "")[:22].lower()


def send(topic: str, title: str, message: str, click: str = "") -> None:
    """Sends in the background; a failure is ignored (notifications are a nice-to-have)."""
    if not topic:
        return

    def go():
        try:
            req = urllib.request.Request(f"{SERVER}/{topic}", data=message[:300].encode("utf-8"), method="POST",
                                         headers={"Title": title[:100].encode("ascii", "ignore").decode() or "QoreBit",
                                                  "Tags": "sparkles", **({"Click": click} if click else {})})
            urllib.request.urlopen(req, timeout=15).close()
        except Exception:
            pass
    threading.Thread(target=go, daemon=True).start()
