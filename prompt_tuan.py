"""
Prompt tuần: mỗi tuần nạp dữ liệu Apify mới, so với tuần trước, rồi tạo
  - 1 prompt chung (đủ công thức title cho mọi loại hàng: dán vào AI 1 lần rồi hỏi từng sản phẩm),
  - 1 prompt riêng cho từng loại hàng,
  - 1 file Excel cùng định dạng file cào để tab 2 của giao diện đọc được.

Cách dùng (trong thư mục tool):
  .venv\\Scripts\\python prompt_tuan.py du_lieu.json            # file tải từ Apify (JSON, CSV hoặc Excel)
  .venv\\Scripts\\python prompt_tuan.py --run <link hoặc mã lần chạy Apify>   # cần APIFY_TOKEN trong .env
  .venv\\Scripts\\python prompt_tuan.py --apify      # tự chạy Apify rồi tạo prompt (dùng cho lịch hằng tuần)

Đọc được kết quả của các Actor: pro100chok/tiktok-shop-scraper-usage, storequant/tiktok-shop-products-sales,
lergassy/tiktok-shop-top-products-scraper (và file Excel do scrape_tiktok_shop.py tạo).
"""

import argparse
import csv
import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median

from dotenv import load_dotenv
from openpyxl import Workbook, load_workbook

from phan_tich_title import (DESCRIPTION_POLICY, LISTING_RULES, POLICY_SUMMARY, PRODUCT_PLACEHOLDER, build_prompt,
                             check_title, keyword_table, length_note)  # fmt: skip
from scrape_tiktok_shop import HERE, PRODUCT_ID, sold_number

# ============================================================================
# 1. CẤU HÌNH: sửa ở đây nếu cần
# ============================================================================

# Loại hàng, kiểm theo thứ tự (dòng trên thắng). Thêm loại mới: thêm 1 dòng (tên, mẫu từ khóa trong title).
TYPES = [
    ("Đồ ngủ & mặc nhà", r"pajama|pyjama|sleepwear|nightdress|nightgown|nightwear|sleep slip|loungewear set"),
    ("Đồ lót & định hình", r"shapewear|faja|waist trainer|\bbras?\b|bralette|panties|lingerie|nipple|body adhesive|"
                           r"tights|pantyhose|stockings|socks|booty boxer|bodysuit"),
    ("Set 2-3 món", r"2-piece|two-piece|3-piece|two piece|2 piece|matching set|scrubs set"),
    ("Váy & jumpsuit", r"\bdress(es)?\b|sundress|romper|jumpsuit"),
    ("Quần & chân váy", r"pants|shorts|jeans|skirt|skort|trousers|sweatpants|culotte|leggings"),
    ("Áo & áo khoác", r"top|tee|t-shirt|blouse|shirt|cami|tank|hoodie|sweatshirt|sweater|cardigan|coat|jacket|vest|"
                      r"poncho|jumper|pullover"),
]  # fmt: skip
OTHER = "Khác"

# Shop lớn: vẫn học, nhưng gắn nhãn 'big shop' (bán còn nhờ thương hiệu/creator). Bỏ hẳn: chạy với --chi-shop-nho. Thêm tên vào file shop_lon.txt (mỗi dòng 1 shop).
BIG_SHOPS = {"Tillys", "Fashion Nova", "Hanes", "Comfrt", "Cider", "Edikted", "Halara Glam", "Shapermint US",
             "AELFRIC EDEN", "Dokotoo", "Grace Karin", "BOOMBA US", "BONDIE", "chicme", "ubras store", "WindsorStore",
             "AUTOMET", "Pacsun", "KKPeople"}  # fmt: skip
REPEAT_IS_BIG = 2  # shop có từ chừng này sản phẩm trong cùng bộ dữ liệu cũng coi là shop lớn

