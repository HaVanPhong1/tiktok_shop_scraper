"""Cấu trúc title theo loại hàng và từ khóa hot theo tuần, học từ dữ liệu đã cào.

- Loại hàng: AI chia (hoc_cau_truc.py, mode classify), lưu nhớ trong prompt/cau_truc/loai_hang_ai.json để title đã
  chia không phải hỏi lại. Title chưa qua AI thì tạm đoán bằng từ khóa (product_type) cho đến lần học sau.
- learn(): code gom title theo loại hàng AI đã chia và đếm số liệu (tỉ lệ title có từng phần, độ dài, ví dụ).
- ai_groups() + apply_ai(): gửi title bán chạy từng loại hàng cho AI (hoc_cau_truc.py); AI quyết định cấu trúc:
  thứ tự phần, phần chính/tùy chọn, độ dài nên viết, quy luật nhận ra. Số liệu code đếm chỉ để tham khảo.
- hot_keywords(): từ/cụm từ tăng lượng bán so với tuần trước (cần 2 tuần dữ liệu), chưa có thì xếp theo tổng bán.
- Hashtag xu hướng (tùy chọn, tốn tiền Apify): TikTok Creative Center, ngành thời trang, 7 ngày gần nhất.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from phan_tich_title import GENERIC, HERE, SMALL_WORDS, competitor_brands, words
from duong_dan import APIFY, STRUCT, TEMPLATES, TUAN
from prompt_tuan import TYPE_EN, product_type

SLOTS = {  # tên phần -> tên tiếng Anh cho AI. Thứ tự ở đây chỉ để hiển thị khi thứ tự học được bằng nhau.
    "Thương hiệu": "Brand", "Đối tượng": "Audience", "Phong cách": "Style", "Màu/họa tiết": "Color/Pattern",
    "Chất liệu": "Material", "Kiểu dáng": "Fit/Silhouette", "Loại hàng": "Product type", "Chi tiết": "Details",
    "Cảm giác": "Comfort/Feel", "Dịp/mùa": "Occasion/Season",
}  # fmt: skip
VOCAB = {
    "Đối tượng": "women's womens women woman ladies lady girls girl juniors teens petite curvy female females",
    "Phong cách": "casual basic sexy elegant vintage retro boho bohemian y2k chic cute minimalist classic trendy "
                  "fashion fashionable streetwear preppy gothic goth romantic feminine aesthetic sporty athletic modest "
                  "simple stylish",
    "Màu/họa tiết": "solid floral print printed prints striped stripe stripes plaid leopard polka dot dots color colors "
                    "colour colorblock black white red pink blue navy green brown beige khaki grey gray purple yellow "
                    "orange cream ivory apricot burgundy wine graphic tie-dye paisley gingham check checked camo animal "
                    "heart allover plain",
    "Chất liệu": "cotton satin silk silky linen polyester knit knitted ribbed rib denim lace mesh chiffon velvet fleece "
                 "modal spandex leather faux sheer seamless waffle jersey tulle crochet corduroy wool cashmere viscose "
                 "rayon nylon sequin sequins textured fabric",
    "Kiểu dáng": "slim fitted fit loose oversized bodycon a-line wide leg high waist waisted high-waisted rise low flare "
                 "flared straight cropped mini midi maxi long short stretch wrap tiered pleated shirred ruched smocked "
                 "backless strapless off-shoulder one-shoulder asymmetrical asymmetric relaxed baggy skinny tight shaping "
                 "sculpting tummy control lifting length",
    "Chi tiết": "neck v-neck crew scoop square halter sleeve sleeves sleeveless long-sleeve short-sleeve spaghetti strap "
                "straps button buttons button-down zip zipper pocket pockets ruffle ruffles ruffled drawstring tie "
                "tie-front split slit trim hem collar collared hooded hood cutout cut-out elastic adjustable padded "
                "underwire wireless push-up lined belted bow front side open shoulder",
    "Cảm giác": "soft comfortable comfy breathable lightweight stretchy warm cozy cool flowy smooth thick thin",
    "Dịp/mùa": "summer winter spring fall autumn party club beach vacation daily everyday office work workout gym yoga "
               "travel date night wedding holiday home lounge sleep christmas halloween valentine outdoor bedtime lounging "
               "sleeping vacations holidays evening dinner cocktail formal prom",
    "Loại hàng": "dress dresses nightdress nightgown gown sundress babydoll chemise nightie slip top tops tank cami "
                 "camisole tee t-shirt shirt blouse crop tube bodysuit jacket coat blazer cardigan sweater hoodie "
                 "sweatshirt vest shacket kimono robe shorts pants trousers jeans leggings joggers skirt skort bottoms "
                 "jumpsuit romper overalls playsuit bra bralette panties thong briefs underwear lingerie shapewear "
                 "corset swimsuit bikini swimwear set sets pajama pajamas pyjama pyjamas pj pjs sleepwear loungewear "
                 "nightwear two-piece 2-piece piece outfit outfits tracksuit knitwear jumper pullover brief clothing clothes",
}
BIGRAMS = {  # cụm 2 từ đọc chung một nghĩa: gắn nhãn theo cụm, không theo từng từ
    "plus size": "Đối tượng", "long sleeve": "Chi tiết", "short sleeve": "Chi tiết", "high waist": "Kiểu dáng",
    "high waisted": "Kiểu dáng", "wide leg": "Kiểu dáng", "tummy control": "Kiểu dáng", "off shoulder": "Kiểu dáng",
    "two piece": "Loại hàng", "polka dot": "Màu/họa tiết", "lace trim": "Chi tiết", "v neck": "Chi tiết",
    "crew neck": "Chi tiết", "going out": "Dịp/mùa", "spaghetti strap": "Chi tiết", "solid color": "Màu/họa tiết",
    "slim fit": "Kiểu dáng", "daily wear": "Dịp/mùa", "lounge wear": "Loại hàng", "tank top": "Loại hàng",
    "crop top": "Loại hàng", "t shirt": "Loại hàng", "pajama set": "Loại hàng", "square neck": "Chi tiết",
}  # fmt: skip
WORD_SLOT = {w: slot for slot, ws in VOCAB.items() for w in ws.split()}
FILLER = {"clothing", "clothes", "apparel", "garment", "garments", "attire", "womenswear", "outfit", "outfits"}  # từ chung chung chỉ để nhồi cho dài
MAX_OCCASIONS = 3  # nhiều hơn là nhồi dịp dùng
MIN_SHARE, OPTIONAL_SHARE = 0.4, 0.2  # có trong >=40% title bán chạy thì là phần chính, 20-40% là phần tùy chọn
AI_TYPES_FILE = STRUCT / "loai_hang_ai.json"  # title (chữ thường) -> loại hàng AI đã chia


def norm(title: str) -> str:
    return re.sub(r"\s+", " ", title.strip().lower())


def type_prompt_id() -> str:
    """Dấu của prompt phân loại: sửa prompt thì kết quả chia cũ bị bỏ, AI chia lại từ đầu."""
    import hashlib

    try:
        return hashlib.sha1((TEMPLATES / "prompt_phan_loai.md").read_bytes()).hexdigest()[:12]
    except OSError:
        return ""


def ai_type_map() -> dict[str, str]:
    try:
        d = json.loads(AI_TYPES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d.get("types", {}) if d.get("prompt") == type_prompt_id() else {}


def save_ai_types(new: dict[str, str]) -> None:
    known = ai_type_map()
    known.update({norm(t): v for t, v in new.items() if v})
    AI_TYPES_FILE.write_text(json.dumps({"prompt": type_prompt_id(), "types": known}, ensure_ascii=False, indent=0),
                             encoding="utf-8")  # fmt: skip


def type_of(title: str, known: dict[str, str] | None = None) -> str:
    """Loại hàng AI đã chia; chưa có thì tạm đoán bằng từ khóa."""
    known = ai_type_map() if known is None else known
    return known.get(norm(title)) or product_type(title)


FILE_RE = re.compile(r"^cau_truc_(\d{4})_W(\d\d)\.json$")


def base(w: str) -> str:
    w = w.lower().strip("'")
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "'s")) else w


def tag(title: str, brands: set[str] | frozenset = frozenset()) -> list[list]:
    """[[từ, phần hoặc None], ...] theo thứ tự trong title."""
    toks, out, i = words(title), [], 0
    while i < len(toks):
        w = toks[i].lower()
        if i + 1 < len(toks) and (pair := f"{w} {toks[i + 1].lower()}".replace("-", " ")) in BIGRAMS:
            out.append([f"{toks[i]} {toks[i + 1]}", BIGRAMS[pair]])
            i += 2
            continue
        slot = "Thương hiệu" if w in brands else WORD_SLOT.get(w) or WORD_SLOT.get(base(w))
        out.append([toks[i], None if w in SMALL_WORDS else slot])
        i += 1
    return out


def order_of(tags: list[list]) -> list[str]:
    """Thứ tự các phần theo lần xuất hiện đầu tiên."""
    return list(dict.fromkeys(s for _, s in tags if s))


def in_order(found: list[str], target: list[str]) -> bool:
    seq = [s for s in found if s in target]
    return seq == sorted(seq, key=target.index)


def learn_group(group: list[dict], brands: set[str]) -> dict:
    weight = {id(x): math.sqrt(max(x["sold"] or 0, 0)) + 1 for x in group}  # căn bậc hai: 1 sản phẩm bán cực nhiều không lấn át
    total = sum(weight.values())
    share, pos, slot_words, product_mentions = Counter(), defaultdict(list), defaultdict(Counter), []
    for x in group:
        tags, w = tag(x["title"], brands), weight[id(x)]
        named = [s for _, s in tags if s]
        product_mentions.append(sum(s == "Loại hàng" for s in named))
        for slot in dict.fromkeys(named):
            share[slot] += w
            pos[slot].append((named.index(slot) / max(len(named) - 1, 1), w))
        for word, slot in tags:
            if slot and slot != "Thương hiệu":
                slot_words[slot][word.lower()] += w

    def wmedian(pairs: list[tuple[float, float]]) -> float:
        pairs, acc = sorted(pairs), 0.0
        for p, w in pairs:
            acc += w
            if acc >= sum(w for _, w in pairs) / 2:
                return p
        return 1.0

    order = sorted(share, key=lambda s: (wmedian(pos[s]), list(SLOTS).index(s)))
    parts = [{"slot": s, "en": SLOTS[s], "share": round(share[s] / total * 100),
              "main": share[s] / total >= MIN_SHARE, "words": [w for w, _ in slot_words[s].most_common(8)]}
             for s in order if s != "Thương hiệu" and share[s] / total >= OPTIONAL_SHARE]  # fmt: skip
    top = sorted(group, key=lambda x: x["sold"] or 0, reverse=True)
    best = top[: max(1, len(top) // 4)] if len(top) >= 8 else top
    chars = sorted(x["chars"] for x in best)
    lo, hi = chars[len(chars) // 4], min(200, chars[(len(chars) * 3) // 4])
    target = [p["slot"] for p in parts if p["main"]]

    def fit(x: dict) -> tuple:
        found = order_of(tag(x["title"], brands))
        return ("Thương hiệu" not in found, not x["issues"], sum(s in found for s in target) + in_order(found, target),
                x["sold"] or 0)  # fmt: skip

    example = max(top[:15], key=fit) if top else None
    return {"count": len(group), "lo": lo, "hi": max(hi, lo), "parts": parts,
            "formula": " + ".join(f"[{p['slot']}]" for p in parts if p["main"]),
            "product_names": round(sum(product_mentions) / len(product_mentions), 1) if product_mentions else 0,
            "brand_share": round(share["Thương hiệu"] / total * 100),
            "all_share": {s: round(share[s] / total * 100) for s in share},
            "all_words": {s: [w for w, _ in c.most_common(8)] for s, c in slot_words.items()},
            "example": {"title": example["title"], "sold": example["sold"], "tags": tag(example["title"], brands)}
            if example else None}  # fmt: skip


def learn(items: list[dict], week: str, picked: bool) -> dict:
    """Cấu trúc cho từng loại hàng (loại có >=4 sản phẩm) và cho tất cả."""
    brands = competitor_brands(items) if items else set()
    groups: dict[str, list[dict]] = defaultdict(list)
    known = ai_type_map()
    for x in items:
        groups[type_of(x["title"], known)].append(x)
    types = {name: learn_group(g, brands) for name, g in sorted(groups.items(), key=lambda kv: -len(kv[1])) if len(g) >= 4}
    return {"week": week, "count": len(items), "picked": picked, "made": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "all": learn_group(items, brands) if items else None, "types": types, "brands": sorted(brands)}


AI_TITLES, AI_GROUPS = 20, 10  # mỗi loại hàng gửi AI tối đa 20 title bán chạy nhất, tối đa 10 loại hàng
ALL = "Tất cả loại hàng"


def _groups(items: list[dict], struct: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    known = ai_type_map()
    for x in items:
        if (t := type_of(x["title"], known)) in struct["types"]:
            out[t].append(x)
    return {**out, ALL: list(items)}


def ai_groups(items: list[dict], struct: dict) -> dict:
    """Title bán chạy từng loại hàng để gửi AI học cấu trúc."""
    groups = list(_groups(items, struct).items())
    groups = groups[: AI_GROUPS - 1] + [g for g in groups if g[0] == ALL] if len(groups) > AI_GROUPS else groups
    import hashlib

    try:
        prompt = (TEMPLATES / "prompt_hoc_cau_truc.md").read_bytes()
    except OSError:
        prompt = b""
    out = {}
    for name, g in dict(groups).items():
        titles = [{"title": x["title"], "sold": x["sold"]}
                  for x in sorted(g, key=lambda x: x["sold"] or 0, reverse=True)[:AI_TITLES]]  # fmt: skip
        sig = hashlib.sha1(prompt + json.dumps([name, titles], ensure_ascii=False).encode()).hexdigest()[:16]
        out[name] = {"en": TYPE_EN.get(name, "Any product type"), "titles": titles, "sig": sig}
    return out


def reuse_ai(groups: dict) -> tuple[dict, list[dict]]:
    """Loại hàng có cùng title bán chạy và cùng prompt như lần học trước thì dùng lại câu trả lời AI cũ (không gọi lại)."""
    prev = latest() or {}
    old = {n: s for n, s in [*prev.get("types", {}).items(), (ALL, prev.get("all"))]
           if s and s.get("learned_by") == "AI" and s.get("ai_raw") and s.get("ai_sig")}  # fmt: skip
    keep = [{**old[n]["ai_raw"], "type": n} for n, g in groups.items() if n in old and old[n]["ai_sig"] == g["sig"]]
    kept = {t["type"] for t in keep}
    return {n: g for n, g in groups.items() if n not in kept}, keep


def apply_ai(struct: dict, ai: dict, items: list[dict], sent: dict | None = None) -> dict:
    """Thay cấu trúc code đếm bằng cấu trúc AI học. Loại hàng AI bỏ sót thì giữ bản code và ghi rõ."""
    en_slot = {v.lower(): k for k, v in SLOTS.items() if k != "Thương hiệu"}
    found = {str(t.get("type", "")).strip(): t for t in ai.get("types", []) if isinstance(t, dict)}
    groups, brands = _groups(items, struct), set(struct.get("brands") or [])
    for name in [*struct["types"], ALL]:
        s = struct["all"] if name == ALL else struct["types"][name]
        t = found.get(name)
        if not s:
            continue
        if not t:
            s["learned_by"] = "code"
            continue
        parts, seen = [], set()
        for p in t.get("slots") or []:
            slot = en_slot.get(str(p.get("slot", "")).strip().lower()) if isinstance(p, dict) else None
            if slot and slot not in seen:
                seen.add(slot)
                ex = [str(w)[:40] for w in p.get("examples") or [] if str(w).strip()]
                parts.append({"slot": slot, "en": SLOTS[slot], "share": s["all_share"].get(slot, 0),
                              "main": bool(p.get("required")), "words": ex[:8] or s["all_words"].get(slot, [])})  # fmt: skip
        if not parts:
            s["learned_by"] = "code"
            continue
        try:
            lo, hi = int(t.get("min_chars") or s["lo"]), int(t.get("max_chars") or s["hi"])
        except (TypeError, ValueError):
            lo, hi = s["lo"], s["hi"]
        lo = min(max(lo, 25), 200)
        s.update(parts=parts, lo=lo, hi=min(max(hi, lo), 200), learned_by="AI", ai_raw=t,
                 ai_sig=(sent or {}).get(name, {}).get("sig", ""),
                 formula=" + ".join(f"[{p['slot']}]" for p in parts if p["main"]),
                 patterns=[str(x)[:200] for x in t.get("patterns") or [] if str(x).strip()][:5])  # fmt: skip
        pick = str(t.get("example_title") or "").strip().lower()
        ex = next((x for x in groups.get(name, []) if x["title"].strip().lower() == pick), None) if pick else None
        if ex:
            s["example"] = {"title": ex["title"], "sold": ex["sold"], "tags": tag(ex["title"], brands)}
    struct["learned_by"] = "AI"
    return struct


def for_type(struct: dict, ptype: str) -> tuple[dict | None, str]:
    """Cấu trúc của loại hàng, loại ít dữ liệu thì dùng cấu trúc chung."""
    if ptype in struct.get("types", {}):
        return struct["types"][ptype], ptype
    return struct.get("all"), "Tất cả loại hàng"


# ------------------------------------------------------------------ TỪ KHÓA HOT
def grams(title: str, brands: set[str]) -> set[str]:
    ws = [w.lower() for w in words(title)]
    out = set()
    for n in (1, 2):
        for i in range(len(ws) - n + 1):
            g = ws[i : i + n]
            if g[0] in SMALL_WORDS or g[-1] in SMALL_WORDS or set(g) & brands or all(w in GENERIC for w in g):
                continue
            if n == 1 and len(g[0]) < 3:
                continue
            out.add(" ".join(g))
    return out


def prev_snapshot(week: str) -> tuple[str, dict]:
    """Ảnh chụp tuần trước gần nhất trong thư mục tuan/ (prompt_tuan.py lưu mỗi tuần)."""
    files = sorted(f for f in TUAN.glob("*-W*.json") if f.stem < week)
    if not files:
        return "", {}
    try:
        return files[-1].stem, json.loads(files[-1].read_text(encoding="utf-8"))
    except ValueError:
        return "", {}


def hot_keywords(items: list[dict], week: str, top: int = 15) -> dict:
    brands = competitor_brands(items) if items else set()
    prev_week, prev = prev_snapshot(week)
    prev_grams = set().union(*(grams(p.get("title", ""), brands) for p in prev.values())) if prev else set()
    score, count, before, types = Counter(), Counter(), Counter(), defaultdict(Counter)
    known = ai_type_map()
    for x in items:
        old = prev.get(x["key"])
        gain = max((x["sold"] or 0) - (old.get("sold") or 0), 0) if old else 0
        value = gain if prev else (x["sold"] or 0)
        for g in grams(x["title"], brands):
            score[g] += value
            count[g] += 1
            before[g] += (old or {}).get("sold") or 0
            types[g][type_of(x["title"], known)] += 1
    rows = []
    for g, s in score.most_common():
        if count[g] < 2 or s <= 0:
            continue
        slot = BIGRAMS.get(g.replace("-", " ")) or WORD_SLOT.get(g) or WORD_SLOT.get(base(g.split()[-1]))
        if not prev and (slot == "Đối tượng" or (slot == "Loại hàng" and " " not in g)):
            continue  # chưa có tuần trước: bỏ từ hiển nhiên (women's, dress) để còn lại từ mô tả đáng chú ý
        rows.append({"keyword": g, "slot": slot or "", "score": s, "products": count[g],
                     "growth": round(s / before[g] * 100) if prev and before[g] else None,
                     "new": bool(prev) and g not in prev_grams, "type": types[g].most_common(1)[0][0]})  # fmt: skip
        if len(rows) >= top * 3:
            break
    rows = drop_parts(rows)[:top]
    basis = (f"lượng bán tăng thêm so với tuần {prev_week}" if prev
             else "tổng đã bán (chưa có tuần trước để so tăng trưởng; tuần sau lấy dữ liệu tiếp sẽ thấy từ nào đang lên)")  # fmt: skip
    return {"week": week, "prev": prev_week, "basis": basis, "rows": rows}


def drop_parts(rows: list[dict]) -> list[dict]:
    """Bỏ từ đơn đã nằm trong một cụm 2 từ có điểm gần bằng (summer + summer dress -> giữ cụm)."""
    keep = []
    for r in rows:
        if " " not in r["keyword"] and any(r["keyword"] in o["keyword"].split() and o["score"] >= r["score"] * 0.85
                                           for o in rows if " " in o["keyword"]):  # fmt: skip
            continue
        keep.append(r)
    return keep


# ------------------------------------------------------------------ HASHTAG XU HƯỚNG (APIFY, TÙY CHỌN)
HASHTAG_ACTOR = "khadinakbar~tiktok-trending-hashtags-scraper"
HASHTAG_COST_CAP = 0.20  # USD tối đa mỗi lần chạy (thường khoảng $0.10 cho 50 hashtag)
HASHTAG_DIR = APIFY
SLANG = {"ootd", "fyp", "foryou", "foryoupage", "viral", "tiktok", "trend", "trending", "grwm", "haul", "tiktokshop"}
tag_state: dict = {"status": "", "message": "", "started": None, "finished": None}
tag_lock = threading.Lock()


def hashtag_file(week: str) -> Path:
    return HASHTAG_DIR / f"hashtag_{week.replace('-', '_')}.json"


def start_hashtags(token: str, week: str) -> None:
    if not token:
        raise ValueError("Chưa có token Apify. Vào Cài đặt kết nối để nhập.")
    with tag_lock:
        if tag_state["status"] == "chay":
            raise ValueError("Đang lấy hashtag, chờ chạy xong.")
        tag_state.update(status="chay", message="Đang gửi yêu cầu lên Apify…", started=time.time(), finished=None)
    threading.Thread(target=hashtag_work, args=(token, week), daemon=True).start()


def run_actor(token: str, body: dict) -> list[dict]:
    from apify_ui import call

    run = call("POST", f"/v2/acts/{HASHTAG_ACTOR}/runs?maxTotalChargeUsd={HASHTAG_COST_CAP}&timeout=300", token, body)["data"]
    end = time.time() + 420
    while run["status"] in ("READY", "RUNNING"):
        if time.time() > end:
            raise RuntimeError("Apify chạy quá 7 phút.")
        tag_state["message"] = "Apify đang lấy hashtag xu hướng…"
        time.sleep(4)
        run = call("GET", f"/v2/actor-runs/{run['id']}", token)["data"]
    if run["status"] != "SUCCEEDED":
        return []
    items = call("GET", f"/v2/datasets/{run['defaultDatasetId']}/items?clean=1&format=json", token, timeout=120)
    return items if isinstance(items, list) else []


def hashtag_work(token: str, week: str) -> None:
    try:
        items = run_actor(token, {"country": "US", "industry": "Fashion & Apparel", "timePeriod": "7",
                                  "fullRankings": True, "maxResults": 50})  # fmt: skip
        if not items:  # bảng xếp hạng đầy đủ không có: lấy danh sách gộp mọi ngành rồi lọc thời trang khi hiển thị
            tag_state["message"] = "Thử danh sách gộp các ngành…"
            items = run_actor(token, {"country": "US", "timePeriod": "7", "allIndustryLists": True, "maxResults": 60})
        if not items:
            raise RuntimeError("Apify không trả về hashtag nào. Thử lại sau.")
        HASHTAG_DIR.mkdir(exist_ok=True)
        hashtag_file(week).write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        tag_state.update(status="xong", message=f"Đã lấy {len(items)} hashtag.", finished=time.time())
    except Exception as e:  # noqa: BLE001 - báo lên giao diện
        tag_state.update(status="loi", message=str(e)[:300], finished=time.time())


def split_tag(name: str, vocab: set[str]) -> list[str] | None:
    """Tách hashtag dính liền thành từ (summerdress -> summer dress) bằng từ điển lấy từ title."""
    name, best = name.lower(), {0: []}
    for i in range(len(name)):
        if i not in best:
            continue
        for j in range(i + 2, min(len(name), i + 20) + 1):
            if name[i:j] in vocab and (j not in best or len(best[i]) + 1 < len(best[j])):
                best[j] = best[i] + [name[i:j]]
    return best.get(len(name))


def hashtags(items: list[dict], week: str) -> dict:
    """Hashtag đã lấy cho tuần này (mới nhất nếu tuần này chưa lấy), kèm cách dùng được trong title hay không."""
    files = sorted(HASHTAG_DIR.glob("hashtag_*.json"))
    path = hashtag_file(week) if hashtag_file(week).exists() else (files[-1] if files else None)
    rows = []
    if path:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            raw = []
        title_words = {w.lower() for x in items for w in words(x["title"])}
        vocab = {w for w in title_words | set(WORD_SLOT) | {"y2k"} if w.isalnum() and len(w) >= 2}
        for h in sorted(raw, key=lambda h: h.get("rank") or 999):
            inds = " ".join([h.get("industry_name") or "", *(h.get("hashtag_industries") or [])])
            if "Fashion" not in inds and "All Industries" not in inds and "Apparel" not in inds:
                continue
            parts = split_tag(h.get("hashtag_name") or "", vocab)
            usable = bool(parts) and not set(parts) & SLANG and any(p in title_words and p not in GENERIC | SMALL_WORDS
                                                                    for p in parts)  # fmt: skip
            rows.append({"tag": h.get("hashtag_name"), "stage": h.get("trend_stage") or "", "views": h.get("video_views"),
                         "posts": h.get("post_count"), "words": " ".join(parts) if parts else "", "usable": usable})  # fmt: skip
    week_of_file = re.search(r"(\d{4})_(W\d\d)", path.name) if path else None
    return {"rows": rows[:40], "week": f"{week_of_file[1]}-{week_of_file[2]}" if week_of_file else "",
            "state": dict(tag_state), "cost": HASHTAG_COST_CAP}


# ------------------------------------------------------------------ LƯU + PROMPT CẤU TRÚC
def save(struct: dict, hot: dict, tags: dict) -> tuple[Path, Path]:
    stamp = struct["week"].replace("-", "_") or datetime.now().strftime("%Y%m%d")
    data = STRUCT / f"cau_truc_{stamp}.json"
    data.write_text(json.dumps({**struct, "hot": hot["rows"], "hot_basis": hot["basis"],
                                "hashtags": [h for h in tags["rows"] if h["usable"]]}, ensure_ascii=False, indent=1),
                    encoding="utf-8")  # fmt: skip
    prompt = STRUCT / f"prompt_cau_truc_{stamp}.md"
    prompt.write_text(structure_prompt(json.loads(data.read_text(encoding="utf-8"))), encoding="utf-8")
    return data, prompt


def attach_hashtags(tags: dict) -> None:
    """Hashtag lấy sau khi đã lưu cấu trúc cùng tuần: ghi thêm vào cấu trúc và prompt cấu trúc."""
    d = latest()
    if not d or d["week"] != tags.get("week"):
        return
    path = STRUCT / d.pop("file")
    d["hashtags"] = [h for h in tags["rows"] if h["usable"]]
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    (STRUCT / path.name.replace("cau_truc_", "prompt_cau_truc_").replace(".json", ".md")).write_text(structure_prompt(d), encoding="utf-8")


def latest() -> dict | None:
    files = sorted(f for f in STRUCT.glob("cau_truc_*.json") if FILE_RE.match(f.name))
    if not files:
        return None
    try:
        return {**json.loads(files[-1].read_text(encoding="utf-8")), "file": files[-1].name}
    except ValueError:
        return None


def structure_block(name: str, s: dict) -> list[str]:
    en = TYPE_EN.get(name, name if name != "Tất cả loại hàng" else "Any product type")
    lines = [f"### {en} ({s['count']} titles; best sellers are {s['lo']}-{s['hi']} characters)",
             "Order: " + " + ".join(f"[{p['en']}]" for p in s["parts"] if p["main"])]  # fmt: skip
    for p in s["parts"]:
        lines.append(f"- {p['en']}{'' if p['main'] else ' (optional)'}: in {p['share']}% of titles, e.g. {', '.join(p['words'][:6])}")
    if s["product_names"] >= 1.6:
        lines.append(f"- Best sellers name the product type about {s['product_names']:.0f} times, each time with a DIFFERENT specific product word (never Clothing/Apparel/Garment/Outfit filler).")
    for pat in s.get("patterns") or []:
        lines.append(f"- Best sellers: {pat}")
    if s.get("example"):
        lines.append(f"- Example of the structure (do not copy its facts): {s['example']['title']}")
    return lines


def structure_prompt(d: dict) -> str:
    out = [
        f"# TikTok Shop US title structure — week {d['week']}",
        "",
        f"You rewrite product titles for TikTok Shop US (womenswear & underwear). The structures below were learned from "
        f"{d['count']} best-selling titles scraped this week{' by an AI analyst' if d.get('learned_by') == 'AI' else ''}. Give the user the original title (and any verified facts); "
        "you return ONE new title that follows the structure of its product type.",
        "",
        "## Rules (TikTok Shop US)",
        "- Use only facts from the original title and the verified facts. Never add a material, fit, colour, occasion, "
        "season, size, quantity or product type that is not given. A slot with no fact stays empty.",
        "- Keep every distinctive word of the original (pattern, construction, design feature) unless it breaks a rule.",
        "- Follow the slot order of the product type. A synonym of the product type may be added only if it is a specific, "
        "true name for this item (Dress, Sundress, Midi Dress). Never pad with generic words: Clothing, Clothes, Apparel, "
        "Garment, Attire, Womenswear, Outfit (Outfit only for a real set).",
        f"- At most {MAX_OCCASIONS} occasion/season words, the most relevant ones from the given facts.",
        "- 25-200 characters; aim for the best-seller range of the product type. Never over 200.",
        "- Each word appears once (singular and plural count as the same word). No keyword stuffing.",
        "- Name the audience once (Women's); do not add Ladies, Female or Girls as extra keywords.",
        "- Title Case; small words lowercase: a, an, the, and, or, but, nor, for, in, on, at, by, from, of, with, to.",
        "- No brand or shop names of other sellers, no years, no holidays or sale events, no promo or subjective words "
        "(best, hot, sale, cheap, free shipping, perfect, top quality), no emoji or symbols, no size or colour lists.",
        "- Output only the new title on one line.",
        "",
        "## Structure by product type",
    ]
    for name, s in d.get("types", {}).items():
        out += ["", *structure_block(name, s)]
    if d.get("all"):
        out += ["", *structure_block("Tất cả loại hàng", d["all"])]
    if d.get("hot"):
        out += ["", "## Hot keywords this week (use one only if it is true for the product)",
                ", ".join(r["keyword"] for r in d["hot"][:15])]  # fmt: skip
    if d.get("hashtags"):
        out += ["", "## Trending TikTok fashion hashtags as words (use one only if it is true for the product)",
                ", ".join(h["words"] for h in d["hashtags"][:12])]  # fmt: skip
    return "\n".join(out) + "\n"
