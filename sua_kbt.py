"""Sửa title theo prompt KBT (prompt/mau/prompt_kbt.md).

AI nhận prompt KBT + title và tự viết title mới (1 lần). Code không sửa, không bắt AI viết lại:
chỉ đếm theo các luật trong prompt KBT và hiện cảnh báo để người dùng tự xem.

Giao diện gọi script này: đọc yêu cầu JSON từ stdin, in kết quả trên dòng bắt đầu bằng RESULT_JSON:.
Chỉ theo luật KBT, không áp luật TikTok của app (không giới hạn 200 ký tự, không cấm lặp từ).
"""

from __future__ import annotations

import re

import cau_truc
from duong_dan import TEMPLATES
from phan_tich_title import EMOJI, PROMO, SMALL_WORDS, YEAR, has as has_phrase, words
from viet_title import GROUPS, OCCASIONS, WORD_GROUP, ask_ai, main_errors

PROMPT_FILE = TEMPLATES / "prompt_kbt.md"
MAX = 250  # theo KBT
TARGET = 150
SUPPLIERS = {"shein", "romwe", "cider", "coolane", "muchica", "sweetina", "lazada", "temu", "amazon", "aliexpress",
             "wish", "zaful", "ebay", "walmart", "tiktok"}  # fmt: skip
FIBRES = {"cotton", "polyester", "linen", "satin", "denim", "silk", "viscose", "spandex", "elastane", "acrylic", "nylon",
          "rayon", "wool", "modal", "chiffon", "velvet", "leather"}  # fmt: skip
SPEC = ["non sheer", "regular length", "medium stretch", "slim-fitting", "regular fit", "high stretch", "slight stretch"]
INVENT = {"stretchy", "breathable", "lightweight", "loose", "oversized", "premium", "luxury", "soft", "comfortable",
          "comfy", "flattering", "beach", "vacation", "wedding", "party", "going-out", "summer", "winter", "spring",
          "fall", "autumn", "slim"} | FIBRES  # fmt: skip
AGE = re.compile(r"\b(?:middle[- ]aged|mature|\d\d\s*-\s*\d\d)\b", re.I)
FAMILY = {"set", "sets", "matching", "robe", "loungewear", "pajama", "pajamas", "pyjama", "pyjamas", "outfit",
          "two-piece", "co-ord", "suit"}  # loại hàng khác không nằm trong nhóm chung: Matching Set trên áo lẻ là sai
LONG_SLEEVE = {"long sleeve", "long-sleeve", "blouse", "sweater", "cardigan", "pullover", "hoodie", "sweatshirt"}