# Lỗi hay gặp mà bộ kiểm tra title chung chưa bắt
EXTRA_ISSUES = [
    (r"#|【|\[", "Hashtag/ký hiệu"), (r"holiday haul|christmas|back[- ]to[- ]school|black ?friday|cyber monday", "Tên dịp sale"),
    (r"global picks|creator.s pick|newarrivals|sohochic", "Nhãn chiến dịch"),
    (r"% off|\bsale\b", "Khuyến mãi trong title"), (r"china made|us/cn shipping", "Vận chuyển/xuất xứ"),
    (r"recommended to buy|true to size", "Hướng dẫn size"), (r"\bwomenswear\b", "Nhồi tên danh mục"),
]  # fmt: skip

# Từ không mang thông tin (bỏ khỏi danh sách từ khóa)
STOP = {"women's", "women", "womens", "for", "wear", "for women", "all", "womenswear", "ladies", "lady", "style",
        "fashion", "design", "and", "with", "the", "clothes", "clothing", "china", "made", "picks", "global", "surface", "y", "k"}

from duong_dan import APIFY, EXCEL, PROMPT_TUAN, TEMPLATES, TUAN  # noqa: E402

# ============================================================================
# 2. ĐỌC DỮ LIỆU (file Apify, file cào, hoặc tải thẳng từ Apify)
# ============================================================================

KEYS = {  # tên cột của các nguồn khác nhau -> tên chung
    "title": ["title", "Title"],
    "sold": ["salesVolume", "soldCount", "sold", "Đã bán", "unitsSoldTotal"],
    "sold_period": ["unitsSold"],  # lượng bán trong kỳ (storequant, lergassy)
    "price": ["currentPrice", "price", "avgSellingPrice", "minPrice", "Giá"],
    "shop": ["sellerName", "shopName", "Tên shop", "sellerId"],
    "url": ["productUrl", "url", "Link"],
    "id": ["productId"],
    "category": ["Danh mục", "categoryL2", "category"],
}


def pick(row: dict, field: str):
    for k in KEYS[field]:
        if row.get(k) not in (None, ""):
            return row[k]
    return None


def read_rows(path: Path) -> list[dict]:
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else data.get("items", [])
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    ws = load_workbook(path, read_only=True).active
    rows = ws.iter_rows(values_only=True)
    head = [str(h or "").strip() for h in next(rows, [])]
    return [dict(zip(head, r)) for r in rows]


def fetch_run(run: str) -> Path:
    """Tải kết quả 1 lần chạy Apify (dán link console hoặc mã run). Lưu vào du_lieu/apify/ để dùng lại."""
    token = os.environ.get("APIFY_TOKEN", "").strip()
    if not token:
        sys.exit("Thiếu APIFY_TOKEN trong .env (lấy ở Apify Console > Settings > API & Integrations).")
    run_id = (re.search(r"runs/([A-Za-z0-9]+)", run) or re.match(r"([A-Za-z0-9]+)$", run.strip()) or [None, None])[1]
    if not run_id:
        sys.exit(f"Không đọc được mã lần chạy từ: {run}")
    req = urllib.request.Request(f"https://api.apify.com/v2/actor-runs/{run_id}/dataset/items?clean=1&format=json",
                                 headers={"Authorization": f"Bearer {token}"})  # fmt: skip
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    out = APIFY / f"{run_id}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(data)
    return out


APIFY_ACTOR = "pro100chok~tiktok-shop-scraper-usage"
DEFAULT_CATEGORY_URLS = "https://shop.tiktok.com/us/c/womenswear-underwear/601152"


