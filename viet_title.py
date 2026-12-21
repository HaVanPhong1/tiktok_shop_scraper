"""Cải tạo title theo cấu trúc tuần đã lưu (cau_truc_<tuần>.json).

AI nhận prompt cấu trúc + title và tự viết title mới (1 lần). Code không sửa, không bắt AI viết lại:
chỉ đếm và hiện cảnh báo (thứ tự cấu trúc, lặp từ, từ bịa, độ dài...) để người dùng tự xem.

Giao diện gọi script này: đọc yêu cầu JSON từ stdin, in kết quả trên dòng bắt đầu bằng RESULT_JSON:.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import cau_truc
from phan_tich_title import HERE, SMALL_WORDS, check_written, friendly, make_llm, words
from duong_dan import STRUCT

OCCASIONS = {"beach", "holiday", "vacation", "party", "wedding", "club", "office", "work", "travel", "christmas",
             "halloween", "valentine", "summer", "winter", "spring", "fall", "autumn", "gym", "workout", "date",
             "night", "cocktail", "prom", "festival", "resort", "honeymoon", "school", "evening", "dinner",
             "formal", "festive", "thanksgiving", "easter", "xmas"}  # dịp dùng/mùa hay bị AI bịa
GROUPS = {  # nhóm loại hàng: AI dùng từ cùng nhóm là được, thêm nhóm khác hẳn là sai hàng
    "váy": "dress dresses nightdress nightgown gown sundress babydoll chemise nightie slip maxi midi",
    "áo": "top tops tank cami camisole tee t-shirt shirt blouse crop tube halter bodysuit",
    "áo khoác": "jacket coat blazer cardigan sweater hoodie sweatshirt vest shacket kimono robe",
    "quần/chân váy": "shorts pants trousers jeans leggings joggers skirt skort bottoms bottom",
    "jumpsuit": "jumpsuit romper overalls playsuit",
    "đồ lót": "bra bralette panties thong briefs underwear lingerie shapewear corset",
    "đồ bơi": "swimsuit bikini swimwear",
}
WORD_GROUP = {w: g for g, ws in GROUPS.items() for w in ws.split()}
ATTRS = {"Chất liệu", "Màu/họa tiết", "Kiểu dáng", "Cảm giác", "Phong cách", "Dịp/mùa"}  # đặc điểm: không có thông tin thì không được thêm
KEEP = {"Chất liệu", "Màu/họa tiết", "Chi tiết", "Kiểu dáng"}  # từ của title gốc thuộc các phần này phải giữ lại


def base(w: str) -> str:
    w = w.lower().strip("'")
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


def plural_repeats(title: str) -> list[str]:
    """Từ lặp dạng số ít/số nhiều (Pajama Pajamas) mà kiểm tra chung không thấy."""
    seen: dict[str, set[str]] = {}
    for w in words(title):
        if w.lower() not in SMALL_WORDS and len(w) > 2:
            seen.setdefault(base(w), set()).add(w.lower())
    return [" / ".join(sorted(v)) for v in seen.values() if len(v) > 1]


def load_structure(name: str) -> tuple[dict, str]:
    """Cấu trúc đã lưu và prompt cấu trúc của nó (prompt_cau_truc_<tuần>.md)."""
    if not cau_truc.FILE_RE.match(name or "") or not (STRUCT / name).exists():
        raise ValueError("Chưa có cấu trúc đã lưu. Sang bước 2 bấm Lưu cấu trúc.")
    struct = json.loads((STRUCT / name).read_text(encoding="utf-8"))
    return struct, cau_truc.structure_prompt(struct)  # dựng lại mỗi lần để luôn có luật mới nhất


def ask_ai(system: str, message: str) -> str:
    """Gửi prompt (system) + yêu cầu cho AI đúng 1 lần, trả về title AI viết. Không sửa gì thêm."""
    title = clean(ask_raw(system, message)).strip('"“” ')
    if not title:
        raise ValueError("AI không trả về title nào. Bấm lại hoặc đổi model.")
    return title


def ask_raw(system: str, message: str) -> str:
    from browser_use.llm import resolve_model
    from pydantic_ai import Agent

    model_name = os.environ.get("LLM_MODEL", "").strip()
    if not model_name:
        raise ValueError("Chưa chọn model AI. Vào Cài đặt kết nối để chọn.")
    model, settings = resolve_model(make_llm(model_name))
    return str(Agent(model, instructions=system, model_settings=settings or None).run_sync(message).output)


def split_typed(raw: str, names: dict[str, str]) -> tuple[str, str]:
    """Đọc câu trả lời 2 dòng TYPE: … / TITLE: … của AI. Trả (tên loại hàng hoặc "", title)."""
    kind = re.search(r"^\W*(?:product\s+)?type\s*:\s*(.+)$", raw, re.I | re.M)
    line = re.search(r"^\W*(?:new\s+)?title\s*:\s*(.+)$", raw, re.I | re.M)
    rest = "\n".join(x for x in raw.splitlines() if not re.match(r"^\W*(?:product\s+)?type\s*:", x, re.I))
    title = clean(line[1] if line else rest).strip('"“” ')
    if not title:
        raise ValueError("AI không trả về title nào. Bấm lại hoặc đổi model.")
    key = re.sub(r"\s*\(.*$", "", kind[1]).strip(" *`\"'.").lower() if kind else ""
    return names.get(key, key), title


def clean(text: str) -> str:
    line = next((x.strip() for x in text.splitlines() if x.strip()), "")
    line = re.sub(r"^(?:\*\*)?(?:new\s+)?title\s*:\s*", "", line, flags=re.I).strip("*\"'“”` ")
    return re.sub(r"\s+", " ", line)


def mostly_english(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(c.isascii() for c in letters) / len(letters) > 0.95


def write(data: dict) -> dict:
    original = str(data.get("original") or "").strip()[:600]
    product = str(data.get("product") or "").strip()[:2000]
    if not original and not product:
        raise ValueError("Dán title cần cải tạo (hoặc thông tin sản phẩm).")
    struct, system = load_structure(str(data.get("structure_file") or ""))
    brands = set(struct.get("brands") or [])
    chosen = str(data.get("type") or "")  # người dùng chọn loại hàng; để trống thì AI tự nhận
    source = original or product
    facts = f"<original_title>{source}</original_title>\n<verified_facts>{product or 'none'}</verified_facts>\n"
    honest = ("Only reach the best-seller length with real facts: a slot with no fact stays empty and a shorter true title "
              "is better than a padded one. Never over 200. Keep the original's material, colour/pattern, details and fit words.")  # fmt: skip
    avoid = [str(t) for t in data.get("avoid") or []][:5]
    avoid_line = ("\nWrite a clearly different title from these earlier ones: " + " || ".join(avoid)) if avoid else ""
    if chosen:
        shape, used = cau_truc.for_type(struct, chosen)
        if not shape:
            raise ValueError("Cấu trúc đã lưu không có dữ liệu. Sang bước 2 bấm AI học cấu trúc lại.")
        order_en = " + ".join(cau_truc.SLOTS[p["slot"]] for p in shape["parts"] if p["main"])
        title = ask_ai(system, facts + f"Product type: {cau_truc.TYPE_EN.get(used, used)}. Follow this slot order: {order_en}. "
                       f"Best sellers of this type are {shape['lo']}-{shape['hi']} characters. " + honest + avoid_line)  # fmt: skip
        type_by = "bạn chọn"
    else:  # AI tự nhận loại hàng trong cùng 1 lượt
        names = {cau_truc.TYPE_EN.get(k, k).lower(): k for k in struct.get("types", {})}
        listed = [cau_truc.TYPE_EN.get(k, k) for k in struct.get("types", {})] + ["Any product type"]
        names["any product type"] = cau_truc.ALL
        raw = ask_raw(system, facts + "First decide which product type from the structure list this item is: "
                      + "; ".join(listed) + ". Then write the title following THAT type's slot order and length range. "
                      + honest + avoid_line
                      + "\nAnswer in exactly two lines:\nTYPE: <product type name exactly as listed>\nTITLE: <the new title>")  # fmt: skip
        ai_type, title = split_typed(raw, names)
        shape, used = cau_truc.for_type(struct, ai_type)
        if not shape:
            raise ValueError("Cấu trúc đã lưu không có dữ liệu. Sang bước 2 bấm AI học cấu trúc lại.")
        vi = {v.lower(): k for k, v in cau_truc.TYPE_EN.items()}.get(ai_type, ai_type)
        type_by = ("AI nhận" if used == ai_type or used == cau_truc.ALL == ai_type else
                   f"AI nhận là {vi}, loại này chưa có cấu trúc riêng nên dùng cấu trúc chung" if ai_type
                   else "AI không nêu loại, dùng cấu trúc chung")  # fmt: skip
    target = [p["slot"] for p in shape["parts"] if p["main"]]

    english_source = mostly_english(original or product)
    have = {w.lower() for w in words(original + " " + product)}
    kinds = {WORD_GROUP[w] for w in have if w in WORD_GROUP} or set(GROUPS)  # chỉ tiếng Việt: bỏ qua kiểm tra nhóm hàng
    source_slots = set(cau_truc.order_of(cau_truc.tag(original + " " + (product if english_source else ""), brands)))
    must = [x for x in target if x in source_slots]  # phần chính mà title gốc có thông tin
    have_base = {cau_truc.base(x) for w in have for x in [w, *re.split(r"[\s-]+", w)] if x}  # V-Neck = V Neck
    keep_words = [w for w, slot in cau_truc.tag(original, brands) if slot in KEEP] if english_source else []

    def known(word: str) -> bool:
        return all(cau_truc.base(x) in have_base for x in re.split(r"[\s-]+", word.lower()) if x)

    def review(title: str) -> list[str]:
        """Chỉ đếm để cảnh báo, không sửa gì."""
        problems = check_written(title, brands)
        if (pr := plural_repeats(title)) and not any(p.startswith("Lặp từ") for p in problems):
            problems.append("Lặp từ 2 lần: " + ", ".join(pr))
        new_types = [w for w in words(title) if WORD_GROUP.get(w.lower(), "") not in kinds | {""}] if english_source else []
        if new_types:
            problems.append("Thêm loại sản phẩm không có trong thông tin (sai hàng): " + ", ".join(dict.fromkeys(new_types)))
        made_up = [w for w in words(title) if w.lower() in OCCASIONS and w.lower() not in have] if english_source else []
        if made_up:
            problems.append("Thêm dịp dùng/mùa không có trong thông tin sản phẩm: " + ", ".join(dict.fromkeys(made_up)))
        tags = cau_truc.tag(title, brands)
        invented = [w for w, slot in tags if slot in ATTRS and not known(w) and w.lower() not in OCCASIONS] if english_source else []
        if invented:
            problems.append("Thêm đặc điểm không có trong thông tin: " + ", ".join(dict.fromkeys(invented)))
        is_set = used.startswith("Set") or bool(have & {"set", "outfit", "outfits", "two-piece", "piece"})
        filler = [w for w in words(title) if w.lower() in cau_truc.FILLER and not (is_set and w.lower() in ("outfit", "outfits"))]
        if filler:
            problems.append("Nhồi từ chung chung cho dài: " + ", ".join(dict.fromkeys(filler)))
        occasions = list(dict.fromkeys(w for w in words(title) if w.lower() in OCCASIONS))
        if len(occasions) > cau_truc.MAX_OCCASIONS:
            problems.append(f"Nhồi quá nhiều dịp dùng/mùa (tối đa {cau_truc.MAX_OCCASIONS}): " + ", ".join(occasions))
        audience = [w for w, slot in tags if slot == "Đối tượng" and w.lower() not in ("plus size", "petite", "curvy")]
        if len(audience) > 1:
            problems.append("Nhắc đối tượng nhiều lần (nhồi từ khóa): " + ", ".join(audience))
        title_base = {cau_truc.base(x) for w in words(title) for x in [w.lower(), *re.split(r"[\s-]+", w.lower())] if x}
        lost = [w for w in keep_words if not all(cau_truc.base(x) in title_base for x in re.split(r"[\s-]+", w.lower()) if x)]
        if lost:
            problems.append("Bỏ mất từ quan trọng của title gốc: " + ", ".join(dict.fromkeys(lost)))
        found = cau_truc.order_of(tags)
        missing = [x for x in must if x not in found]
        if missing:
            problems.append("Thiếu phần của cấu trúc (title gốc có): " + ", ".join(missing))
        ordered = cau_truc.in_order(found, target)
        if not ordered:
            problems.append("Chưa đúng thứ tự cấu trúc")
        return problems

    probs = review(title)

    n = len(title)
    heads = {p.split(":")[0] for p in probs}
    pick = lambda prefix: next(p for p in probs if p.startswith(prefix))  # noqa: E731
    checks = [
        {"ok": not heads & {"Thiếu phần của cấu trúc (title gốc có)", "Chưa đúng thứ tự cấu trúc"},
         "text": "Đúng cấu trúc tuần " + struct["week"] if not heads & {"Thiếu phần của cấu trúc (title gốc có)", "Chưa đúng thứ tự cấu trúc"}
         else "; ".join(p for p in probs if p.startswith(("Thiếu phần", "Chưa đúng thứ tự")))},
        {"ok": 25 <= n <= 200, "text": f"Độ dài {n} ký tự (hàng bán chạy loại này {shape['lo']}–{shape['hi']}, tối đa 200)"
         + (" — hơi ngắn, thêm chi tiết thật của hàng nếu có" if 25 <= n < shape["lo"] - 10 else "")},
        {"ok": not heads & {"Lặp từ 2 lần", "Lặp từ ≥3 lần"},
         "text": "Không lặp từ" if not heads & {"Lặp từ 2 lần", "Lặp từ ≥3 lần"} else friendly(pick("Lặp từ"))},
        {"ok": "Dùng thương hiệu của shop khác" not in heads,
         "text": "Không có thương hiệu shop khác" if "Dùng thương hiệu của shop khác" not in heads else pick("Dùng thương hiệu")},
    ]  # fmt: skip
    made = [p for p in probs if p.startswith(("Thêm dịp dùng", "Thêm loại sản phẩm", "Thêm đặc điểm"))]
    checks.append({"ok": not made, "text": "; ".join(made) if made else "Không bịa thêm đặc điểm, loại hàng, dịp dùng"
                   if english_source else "Thông tin bằng tiếng Việt: tự xem AI có bịa thêm đặc điểm không"})  # fmt: skip
    lost_p = [p for p in probs if p.startswith("Bỏ mất")]
    checks.append({"ok": not lost_p, "text": lost_p[0] if lost_p else "Giữ đủ từ quan trọng của title gốc"})
    stuffed = [p for p in probs if p.startswith("Nhồi")]
    checks.append({"ok": not stuffed, "text": "; ".join(stuffed) if stuffed else "Không nhồi từ chung chung hay quá nhiều dịp dùng"})
    aud = [p for p in probs if p.startswith("Nhắc đối tượng")]
    if aud:
        checks.append({"ok": False, "text": aud[0]})
    others = [friendly(p) for p in probs if not p.startswith(("Lặp từ", "Dùng thương hiệu", "Quá dài", "Quá ngắn", "Thêm dịp",
                                                              "Thêm loại", "Thêm đặc điểm", "Bỏ mất", "Thiếu phần",
                                                              "Chưa đúng thứ tự", "Nhắc đối tượng", "Nhồi"))]  # fmt: skip
    checks.append({"ok": not others, "text": "Đạt các luật TikTok khác (viết hoa, ký tự, từ quảng cáo, năm…)" if not others
                   else "; ".join(others)})  # fmt: skip
    added = list(dict.fromkeys(w for w in words(title) if w.lower() not in have and w.lower() not in SMALL_WORDS)) \
        if english_source else []  # fmt: skip
    return {"title": title, "chars": n, "checks": checks, "added": added, "tries": 1, "removed": [], "type": used, "type_by": type_by, "week": struct["week"], "target": target,
            "before": cau_truc.tag(original, brands) if original else [], "after": cau_truc.tag(title, brands)}  # fmt: skip


def main() -> None:
    main_errors(write)


def main_errors(fn) -> None:  # noqa: ANN001
    """Đọc yêu cầu từ stdin, chạy fn, in kết quả; lỗi AI được dịch sang tiếng Việt dễ hiểu."""
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        out = fn(json.loads(sys.stdin.read() or "{}"))
    except ValueError as e:
        out = {"error": str(e)}
    except Exception as e:  # noqa: BLE001 - báo lỗi AI lên giao diện
        msg = str(e)
        if re.search(r"\b503\b|UNAVAILABLE|overloaded", msg):
            msg = "AI đang quá tải (lỗi 503). Chờ một lát rồi bấm lại."
        elif re.search(r"\b429\b|quota|RESOURCE_EXHAUSTED", msg, re.I):
            msg = "AI hết hạn mức (lỗi 429). Đổi model trong Cài đặt kết nối hoặc chờ hạn mức làm mới."
        elif re.search(r"Connection ?Error|connection error|Connect(?:ion)? ?(?:refused|timeout)|getaddrinfo", type(e).__name__ + msg, re.I):
            msg = "Không kết nối được tới AI. Kiểm tra mạng (hoặc OmniRoute/Ollama có đang chạy không) rồi bấm lại."
        elif re.search(r"\b401\b|\b403\b|api key", msg, re.I):
            msg = "API key AI bị từ chối. Kiểm tra lại trong Cài đặt kết nối."
        out = {"error": f"{type(e).__name__}: {msg[:300]}" if msg == str(e) else msg}
    print("RESULT_JSON:" + json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
