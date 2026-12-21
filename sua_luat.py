"""Sửa title theo luật TikTok Shop US bằng AI (prompt/mau/prompt_luat_tiktok.md).

AI nhận prompt luật + title và tự trả title đã sửa (1 lần). Code không sửa, không bắt AI viết lại:
chỉ đếm theo luật TikTok và hiện cảnh báo để người dùng tự xem.

Giao diện gọi script này: đọc yêu cầu JSON từ stdin, in kết quả trên dòng bắt đầu bằng RESULT_JSON:.
"""

from __future__ import annotations

import re

import cau_truc
from duong_dan import TEMPLATES
from phan_tich_title import SMALL_WORDS, check_written, friendly, words
from viet_title import OCCASIONS, ask_ai, main_errors

PROMPT_FILE = TEMPLATES / "prompt_luat_tiktok.md"
MAX = 200


def write(data: dict) -> dict:
    original = re.sub(r"\s+", " ", str(data.get("title") or data.get("original") or "")).strip()[:600]
    if not original:
        raise ValueError("Dán title cần sửa.")
    if not PROMPT_FILE.exists():
        raise ValueError("Không thấy prompt luật TikTok ở prompt/mau/prompt_luat_tiktok.md.")
    struct = cau_truc.latest() or {}
    brands = set(struct.get("brands") or [])
    message = (f"<title>{original}</title>\n"
               f"<competitor_brands>{', '.join(sorted(brands)) or 'none'}</competitor_brands>")  # fmt: skip
    title = ask_ai(PROMPT_FILE.read_text(encoding="utf-8"), message)

    # Chỉ cảnh báo, không sửa
    warns = [friendly(p) for p in check_written(title, brands)]
    if filler := [w for w in words(title) if w.lower() in cau_truc.FILLER
                  and not (w.lower() in ("outfit", "outfits") and re.search(r"\bset\b", title, re.I))]:  # fmt: skip
        warns.append("Còn từ chung chung nhồi cho dài: " + ", ".join(dict.fromkeys(filler)))
    occasions = list(dict.fromkeys(w for w in words(title) if w.lower() in OCCASIONS))
    if len(occasions) > cau_truc.MAX_OCCASIONS:
        warns.append(f"Còn quá {cau_truc.MAX_OCCASIONS} dịp dùng/mùa: " + ", ".join(occasions))
    n = len(title)
    checks = [{"ok": False, "text": w} for w in warns] or [
        {"ok": True, "text": f"Không thấy lỗi theo luật TikTok mà code đếm được ({n} ký tự, tối đa {MAX})"}]

    have = {w.lower() for w in words(original)}
    now = {w.lower() for w in words(title)}
    added = list(dict.fromkeys(w for w in words(title) if w.lower() not in have and w.lower() not in SMALL_WORDS))
    removed = list(dict.fromkeys(w for w in words(original) if w.lower() not in now))
    return {"mode": "policy", "title": title, "chars": n, "original": original, "checks": checks, "added": added,
            "removed": removed, "unchanged": title == original, "tries": 1, "type": "Luật TikTok",
            "before": cau_truc.tag(original, brands), "after": cau_truc.tag(title, brands)}  # fmt: skip


if __name__ == "__main__":
    main_errors(write)