def run_apify() -> Path:
    """Tự chạy Actor trên Apify (tính phí vào tài khoản Apify của bạn), chờ xong rồi lưu kết quả vào du_lieu/apify/.
    Danh mục lấy từ APIFY_CATEGORY_URLS trong .env (nhiều link cách nhau bằng dấu chấm phẩy)."""
    token = os.environ.get("APIFY_TOKEN", "").strip()
    if not token:
        sys.exit("Thiếu APIFY_TOKEN trong .env (lấy ở Apify Console > Settings > API & Integrations).")
    urls = [u.strip() for u in (os.environ.get("APIFY_CATEGORY_URLS") or DEFAULT_CATEGORY_URLS).split(";") if u.strip()]
    limit = int(os.environ.get("APIFY_MAX_ITEMS") or 100)
    cap = float(os.environ.get("APIFY_MAX_USD") or 1)  # trần chi phí mỗi lần chạy
    body = json.dumps({"region": "us", "scrapeType": "category", "categoryUrls": urls, "maxItems": limit,
                       "includeReviews": False}).encode()  # fmt: skip
    url = (f"https://api.apify.com/v2/acts/{APIFY_ACTOR}/run-sync-get-dataset-items"
           f"?clean=1&format=json&timeout=280&maxTotalChargeUsd={cap}")  # fmt: skip
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})  # fmt: skip
    print(f"Đang chạy Apify: {len(urls)} danh mục, tối đa {limit} sản phẩm mỗi danh mục, trần ${cap:g}...")
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        sys.exit(f"Apify báo lỗi {e.code}: {e.read().decode(errors='replace')[:300]}")
    if not json.loads(data):
        sys.exit("Apify chạy xong nhưng không có sản phẩm nào (xem lại link danh mục hoặc Log trên Apify).")
    out = APIFY / f"{datetime.now():%Y%m%d_%H%M}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(data)
    print(f"Đã lưu dữ liệu: {out}")
    return out


def product_type(title: str, category: str = "") -> str:
    title = re.split(r"\b(?:pairs?|goes|go|matches|match|style it) with\b", title, flags=re.I)[0]  # "Pairs with Jeans" không phải quần
    for name, rx in TYPES:
        if re.search(rx, title, re.I):
            return name
    return OTHER


def issues_of(title: str) -> list[str]:
    found = check_title(title)
    found += [msg for rx, msg in EXTRA_ISSUES if re.search(rx, title, re.I)]
    return list(dict.fromkeys(found))


def load(paths: list[Path]) -> list[dict]:
    best: dict[str, dict] = {}
    for p in paths:
        for row in read_rows(p):
            if row.get("type") in ("notice", "error") or row.get("rowType") in ("notice", "error"):
                continue
            title = str(pick(row, "title") or "").strip()
            if not title:
                continue
            url = str(pick(row, "url") or "")
            pid = str(pick(row, "id") or (PRODUCT_ID.search(url) or [None, ""])[1] or title.lower())
            sold = sold_number(pick(row, "sold"))
            period = sold_number(pick(row, "sold_period"))
            item = {"id": pid, "title": title, "sold": sold if sold is not None else period, "sold_period": period,
                    "price": str(pick(row, "price") or ""), "shop": str(pick(row, "shop") or ""), "url": url,
                    "type": product_type(title), "issues": issues_of(title)}  # fmt: skip
            if pid not in best or (item["sold"] or 0) > (best[pid]["sold"] or 0):
                best[pid] = item
    items = list(best.values())
    big = BIG_SHOPS | {s.strip() for s in (HERE / "shop_lon.txt").read_text(encoding="utf-8").splitlines() if s.strip()} \
        if (HERE / "shop_lon.txt").exists() else BIG_SHOPS  # fmt: skip
    count = Counter(x["shop"] for x in items if x["shop"])
    for x in items:
        x["big"] = x["shop"] in big or count[x["shop"]] >= REPEAT_IS_BIG
    return items


# ============================================================================
# 3. SO VỚI TUẦN TRƯỚC
# ============================================================================


def week_id(day: datetime) -> str:
    y, w, _ = day.isocalendar()
    return f"{y}-W{w:02d}"


def compare(items: list[dict], week: str, out: Path) -> str | None:
    """Lưu ảnh chụp tuần này; nếu có tuần trước thì tính lượng bán thêm trong tuần cho từng sản phẩm."""
    folder = TUAN
    path = folder / f"{week}.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}  # cùng tuần: gộp thêm
    old.update({x["id"]: {"title": x["title"], "sold": x["sold"], "type": x["type"]} for x in items})
    path.write_text(json.dumps(old, ensure_ascii=False, indent=0), encoding="utf-8")
    earlier = sorted(p for p in folder.glob("*-W*.json") if p.stem < week)
    if not earlier:
        return None
    prev = json.loads(earlier[-1].read_text(encoding="utf-8"))
    for x in items:
        p = prev.get(x["id"])
        x["new"] = p is None
        x["gain"] = x["sold"] - p["sold"] if p and x["sold"] is not None and p["sold"] is not None else None
    return earlier[-1].stem