def has(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", text.lower()) is not None


def stem_known(word: str, have: set[str]) -> bool:
    """Từ có trong nguồn, kể cả dạng gốc/biến thể: Knit ~ Knitted, Ruched ~ Ruche."""
    w = cau_truc.base(word)
    return any(w == h or (len(w) >= 4 and (h.startswith(w) or w.startswith(h)) and len(h) >= 4) for h in have)


def write(data: dict) -> dict:
    original = re.sub(r"\s+", " ", str(data.get("original") or "")).strip()[:600]
    facts = str(data.get("product") or "").strip()[:2000]
    desc = str(data.get("description") or "").strip()[:4000]
    if not original:
        raise ValueError("Dán title cần sửa (prompt KBT chỉ dùng từ trong title gốc).")
    if not PROMPT_FILE.exists():
        raise ValueError("Không thấy prompt KBT ở prompt/mau/prompt_kbt.md.")
    system = PROMPT_FILE.read_text(encoding="utf-8")
    struct = cau_truc.latest() or {}
    brands = set(struct.get("brands") or [])

    message = (f"<original_title>{original}</original_title>\n<verified_facts>{facts or 'none'}</verified_facts>\n"
               f"<product_description>{desc or 'none'}</product_description>")
    if avoid := [str(t) for t in data.get("avoid") or []][:5]:
        message += "\nWrite a clearly different title from these earlier ones: " + " || ".join(avoid)

    low = original.lower()
    have = {cau_truc.base(x) for w in words(original) for x in [w.lower(), *re.split(r"[\s-]+", w.lower())] if x}
    kinds = {WORD_GROUP[w.lower()] for w in words(original) if w.lower() in WORD_GROUP} or set(GROUPS)
    keep = [w for w, slot in cau_truc.tag(original, brands)
            if slot in {"Màu/họa tiết", "Chất liệu", "Chi tiết", "Kiểu dáng"}]  # fmt: skip

    def review(title: str) -> list[str]:
        """Chỉ đếm để cảnh báo, không sửa gì."""
        hard = []
        n = len(title)
        # Luật định dạng có ghi trong prompt KBT: emoji, VIẾT HOA, năm, khuyến mãi, ngoặc kép, viết hoa từ nhỏ
        if EMOJI.search(title):
            hard.append("Sai luật KBT: có emoji")
        if caps := [w for w in words(title) if len(w) >= 4 and w.isupper() and w not in {"Y2K"}]:
            hard.append("Sai luật KBT: viết HOA cả từ: " + ", ".join(dict.fromkeys(caps)))
        if years := YEAR.findall(title):
            hard.append("Sai luật KBT: ghi năm " + ", ".join(dict.fromkeys(years)))
        if promo := [x for x in PROMO if has_phrase(title.lower(), x) and not has_phrase(low, x)]:
            hard.append("Sai luật KBT: lời quảng cáo " + ", ".join(promo))
        if re.search(r'["“”]', title):
            hard.append("Sai luật KBT: có ngoặc kép")
        kbt_small = {"and", "or", "but", "a", "an", "the", "for", "in", "on", "with", "to"}
        if small := [w for w in words(title)[1:] if w.lower() in kbt_small and w[0].isupper() and w != "A"]:
            hard.append("Sai luật KBT: từ nhỏ phải viết thường: " + ", ".join(dict.fromkeys(small)))
        # KBT: 2-4 cách gọi khác rồi dừng, không viết cùng một cụm hai lần (Nightdress twice)
        content = [cau_truc.base(w.lower()) for w in words(title) if w.lower() not in SMALL_WORDS]
        counts = {w: content.count(w) for w in dict.fromkeys(content)}
        pairs = [" ".join(content[i:i + 2]) for i in range(len(content) - 1)]
        twice = list(dict.fromkeys(x for x in pairs if pairs.count(x) > 1))
        if over := [f"{w} x{c}" for w, c in counts.items() if c >= 3 and w not in {"women's", "women"}]:
            hard.append("Sai luật KBT: nhồi từ (quá 2 lần): " + ", ".join(over))
        if twice:
            hard.append("Sai luật KBT: một cụm viết 2 lần: " + ", ".join(twice))
        if n > MAX:
            hard.append(f"Dài {n} ký tự, quá giới hạn {MAX} của KBT")
        elif n < 25:
            hard.append(f"Chỉ {n} ký tự, dưới 25")
        tw = [w.lower() for w in words(title)]
        if sup := [w for w in words(title) if w.lower() in SUPPLIERS]:
            hard.append("Tên sàn/nhà cung cấp: " + ", ".join(dict.fromkeys(sup)))
        new = [w for w in words(title) if WORD_GROUP.get(w.lower(), "") not in kinds | {""}]
        new += [w for w in words(title) if w.lower() in FAMILY and not stem_known(w, have)]
        if new:
            hard.append("Thêm loại hàng khác (sai hàng): " + ", ".join(dict.fromkeys(new)))
        made = [w for w in words(title) if w.lower() in INVENT | OCCASIONS and not stem_known(w, have)]
        made += [p.title() for p in SPEC if has(title, p) and not has(low, p)]
        if made:
            hard.append("Thêm đặc điểm/dịp dùng/chất liệu không có trong title gốc: " + ", ".join(dict.fromkeys(made)))
        if len({w for w in tw if w in FIBRES}) > 1:
            hard.append("Có 2 loại sợi vải khác nhau: " + ", ".join(sorted({w for w in tw if w in FIBRES})))
        if lost := [w for w in keep if not all(stem_known(x, {cau_truc.base(t) for t in tw}) for x in re.split(r"[\s-]+", w) if x)]:
            hard.append("Bỏ mất từ quan trọng của title gốc: " + ", ".join(dict.fromkeys(lost)))
        rules = [("boy shorts", "boy shorts", True), ("high rise", "high rise (gốc ghi high waist)", has(low, "high waist")),
                 ("short dress", "Short Dress (gốc không ghi Short)", not has(low, "short")),
                 ("sleeveless top", "Sleeveless Top trên áo dài tay", any(has(low, x) for x in LONG_SLEEVE)),
                 ("graphic tee", "Graphic Tee (gốc không ghi Graphic)", not has(low, "graphic")),
                 ("sundress", "Sundress (gốc không ghi Summer)", not has(low, "summer") and not has(low, "sundress"))]  # fmt: skip
        for phrase, text, active in rules:
            if active and has(title, phrase):
                hard.append("Sai luật KBT: " + text)
        if AGE.search(title):
            hard.append("Ghi tuổi/vóc dáng: " + AGE.search(title)[0])
        if tw and tw[-1] in {"women", "women's", "womens"}:
            hard.append("Kết thúc bằng chữ Women lơ lửng")
        if re.search(r"\b(?:includes?|new)\b", title, re.I) and not re.search(r"\bnew\b", low):
            hard.append("Còn ghi chú đóng gói (Includes/New)")
        if n < TARGET - 10:
            hard.append(f"Mới {n} ký tự, dưới mục tiêu KBT {TARGET}: thêm thông tin thật nếu hàng có")
        return hard

    title = ask_ai(system, message)
    warns = review(title)

    n = len(title)
    checks = [{"ok": False, "text": w} for w in warns] or [
        {"ok": True, "text": f"Không thấy lỗi theo các luật KBT mà code đếm được ({n} ký tự, tối đa {MAX})"}]
    added = list(dict.fromkeys(w for w in words(title) if not stem_known(w, have) and w.lower() not in SMALL_WORDS))
    return {"mode": "kbt", "title": title, "chars": n, "checks": checks, "added": added, "tries": 1,
            "removed": [], "type": "KBT",
            "before": cau_truc.tag(original, brands), "after": cau_truc.tag(title, brands)}


if __name__ == "__main__":
    main_errors(write)
