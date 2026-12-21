"""Kiểm tra kết nối AI: gọi thử model đang chọn một câu rất ngắn (tốn 1 lượt AI nhỏ).

Giao diện gọi script này: in kết quả trên dòng bắt đầu bằng RESULT_JSON:.
"""

from __future__ import annotations

import os
import time

from viet_title import ask_ai, main_errors


def check(_data: dict) -> dict:
    started = time.monotonic()
    reply = ask_ai("You are a connection test. Reply with exactly the word OK and nothing else.", "ping")
    return {"ok": True, "reply": reply[:40], "seconds": round(time.monotonic() - started, 1),
            "model": os.environ.get("LLM_MODEL", "")}  # fmt: skip


if __name__ == "__main__":
    main_errors(check)