# ============================================================================
# 4. PROMPT
# ============================================================================


def ranked(group: list[dict], weekly: bool) -> list[dict]:
    """Xếp theo lượng bán trong tuần nếu có, không thì theo lượng bán của kỳ/tổng."""
    if weekly:
        return sorted(group, key=lambda x: (x.get("gain") is None, -(x.get("gain") or 0), -(x["sold"] or 0)))
    return sorted(group, key=lambda x: -(x["sold_period"] or x["sold"] or 0))


def score(x: dict, weekly: bool) -> int:
    return (x.get("gain") or 0) if weekly else (x["sold_period"] or x["sold"] or 0)


def units(x: dict, weekly: bool) -> str:
    if weekly and x.get("gain") is not None:
        return f"+{x['gain']:,} sold this week"
    if weekly and x.get("new"):
        return f"new in the list, {x['sold'] or 0:,} sold in total"
    return f"{x['sold_period']:,} sold in the period" if x["sold_period"] else f"{x['sold'] or 0:,} sold"


def tag(x: dict, weekly: bool) -> str:
    """Nhãn đứng trước mỗi title mẫu: lượng bán, giá, có phải shop lớn không."""
    price = re.sub(r"[^\d.,]", "", x["price"] or "")
    parts = [units(x, weekly)] + ([f"${price}"] if price else []) + (["big shop"] if x["big"] else [])
    return "[" + " | ".join(parts) + "]"


def examples(group: list[dict], weekly: bool, n: int = 8, min_small: int = 3) -> list[dict]:
    """Mẫu tốt nhất, nhưng luôn giữ ít nhất vài mẫu của shop vừa/nhỏ để không bị shop lớn lấn át."""
    order = ranked(group, weekly)
    pick = order[:n]
    for x in order[n:]:
        if sum(not y["big"] for y in pick) >= min_small:
            break
        if not x["big"]:
            pick.append(x)
    return pick


def target(group: list[dict]) -> str:
    """Khoảng độ dài nên nhắm tới: giữa phần tư thứ nhất và thứ ba, không quá 200."""
    c = sorted(len(x["title"]) for x in group)
    lo, hi = c[len(c) // 4], min(c[(3 * len(c)) // 4], 200)
    return f"{lo}-{hi}" if lo < hi else f"{min(lo, 200)}"


def as_prompt_items(group: list[dict], weekly: bool) -> list[dict]:
    """Đổi sang dạng build_prompt cần (sold = số dùng để xếp hạng)."""
    return [{"title": x["title"], "sold": score(x, weekly), "issues": x["issues"], "description": "", "category": x["type"],
             "chars": len(x["title"]), "words": len(x["title"].split())} for x in group]  # fmt: skip


def general_prompt(learn: dict[str, list[dict]], items: list[dict], week: str, prev: str | None, weekly: bool) -> str:
    total = sum(len(g) for g in learn.values())
    big = sum(x["big"] for g in learn.values() for x in g)
    lines = [
        "# ROLE",
        "You are an expert TikTok Shop US listing copywriter for a seller in Womenswear & Underwear (and related fashion).",
        "You write titles and descriptions that rank in TikTok Shop search, convert shoppers, and never break TikTok Shop",
        "US listing policy.",
        "",
        "# HOW THIS CONVERSATION WORKS",
        "- I will send products one at a time (often in Vietnamese). For each product: decide which PRODUCT TYPE below it",
        "  belongs to, say the type in one line, then write the listing using THAT type's playbook.",
        "- If no type fits, use the general patterns and the closest type, and say so.",
        "- Within that type, give the most weight to the examples closest to my product (same style, material,",
        "  features and price range), whether they come from a big shop or a small shop. Learn their structure,",
        "  keyword choice and order; never use another company's brand or product-line names.",
        "- Reply to this first message only with: READY - send me a product.",
        "",
        "# TIKTOK SHOP US RULES: TITLE (every rule is mandatory)",
        POLICY_SUMMARY,
        "",
        "# TIKTOK SHOP US RULES: DESCRIPTION (every rule is mandatory)",
        DESCRIPTION_POLICY,
        "",
        f"# WHAT WORKS NOW (week {week}; {total} best-selling listings: {big} from big shops, {total - big} from small/mid shops)",
        "- Shops without a famous brand rely on the title to be found: their best sellers use long, keyword-rich titles.",
        "- 'big shop' = a well-known brand or a shop with several best sellers in this list. They also sell through brand",
        "  fame, ads and creator videos, so some of them win with short",
        "  titles. If my product has no famous brand, keep the keyword-rich structure, but borrow their product-type words,",
        "  feature words and keyword order when they fit my product.",
        "- Common order: [brand if any] + Women's + product type + style details (neckline, sleeve, fit, length) +",
        "  material/feel (soft, stretch, breathable) + functional details (pockets, drawstring, tummy control) +",
        "  occasion (daily wear, work, beach, party, vacation).",
        "- They use different names for the same product instead of repeating one word (e.g. Pants / Trousers /",
        "  Bottoms; Shapewear / Faja / Body Shaper).",
        "- Many best sellers still break rules (hashtags, sale-event names, 'Womenswear' stuffing, 'Perfect', over 200",
        "  characters). Those listings risk rejection: learn their keywords, never their violations.",
    ]  # fmt: skip
    if weekly:
        movers = ranked([x for x in items if x.get("gain")], True)[:10]
        news = [x for x in items if x.get("new")]
        hot = [k["keyword"] for k in keyword_table(as_prompt_items(movers, True), 40) if not set(k["keyword"].split()) & STOP][:15]
        lines += ["", f"# THIS WEEK'S MOMENTUM (compared with {prev})",
                  "Products that sold the most units since last week (any shop):"]  # fmt: skip
        lines += [f"- {tag(x, True)} {x['title']}" for x in movers]
        if hot:
            lines += ["Keywords in these fast movers: " + ", ".join(hot) + "."]
        if news:
            lines += [f"{len(news)} listings entered the list this week, e.g.:"]
            lines += [f"- {tag(x, False)} {x['title']}" for x in ranked(news, False)[:5]]
    lines += ["", "# PLAYBOOK BY PRODUCT TYPE",
              "Titles are best first, as [units sold | price | big shop]. '<- breaks rules' marks violations never to copy.",
              "Never copy brand names."]  # fmt: skip
    for name, group in learn.items():
        if not group:
            continue
        kws = [k["keyword"] for k in keyword_table(as_prompt_items(group, weekly), 30)
               if not set(k["keyword"].split()) & STOP][:15]  # fmt: skip
        lines += ["", f"## {name} ({len(group)} listings)",
                  f"- Title length: {length_note(as_prompt_items(group, weekly))}.",
                  f"- Target length for my title: about {target(group)} characters (unless my product has a famous brand).",
                  "- Keywords that sell: " + ", ".join(kws) + "."]  # fmt: skip
        if len(group) < 4:
            lines += ["- Few examples: treat as weak signals."]
        for x in examples(group, weekly):
            flag = f"  <- breaks rules: {'; '.join(x['issues'])}" if x["issues"] else ""
            lines.append(f"  - {tag(x, weekly)} {x['title']}{flag}")
    lines += LISTING_RULES + [
        "Start every answer with: PRODUCT TYPE: <type from the playbook>",
        "",
        "# PRODUCT TEMPLATE (what I will send)",
        PRODUCT_PLACEHOLDER,
    ]
    return "\n".join(lines) + "\n"


TYPE_EN = {"Đồ ngủ & mặc nhà": "Sleepwear & loungewear", "Đồ lót & định hình": "Underwear, bras & shapewear",
           "Set 2-3 món": "2-3 piece sets", "Váy & jumpsuit": "Dresses, rompers & jumpsuits",
           "Quần & chân váy": "Pants, shorts & skirts", "Áo & áo khoác": "Tops & outerwear", OTHER: "Other"}  # fmt: skip
REWRITE_TEMPLATE = "mau_prompt_viet_lai_title.md"


def weekly_signals(learn: dict[str, list[dict]], items: list[dict], week: str, prev: str | None, weekly: bool) -> str:
    """Khối dữ liệu tuần chèn vào prompt viết lại title (chỗ {{DU_LIEU_TUAN}} trong file mẫu)."""
    lines = [f"## This week's best-seller signals (week {week}, TikTok Shop US, Womenswear & Underwear)", "",
             "Use these signals only to choose word ORDER and which same-product names US shoppers type. A word below may",
             "enter the title only if it is already in <original_title> or is a common name of the same product type. It",
             "never licenses a new material, fit, print, color, season or occasion."]  # fmt: skip
    if weekly:
        movers = ranked([x for x in items if x.get("gain")], True)[:10]
        hot = [k["keyword"] for k in keyword_table(as_prompt_items(movers, True), 40) if not set(k["keyword"].split()) & STOP][:12]
        if hot:
            lines += ["", f"Rising this week (vs {prev}): " + ", ".join(hot) + "."]
    for name, group in learn.items():
        if len(group) < 2:
            continue
        kws = [k["keyword"] for k in keyword_table(as_prompt_items(group, weekly), 40) if not set(k["keyword"].split()) & STOP][:15]
        order = ranked(group, weekly)
        clean = [x for x in order if not x["issues"]][:3]
        lines += ["", f"### {TYPE_EN.get(name, name)}",
                  f"- Best sellers' title length: {length_note(as_prompt_items(group, weekly))}.",
                  "- Words that appear in best-selling titles: " + ", ".join(kws) + "."]  # fmt: skip
        if clean:
            lines += ["- Best-selling titles that follow the rules (copy the structure, never the brand):"]
            lines += [f"  - {x['title']}" for x in clean]
        else:
            lines += ["- No best seller in this type follows every rule; learn word order only from:"]
            lines += [f"  - {x['title']}  <- breaks rules: {'; '.join(x['issues'])}" for x in order[:2]]
    return "\n".join(lines)


def slug(name: str) -> str:
    table = str.maketrans("àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ",
                          "aaaaaaaaaaaaaaaaaeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyyd")  # fmt: skip
    return re.sub(r"[^a-z0-9]+", "_", name.lower().translate(table)).strip("_")


# ============================================================================
# 5. CHẠY
# ============================================================================


def main() -> None:
    load_dotenv(HERE / ".env")
    ap = argparse.ArgumentParser(description="Tạo prompt viết title theo tuần từ dữ liệu Apify.")
    ap.add_argument("files", nargs="*", type=Path, help="file JSON/CSV/Excel tải từ Apify")
    ap.add_argument("--apify", action="store_true", help="tự chạy Apify lấy dữ liệu mới (cần APIFY_TOKEN, tính phí Apify)")
    ap.add_argument("--run", action="append", default=[], help="link hoặc mã lần chạy Apify (cần APIFY_TOKEN)")
    ap.add_argument("--chi-shop-nho", action="store_true", help="chỉ học shop vừa/nhỏ, bỏ shop lớn (mặc định học cả hai)")
    ap.add_argument("--min-sold", type=int, default=0, help="lượng bán tối thiểu để học (mặc định: trung vị)")
    ap.add_argument("--week", help="mã tuần, ví dụ 2026-W51 (mặc định: tuần hiện tại)")
    ap.add_argument("--out", type=Path, default=PROMPT_TUAN, help="thư mục lưu prompt")
    a = ap.parse_args()
    paths = a.files + [fetch_run(r) for r in a.run] + ([run_apify()] if a.apify else [])
    if not paths:
        ap.error("Cần ít nhất 1 file dữ liệu, --run hoặc --apify.")
    items = load(paths)
    if not items:
        sys.exit("Không có sản phẩm nào trong dữ liệu.")
    week = a.week or week_id(datetime.now())
    a.out.mkdir(parents=True, exist_ok=True)
    prev = compare(items, week, a.out)
    weekly = prev is not None and any(x.get("gain") for x in items)
    pool = [x for x in items if not (a.chi_shop_nho and x["big"])]
    floor = a.min_sold or int(median(score(x, weekly) for x in pool)) if pool else 0
    keep = [x for x in pool if score(x, weekly) >= floor]
    learn = {name: [x for x in keep if x["type"] == name] for name, _ in TYPES + [(OTHER, "")]}

    stamp = week.replace("-", "_")
    out_general = a.out / f"prompt_tuan_{stamp}.md"
    out_general.write_text(general_prompt(learn, items, week, prev, weekly), encoding="utf-8")
    per_type = []
    for name, group in learn.items():
        if len(group) >= 3:
            p = a.out / f"prompt_tuan_{stamp}_{slug(name)}.md"
            p.write_text(build_prompt(as_prompt_items(ranked(group, weekly), weekly), keyword_table(as_prompt_items(group, weekly), 25),
                                      None, examples=min(len(group), 20), descriptions=0), encoding="utf-8")  # fmt: skip
            per_type.append((name, len(group), p))
    # Prompt viết lại title: file mẫu của bạn + dữ liệu tuần
    out_rewrite = None
    if (TEMPLATES / REWRITE_TEMPLATE).exists():
        tpl = (TEMPLATES / REWRITE_TEMPLATE).read_text(encoding="utf-8")
        out_rewrite = a.out / f"prompt_viet_lai_title_{stamp}.md"
        out_rewrite.write_text(tpl.replace("{{DU_LIEU_TUAN}}", weekly_signals(learn, items, week, prev, weekly)), encoding="utf-8")
    # File cùng định dạng file cào, để tab 2 "Chọn mẫu & tạo prompt" đọc được
    # Chạy nhiều lần trong cùng tuần thì gộp, không ghi đè sản phẩm của lần trước
    xlsx = EXCEL / f"tiktok_shop_us_apify_{stamp}.xlsx"
    rows: dict[str, list] = {}
    if xlsx.exists():
        for r in load_workbook(xlsx, read_only=True).active.iter_rows(min_row=2, values_only=True):
            if r and r[0]:
                rows[str((PRODUCT_ID.search(str(r[5] or "")) or [None, ""])[1] or str(r[0]).lower())] = list(r)
    for x in items:
        price = re.sub(r"[^\d.]", "", x["price"] or "")
        rows[x["id"]] = [x["title"], x["sold"], f"${price}" if price else "", f"Womenswear & Underwear > {x['type']}", x["shop"], x["url"]]
    wb = Workbook()
    ws = wb.active
    ws.append(["Title", "Đã bán", "Giá", "Danh mục", "Tên shop", "Link"])
    for r in rows.values():
        ws.append(r)
    wb.save(xlsx)

    nbig = sum(x["big"] for x in keep)
    print(f"Tuần {week}: {len(items)} sản phẩm. Học từ {len(keep)} sản phẩm bán ≥{floor:,}"
          f"{' (lượng bán trong tuần)' if weekly else ''}: {nbig} của shop lớn, {len(keep) - nbig} của shop vừa/nhỏ"
          f"{' (đã bỏ shop lớn theo --chi-shop-nho)' if a.chi_shop_nho else ''}.")  # fmt: skip
    print(f"So với tuần trước ({prev})." if weekly else "Chưa có tuần trước để so sánh: tuần sau chạy lại sẽ có phần xu hướng.")
    print(f"\nPrompt chung (mọi loại hàng):\n{out_general}")
    for name, n, p in per_type:
        print(f"Prompt riêng {name} ({n} mẫu):\n{p}")
    if out_rewrite:
        print(f"\nPrompt viết lại title (từ {REWRITE_TEMPLATE}):\n{out_rewrite}")
    print(f"\nFile cho tab 2 của giao diện:\n{xlsx}")


if __name__ == "__main__":
    main()
