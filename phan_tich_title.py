"""Phân tích title từ các file Excel đã cào: kiểm tra chính sách TikTok Shop US, phân tích cách đối thủ đặt title,
lên plan test nhiều cách đặt title cho sản phẩm của bạn. Xuất ra một file Excel báo cáo.

Ví dụ:
    python phan_tich_title.py                                  # gộp mọi file tiktok_shop_us_*.xlsx trong thư mục
    python phan_tich_title.py tiktok_shop_us_20261219_111441.xlsx
    python phan_tich_title.py --product "Váy satin lệch vai, xẻ tà, dáng maxi, hiệu OYS, cho tiệc cưới"
    python phan_tich_title.py --no-ai                          # chỉ kiểm tra chính sách + thống kê, không tốn lượt AI

Bước kiểm tra chính sách chạy bằng code (miễn phí, lần nào cũng như nhau). Bước AI chỉ gọi model 1 lần.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field

from scrape_tiktok_shop import FIELDS, HERE, PRODUCT_ID, make_llm, sold_number

# ------------------------------------------------------------------ 1. CHÍNH SÁCH TITLE (TikTok Shop US)
# Nguồn: TikTok Shop Seller University US
#  - "Product Listing Policy" (cập nhật 13/12/2026)
#    https://seller-us.tiktok.com/university/essay?knowledge_id=3196690250417921&lang=en
#  - "Product Listing: What You Need to Know" (cập nhật 09/10/2026)
#    https://seller-us.tiktok.com/university/essay?knowledge_id=7073362639816491
# Chính sách có thể đổi: xem lại 2 trang trên định kỳ và sửa danh sách dưới đây nếu cần.
POLICY_SUMMARY = """TikTok Shop US product title rules (Seller University, updated Oct-Dec 2026):
- 25-200 characters, concise, accurately describes the product.
- Must include: brand (official spelling, matching packaging), product type,
  essential identification info / key features, size or quantity if applicable (e.g. "Pack of 6", "10 ct").
  Unbranded products pick "No brand" in the brand FIELD: never write "No Brand", "Generic" or "Unbranded" in the title.
- Capitalize the first letter of each word except prepositions (with, at, by, to, in, for, from, of),
  conjunctions (and, or) and articles (the, a, an). No ALL CAPS.
- Use numerals ("2" not "two"); abbreviate units (cm, oz, in, kg).
- Size and color go in variation names, not the title. Do not list all variations ("XXS-6XL all sizes").
- Do not repeat words or phrases ("Cotton Shirt, Soft Cotton Shirt, 100% Cotton Shirt").
- No symbols/special characters (~ ! * $ ? _ { } # < > | ; ^), no letter substitution (N!KE, T1KT@k).
- No marketing, promotions or subjective comments: "Best Seller", "Trending", "TikTok Exclusive", "20% off",
  "free shipping", "NEW RELEASE", "low stock", "100% satisfaction guaranteed".
- No seller name, URL, QR or anything that redirects off TikTok Shop. No "TikTok" or other e-commerce platforms.
- No misleading claims about functions, effects, materials, ingredients; no disease cure/treatment claims.
- No "dupe", "fake", "knock-off", "inspired by <brand>"; no disparaging comparisons to other brands.
- No irrelevant or deceptive keywords, brands or attributes to inflate traffic (keyword stuffing)."""

DESCRIPTION_POLICY = """TikTok Shop US product description rules (Seller University, updated Oct-Dec 2026):
- At least 500 characters (and no less than 30 words), in US English, correct grammar and complete sentences.
- Clearly describe main features, characteristics, materials and what the product is used for. No vague statements.
- Include precise measurements (local US units, e.g. inches), care instructions and warranty details when they exist.
- Recommended: 3-5 bullet points, each starting with a capital letter (e.g. Material, Size/Fit, Features, Use/Occasion,
  Care, Target Age/Audience). Break text up for easy reading. Ages as numerals. Ingredients from highest to lowest by weight.
- Include every legally required disclosure (e.g. Prop 65, choking hazard) and state the country of origin truthfully
  (never "Made in the USA" unless true). Colors must be accurate.
- Product features only: no seller/company name, email, website, QR code, links, other listings, or anything that
  redirects off TikTok Shop. No "TikTok" or other e-commerce platforms.
- No ALL CAPS, no special characters or alternate typefaces, no marketing/promotions/subjective claims
  ("Best Seller", "Trending", "x% off", "free shipping", "100% satisfaction guaranteed", "largest sale ever").
- No false, exaggerated, unproven or misleading claims about functions, effects, materials or ingredients; no disease
  cure/treatment claims; no unverified before-and-after comparisons; no sympathy marketing.
- No "dupe", "fake", "knock-off"; comparisons to other products only if objective and factual; never disparaging."""

SMALL_WORDS = {"with", "at", "by", "to", "in", "for", "from", "of", "and", "or", "the", "a", "an", "on", "nor", "as"}
ACRONYMS = {"HDMI", "USB", "LED", "LCD", "OLED", "WIFI", "NFC", "GPS", "BPA", "SPF", "RGB", "AAAA", "XXXL", "XXL"}
UNITS = {"cm", "mm", "m", "oz", "in", "kg", "g", "lb", "lbs", "ml", "l", "ct", "pcs", "ft", "x"}
PROMO = [
    "best seller", "bestseller", "best selling", "trending", "hot sale", "hot item", "tiktok exclusive", "exclusive",
    "% off", "off sale", "discount", "free shipping", "free gift", "new release", "new arrival", "brand new",
    "low stock", "limited stock", "limited time", "last chance", "sale", "clearance", "deal", "cheap", "cheapest",
    "satisfaction guaranteed", "guaranteed", "must have", "must-have", "viral", "#1", "no.1", "top rated", "best",
    "perfect", "amazing", "premium quality",
]  # fmt: skip
PLATFORMS = ["tiktok", "tik tok", "amazon", "shein", "temu", "walmart", "ebay", "etsy", "aliexpress", "shopee"]
FAKE = ["dupe", "replica", "fake", "knock off", "knockoff", "knock-off", "inspired by", "1:1", "copy of"]
HEALTH = ["cure", "cures", "heal", "heals", "treat", "treats", "treatment", "prevent disease", "anti-cancer",
          "fda approved", "covid", "diabetes", "weight loss guaranteed"]  # fmt: skip
SYMBOLS = set("~!*$?_{}#<>|;^¬¦@=+[]\\")
VARIANT = re.compile(
    r"\b(?:x{0,3}s\s*-\s*\d?x{1,3}l|s\s*-\s*\d?xl|all sizes|multiple colou?rs|many colou?rs|\d+\s*colou?rs)\b", re.I
)
EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\ufe0f]")
URL = re.compile(r"https?://|www\.|\.com\b|\.net\b|\.shop\b", re.I)
STYLE_TERMS = {"Y2K", "B2B", "P2P"}  # từ thật có số ở giữa, không phải chữ bị thay
SUBST = re.compile(r"\b(?=\w*[A-Za-z])(?=\w*[0-9@$!])[A-Za-z]+[0-9@$!]+[A-Za-z]+\b")  # N1KE, T1KT@k
WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")


def words(title: str) -> list[str]:
    return WORD.findall(title.replace("’", "'"))  # Women’s và Women's là cùng một từ


def has(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


def check_title(title: str) -> list[str]:
    """Các lỗi chính sách phát hiện được bằng code. Rỗng = không thấy lỗi (AI xem thêm các lỗi về nghĩa)."""
    issues, low, n = [], title.lower(), len(title)
    if n < 25:
        issues.append(f"Quá ngắn: {n} ký tự (tối thiểu 25)")
    if n > 200:
        issues.append(f"Quá dài: {n} ký tự (tối đa 200)")
    ws = words(title)
    # từ đầu tiên viết HOA thường là tên thương hiệu viết hoa chính thức (ZESICA): chính sách bắt giữ đúng cách viết đó
    caps = [w for w in ws[1:] if len(w) >= 4 and w.isupper() and "-" not in w and w not in ACRONYMS]
    if caps:
        issues.append("Viết HOA toàn bộ: " + ", ".join(dict.fromkeys(caps)))
    lower = [w for i, w in enumerate(words(title)) if w[0].islower() and (i == 0 or w.lower() not in SMALL_WORDS)
             and w.lower() not in UNITS]  # fmt: skip
    if lower:
        issues.append("Chưa viết hoa chữ đầu: " + ", ".join(dict.fromkeys(lower[:6])))
    # Giới từ/liên từ/mạo từ giữa title viết thường ("Dress for Party"). Bỏ qua "A" (A-Line, A Line).
    if small := [w for w in words(title)[1:] if w.lower() in SMALL_WORDS and w[0].isupper() and w != "A"]:
        issues.append("Giới từ/liên từ nên viết thường: " + ", ".join(dict.fromkeys(small)))
    if sym := sorted({c for c in title if c in SYMBOLS}):
        issues.append("Ký tự đặc biệt: " + " ".join(sym))
    if EMOJI.search(title):
        issues.append("Có emoji")
    if promo := [p for p in PROMO if has(low, p)]:
        issues.append("Từ quảng cáo/chủ quan: " + ", ".join(promo))
    if plat := [p for p in PLATFORMS if has(low, p)]:
        issues.append("Nhắc tên sàn/nền tảng: " + ", ".join(plat))
    if URL.search(title):
        issues.append("Có link/website")
    if nob := [p for p in ("no brand", "unbranded", "generic") if has(low, p)]:
        issues.append(f'Ghi "{nob[0]}" trong title (chọn "No brand" ở ô Thương hiệu, đừng viết vào title)')
    if fake := [p for p in FAKE if has(low, p)]:
        issues.append("Từ hàng nhái/so sánh: " + ", ".join(fake))
    if health := [p for p in HEALTH if has(low, p)]:
        issues.append("Công dụng y tế/chữa bệnh: " + ", ".join(health))
    if VARIANT.search(title):
        issues.append("Liệt kê size/màu (nên để ở phân loại)")
    if subst := [w for w in SUBST.findall(title) if w.upper() not in STYLE_TERMS]:
        issues.append("Chữ bị thay bằng số/ký hiệu: " + ", ".join(subst))
    if years := YEAR.findall(title):
        issues.append("Có năm trong title: " + ", ".join(dict.fromkeys(years)))
    counts = Counter(w.lower() for w in words(title) if w.lower() not in SMALL_WORDS and len(w) > 2)
    if rep := [w for w, c in counts.items() if c >= 3]:
        issues.append("Lặp từ ≥3 lần: " + ", ".join(rep))
    elif rep := [w for w, c in counts.items() if c == 2]:
        issues.append("Lặp từ 2 lần: " + ", ".join(rep))
    return issues


YEAR = re.compile(r"\b20[1-3]\d\b")  # 2025, 2026: title nhanh cũ, dễ thành thông tin sai
GENERIC = {"women's", "womens", "women", "woman", "ladies", "lady", "wear", "high", "new", "style", "fashion",
           "fashionable", "trendy", "girls", "clothes", "clothing", "outfit", "outfits", "womenswear", "menswear", "all"}  # quá chung, không giúp tìm kiếm
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def check_description(text: str) -> list[str]:
    """Lỗi chính sách của mô tả phát hiện được bằng code."""
    issues, low = [], text.lower()
    if len(text) < 500:
        issues.append(f"Mô tả ngắn: {len(text)} ký tự (tối thiểu 500)")
    if len(words(text)) < 30:
        issues.append(f"Mô tả ít hơn 30 từ ({len(words(text))})")
    if caps := [w for w in words(text) if len(w) >= 4 and w.isupper() and w not in ACRONYMS]:
        issues.append("Viết HOA toàn bộ: " + ", ".join(list(dict.fromkeys(caps))[:6]))
    if URL.search(text) or EMAIL.search(text):
        issues.append("Có link, website hoặc email")
    if EMOJI.search(text):
        issues.append("Có emoji")
    checks = [("Từ quảng cáo/chủ quan", PROMO), ("Nhắc tên sàn/nền tảng", PLATFORMS), ("Từ hàng nhái", FAKE),
              ("Công dụng y tế/chữa bệnh", HEALTH)]  # fmt: skip
    for label, phrases in checks:
        if found := [p for p in phrases if has(low, p)]:
            issues.append(f"{label}: " + ", ".join(found))
    if has(low, "made in usa") or has(low, "made in the usa"):
        issues.append('Ghi "Made in USA": chỉ được ghi nếu đúng sự thật')
    return issues


# ------------------------------------------------------------------ 2. ĐỌC EXCEL + THỐNG KÊ
def load_titles(files: list[Path]) -> list[dict]:
    """Gộp các file Excel của script cào, bỏ trùng theo mã sản phẩm, giữ bản có lượng bán cao nhất."""
    label = {v[0]: k for k, v in FIELDS.items()}
    best: dict[str, dict] = {}
    for f in files:
        ws = load_workbook(f, read_only=True).active
        rows = ws.iter_rows(values_only=True)
        head = [label.get(str(h or "").strip(), str(h or "")) for h in next(rows, [])]
        if "title" not in head:
            print(f"Bỏ qua {f.name}: không có cột Title")
            continue
        for values in rows:
            r = dict(zip(head, values))
            title = str(r.get("title") or "").strip()
            if not title:
                continue
            found = PRODUCT_ID.search(str(r.get("url") or ""))
            key = found[1] if found else title.lower()
            price = re.sub(r"\s+", "", str(r.get("price") or ""))  # trang đôi khi tách "$", "30", ".11" ra nhiều dòng
            desc = re.sub(r"[ \t]+", " ", str(r.get("description") or ""))
            desc = re.sub(r"\n\s*[·•]\s*\n", "\n- ", "\n" + desc)  # dòng chỉ có dấu "·" -> gạch đầu dòng
            desc = re.sub(r"\n{3,}", "\n\n", desc).strip()
            item = {"key": key, "title": title, "sold": sold_number(r.get("sold")), "price": price, "description": desc,
                    "category": r.get("category") or "", "url": r.get("url") or "", "file": f.name,
                    "shop": str(r.get("shop") or r.get("Tên shop") or "").strip()}  # fmt: skip
            if key not in best or (item["sold"] or 0) > (best[key]["sold"] or 0):
                best[key] = item
    items = sorted(best.values(), key=lambda x: x["sold"] or 0, reverse=True)
    for x in items:
        x["chars"], x["words"], x["issues"] = len(x["title"]), len(words(x["title"])), check_title(x["title"])
    return items


def ngrams(title: str, n: int) -> list[str]:
    ws = [w.lower() for w in words(title)]
    return [" ".join(ws[i : i + n]) for i in range(len(ws) - n + 1) if not set(ws[i : i + n]) <= SMALL_WORDS]


def keyword_table(items: list[dict], top: int = 40) -> list[dict]:
    """Từ khóa và cụm 2-3 từ: số title có chứa, và tổng lượng bán của các title đó (đo sức kéo đơn)."""
    rows = []
    for n in (1, 2, 3):
        seen, sold = Counter(), Counter()
        for x in items:
            for g in set(ngrams(x["title"], n)):
                if n == 1 and (g in SMALL_WORDS or g in GENERIC or len(g) < 3):
                    continue
                if n > 1 and set(g.split()) <= SMALL_WORDS | GENERIC:
                    continue
                seen[g] += 1
                sold[g] += x["sold"] or 0
        rows += [{"keyword": g, "n": n, "titles": c, "sold": sold[g]} for g, c in seen.items() if c >= 2 or len(items) < 5]
    rows.sort(key=lambda r: (r["sold"], r["titles"]), reverse=True)
    return rows[:top]


def overview(items: list[dict]) -> dict:
    def stat(group: list[dict]) -> str:
        if not group:
            return "-"
        c = [x["chars"] for x in group]
        return f"{len(group)} title · {min(c)}-{max(c)} ký tự · trung vị {median(c):.0f} ký tự · {median(x['words'] for x in group):.0f} từ"

    top = items[: max(1, len(items) // 4)]
    return {
        "Số title phân tích": len(items),
        "Tất cả": stat(items),
        "Nhóm bán chạy nhất (25% đầu)": stat(top),
        "Phần còn lại": stat(items[len(top) :]),
        "Title không thấy lỗi chính sách": f"{sum(not x['issues'] for x in items)}/{len(items)}",
        "Lỗi hay gặp nhất": "; ".join(f"{k} ({v})" for k, v in
                                       Counter(i.split(":")[0] for x in items for i in x["issues"]).most_common(5)) or "-",
    }  # fmt: skip


# ------------------------------------------------------------------ 3. AI: ĐỐI THỦ + PLAN TEST
class Pattern(BaseModel):
    formula: str
    titles_using: int
    why_it_works: str = Field(description="Tiếng Việt")
    example: str


class TestVariant(BaseModel):
    name: str = Field(description="Tên biến thể, tiếng Việt")
    formula: str
    title: str = Field(description="Title tiếng Anh hoàn chỉnh, tuân thủ chính sách, 25-200 ký tự")


class TestIdea(BaseModel):
    hypothesis: str = Field(description="Giả thuyết cần kiểm chứng, tiếng Việt")
    variable: str = Field(description="Chỉ thay đổi MỘT yếu tố: thứ tự, độ dài, từ khóa dịp dùng, thương hiệu đầu...")
    variants: list[TestVariant] = Field(description="2-3 biến thể, biến thể đầu là đối chứng")
    metric: str = Field(description="Chỉ số chính: CTR tìm kiếm, tỉ lệ chuyển đổi, GMV...")
    duration_days: int
    priority: int = Field(description="1 = làm trước")


class Report(BaseModel):
    patterns: list[Pattern] = Field(description="Các công thức đối thủ dùng, xếp theo mức hiệu quả (lượng bán)")
    insights: list[str] = Field(description="5-10 nhận định rút ra từ đối thủ, tiếng Việt, có số liệu khi được")
    keywords_to_use: list[str] = Field(description="Từ khóa nên dùng cho sản phẩm của người dùng")
    tests: list[TestIdea] = Field(description="4-6 thử nghiệm, mỗi cái đổi một yếu tố")
    test_process: list[str] = Field(description="Các bước chạy test trên TikTok Shop US, tiếng Việt")


INSTRUCTIONS = f"""You are a TikTok Shop US listing strategist. Analyse competitor product titles and plan title tests.
Write every explanation in Vietnamese. Write every title in natural US English.

{POLICY_SUMMARY}

Rules for your output:
- Base insights on the given data (titles, sold counts, code statistics). Say when the sample is too small.
- You only have titles, prices and cumulative units sold: never claim conversion rates, CTR or other numbers you
  were not given.
- Every title you write must follow the policy above, 25-200 characters, title case, no promo words, no symbols.
- Never put a brand, shop or product-line name from the competitor data into a title you write (they belong to other
  sellers). Never add a year (2025, 2026), a holiday or a season unless the user's product says so.
- Do not recommend adding years, holidays or competitor brands in patterns or insights; say instead when a pattern
  breaks the policy. Use plain, short Vietnamese that a seller without marketing training understands.
- Test plan: change ONE variable per test, first variant is the control. TikTok Shop has no built-in title A/B test and
  duplicate listings of the same product are prohibited, so plan sequential tests on the same listing (e.g. 7-14 days
  per variant, compare against the previous period, same price/ads/content) or split across comparable SKUs. Remind
  that each title change may go through listing review and must stay accurate to the product (no misleading edits)."""


def ask_ai(items: list[dict], stats: dict, keywords: list[dict], product: str, model_name: str) -> Report:
    from browser_use.llm import resolve_model
    from pydantic_ai import Agent

    model, settings = resolve_model(make_llm(model_name))
    lines = [f"{i}. [{x['sold'] if x['sold'] is not None else '?'} sold | {x['price']} | {x['category']}] {x['title']}"
             for i, x in enumerate(items, 1)]  # fmt: skip
    kw = ", ".join(f"{k['keyword']} ({k['titles']} titles, {k['sold']} sold)" for k in keywords[:25])
    prompt = (
        "Competitor titles, best-selling first:\n" + "\n".join(lines)
        + "\n\nCode statistics:\n" + "\n".join(f"- {k}: {v}" for k, v in stats.items())
        + f"\n\nTop keywords weighted by sales: {kw}\n\n"
        + (f"User's own product to write test titles for: {product}" if product
           else "The user gave no product: write the test titles for a generic UNBRANDED product of the best-selling "
                "product type in the data, using only attributes that several competitor titles share.")
    )  # fmt: skip
    agent = Agent(model, output_type=Report, instructions=INSTRUCTIONS, model_settings=settings or None, retries=2)
    return agent.run_sync(prompt).output


# ------------------------------------------------------------------ 4. PROMPT CHO AI KHÁC
PRODUCT_PLACEHOLDER = """<<< Paste your product information here (Vietnamese or English is fine):
- Brand (or "no brand"):
- Product type:
- Material / ingredients:
- Key features, style, details:
- Sizes and colors offered (they go in variations, not the title):
- Measurements:
- Use cases / occasions / target customer:
- Care instructions:
- Warranty (if any):
- Country of origin:
- Required warnings (Prop 65, choking hazard...), if any:
>>>"""


LISTING_RULES = [  # luật cứng + định dạng trả lời, dùng chung cho mọi prompt
    "",
    "# HARD CONSTRAINTS",
    "- Use only facts the seller gives. Never invent materials, measurements, certifications, warranty, origin or",
    "  results. If a needed fact is missing, write [MISSING: what is needed] instead of guessing.",
    "- Do not add details I did not give: no extra care steps (e.g. 'do not bleach', 'tumble dry'), no quality words",
    "  (e.g. 'premium', 'high quality'), no fit or fabric claims beyond what I wrote, and no origin ('Imported',",
    "  a country) unless I gave it.",
    "- In each title, every word appears only once (small words like with, for, and, of, the are fine). Use a",
    "  different word instead of repeating one (e.g. 'Maxi Dress ... Long Sundress', not 'Maxi Dress ... Long Dress').",
    "- Never use another company's brand name unless it is the seller's own authorized brand.",
    "- Sizes and colors go in variations: do not list them in the title.",
    "",
    "# OUTPUT FORMAT (exactly these sections)",
    "TITLE:",
    "<one title, 25-200 characters, best guess for ranking and conversion>",
    "",
    "TEST TITLES:",
    "<3 alternative titles; each changes ONE element versus TITLE (keyword order, occasion keywords, or length);",
    " after each, say in Vietnamese which element changed and why>",
    "",
    "DESCRIPTION:",
    "<an opening paragraph of 2-3 sentences, then 3-5 bullet points each starting with a capital letter and a short",
    " label (e.g. Material:, Size & Fit:, Features:, Occasion:, Care:), then legally required warnings if any;",
    " at least 500 characters in total>",
    "",
    "KEYWORDS USED:",
    "<the search keywords you placed in the title and description>",
    "",
    "SELF-CHECK:",
    "<for TITLE and each TEST TITLE: list every word that appears more than once (ignore with/for/and/of/the/a);",
    " if the list is not empty, rewrite that title. Make sure with, at, by, to, in, for, from, of, and, or, the, a, an",
    " are lowercase unless they are the first word. Then check TITLE, each TEST TITLE and DESCRIPTION against every",
    " rule above and give the character count of each",
    " (count carefully, letter by letter: estimates are often wrong); if anything fails, fix it before answering,",
    " then report the final result as PASS>",
    "",
]


def length_note(group: list[dict]) -> str:
    c = [x["chars"] for x in group]
    span = f"{c[0]}" if min(c) == max(c) else f"{min(c)}-{max(c)}"
    return (f"{len(group)} title{'s' if len(group) > 1 else ''}, {span} characters, median {median(c):.0f} characters "
            f"/ {median(x['words'] for x in group):.0f} words")  # fmt: skip


def build_prompt(items: list[dict], keywords: list[dict], report: Report | None = None,
                 examples: int = 15, descriptions: int = 5) -> str:  # fmt: skip
    """Prompt dùng chung: dán vào ChatGPT, Gemini, Claude... rồi điền sản phẩm ở cuối để viết title + mô tả
    đúng luật, học từ hàng bán chạy. Phần sản phẩm luôn để khung trống để dùng lại cho nhiều sản phẩm."""
    date = datetime.now().strftime("%Y-%m-%d")
    cats = ", ".join(sorted({x["category"] for x in items if x["category"]})) or "the scraped category"
    top = items[: max(1, len(items) // 4)]
    lines = [
        "# ROLE",
        "You are an expert TikTok Shop US listing copywriter. You write product titles and descriptions that rank in "
        "TikTok Shop search, convert shoppers, and never break TikTok Shop US listing policy.",
        "",
        "# TASK",
        "Write a listing for the SELLER'S PRODUCT at the end of this prompt. The seller may write in Vietnamese; your "
        "output must be natural US English. Learn from the best-selling competitor listings below, but write original text.",
        "",
        "# TIKTOK SHOP US RULES: TITLE (every rule is mandatory)",
        POLICY_SUMMARY,
        "",
        "# TIKTOK SHOP US RULES: DESCRIPTION (every rule is mandatory)",
        DESCRIPTION_POLICY,
        "",
        f"# WHAT WORKS IN THIS CATEGORY ({len(items)} competitor listings in {cats}, scraped from TikTok Shop US on {date})",
        f"- Title length of the best sellers (top 25%): {length_note(top)}.",
        f"- Title length of all listings: {length_note(items)}.",
        "- Keywords and phrases in competitor titles, ranked by total units sold of the titles that use them: "
        + "; ".join(f"\"{k['keyword']}\" ({k['titles']} titles, {k['sold']:,} sold)" for k in keywords[:25]) + ".",
    ]  # fmt: skip
    if report:
        lines += ["- Title formulas used by competitors, most effective first:"]
        lines += [f"  - {p.formula}  (e.g. \"{p.example}\")" for p in report.patterns]
        lines += [f"- Note: {i}" for i in report.insights]
        if report.keywords_to_use:
            lines += ["- Suggested keywords: " + ", ".join(report.keywords_to_use)]
    if len(items) < 15:
        lines += [f"- Caution: only {len(items)} competitor listings were available, so treat these patterns as weak signals."]
    lines += [
        "",
        "# BEST-SELLING COMPETITOR TITLES (best first)",
        "Learn their structure, keyword choice and order. Never copy their brand names or exact wording, and never repeat",
        "the rule violations flagged after a title.",
    ]
    for i, x in enumerate(items[:examples], 1):
        units = f"{x['sold']:,} sold" if x["sold"] is not None else "sold count unknown"
        flag = f"  <- breaks rules: {'; '.join(x['issues'])}" if x["issues"] else ""
        lines.append(f"{i}. [{units}] {x['title']}{flag}")
    with_desc = [x for x in items if len(x["description"]) >= 80][:descriptions]
    if with_desc:
        lines += ["", "# BEST-SELLING COMPETITOR DESCRIPTIONS (excerpts, best first)",
                  "Learn what information they give and how they organise it. Do not copy sentences or claims."]  # fmt: skip
        for x in with_desc:
            text = x["description"] if len(x["description"]) <= 900 else x["description"][:900].rsplit(" ", 1)[0] + " ..."
            units = f"{x['sold']:,} sold" if x["sold"] is not None else "sold count unknown"
            issues = check_description(x["description"])
            flag = f"\n(breaks rules: {'; '.join(issues)})" if issues else ""
            lines += ["", f"[{units}] {x['title']}", '"""', text, '"""' + flag]
    lines += LISTING_RULES + [
        "# SELLER'S PRODUCT",
        PRODUCT_PLACEHOLDER,
    ]
    return "\n".join(lines) + "\n"


def prompt_from(items: list[dict]) -> str:
    """Prompt từ các sản phẩm mẫu người dùng chọn trong giao diện (không gọi AI)."""
    return build_prompt(items, keyword_table(items, 25), None, examples=min(len(items), 30), descriptions=8)


# ------------------------------------------------------------------ 5. XUẤT EXCEL
HEAD = (Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F2937"))
BAD, GOOD = PatternFill("solid", fgColor="FDE2E1"), PatternFill("solid", fgColor="DCFCE7")


def sheet(wb: Workbook, name: str, columns: list[tuple[str, int]], rows: list[list], first: bool = False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = name
    ws.append([c for c, _ in columns])
    for r in rows:
        ws.append([ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in r])
    for i, (_, width) in enumerate(columns, 1):
        cell = ws.cell(1, i)
        cell.font, cell.fill = HEAD
        ws.column_dimensions[cell.column_letter].width = width
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if isinstance(cell.value, int) and cell.value > 999:
                cell.number_format = "#,##0"
    ws.freeze_panes = "A2"
    return ws


FRIENDLY = {  # lỗi -> giải thích cho người bán
    "Lặp từ 2 lần": "Một từ bị lặp 2 lần (TikTok coi là nhồi từ khóa)",
    "Lặp từ ≥3 lần": "Một từ bị lặp từ 3 lần trở lên",
    "Quá dài": "Dài hơn 200 ký tự (TikTok có thể từ chối)",
    "Quá ngắn": "Ngắn hơn 25 ký tự",
    "Chưa viết hoa chữ đầu": "Có từ chưa viết hoa chữ cái đầu",
    "Giới từ/liên từ nên viết thường": "Viết hoa các từ nhỏ như With, And, For (phải viết thường)",
    "Viết HOA toàn bộ": "Có từ viết HOA toàn bộ",
    "Ký tự đặc biệt": "Có ký tự đặc biệt bị cấm",
    "Từ quảng cáo/chủ quan": "Dùng từ quảng cáo như perfect, best",
    "Có năm trong title": "Ghi năm (2025, 2026) vào title",
    "Liệt kê size/màu (nên để ở phân loại)": "Liệt kê size hoặc màu (phải để ở phần phân loại)",
    "Chữ bị thay bằng số/ký hiệu": "Thay chữ bằng số hoặc ký hiệu",
    "Tên dịp sale": "Ghi tên dịp sale",
}


def friendly(issue: str) -> str:
    head, _, detail = issue.partition(":")
    return FRIENDLY.get(head, head) + (f": {detail.strip()}" if detail else "")


SHOP_WORDS = {"shop", "store", "official", "boutique", "fashion", "clothing", "apparel", "studio", "outlet", "mall",
              "global", "direct", "trading", "girls", "girl", "lady", "women", "womens", "home", "life", "plus", "size",
              "dress", "dresses", "wear", "sleepwear", "pajamas", "lingerie", "intimates", "beauty", "wardrobe"}


NOT_BRAND = {"sleep", "garden", "grace", "homewear", "made", "unique", "eden", "home", "love", "lounge", "comfort",
             "basic", "basics", "beauty", "life", "daily", "sweet", "queen", "angel", "rose", "lily", "dream", "cozy",
             "soft", "chic", "club", "jeans", "underwear", "shapewear", "sexy", "cute", "pretty", "body", "luxury",
             "leisure", "summer", "nova", "fajas", "glam", "modern", "urban", "classic", "secret", "pure", "free", "bloom"}


def competitor_brands(items: list[dict]) -> set[str]:
    """Tên thương hiệu đối thủ đoán từ title: chữ đầu viết HOA toàn bộ (OYS, AUTOMET) và danh sách shop lớn."""
    from prompt_tuan import BIG_SHOPS

    found = {w for x in items if (ws := words(x["title"])) and len(ws[0]) >= 3 and ws[0].isupper() and ws[0].isalpha()
             for w in [ws[0].lower()]}  # fmt: skip
    shops = {w.lower() for x in items for w in words(x.get("shop") or "")
             if len(w) >= 4 and w.lower() not in SMALL_WORDS | GENERIC | SHOP_WORDS}  # fmt: skip
    in_titles = {w.lower() for x in items for w in words(x["title"])}
    camel = {w.lower() for x in items for w in words(x["title"])[:2] if re.fullmatch(r"[A-Z][a-z]+[A-Z][A-Za-z]+", w)}
    sellers: dict[str, set[str]] = {}  # từ -> các shop có title chứa từ đó
    for x in items:
        for w in {w.lower() for w in words(x["title"])}:
            sellers.setdefault(w, set()).add(x.get("shop") or x["key"])
    own = {w for w in found | camel | (shops & in_titles) if w not in NOT_BRAND and len(sellers.get(w, ())) <= 2}  # từ thường thì nhiều shop dùng
    return own | {b.lower() for b in BIG_SHOPS if " " not in b}


def check_written(title: str, brands: set[str]) -> list[str]:
    """Kiểm tra title AI viết: luật chính sách + không dùng thương hiệu đối thủ."""
    used = [w for w in words(title) if w.lower() in brands]
    return check_title(title) + (["Dùng thương hiệu của shop khác: " + ", ".join(dict.fromkeys(used))] if used else [])


def market_brief(items: list[dict], ptype: str = "") -> dict:
    """Tóm tắt 3 dòng cho một loại hàng: độ dài nên viết, từ khóa bán chạy, lỗi đối thủ hay mắc."""
    from prompt_tuan import product_type

    group = [x for x in items if product_type(x["title"]) == ptype] if ptype else list(items)
    note = ""
    if len(group) < 4:
        note = f"Loại này mới có {len(group)} sản phẩm trong dữ liệu, nên dùng số liệu của cả danh mục."
        group = list(items)
    if not group:
        return {"count": 0, "type": ptype, "lo": 100, "hi": 180, "keywords": [], "issues": [], "note": "Chưa có dữ liệu."}
    group.sort(key=lambda x: x["sold"] or 0, reverse=True)
    top = group[: max(1, len(group) // 4)] if len(group) >= 8 else group
    chars = sorted(x["chars"] for x in top)
    lo, hi = chars[len(chars) // 4], min(200, chars[(len(chars) * 3) // 4])
    brands = competitor_brands(items)

    def useful(k: dict) -> bool:
        ws = k["keyword"].split()
        return k["n"] <= 2 and not set(ws) & brands and ws[0] not in SMALL_WORDS and ws[-1] not in SMALL_WORDS

    kws = [k["keyword"] for k in keyword_table(group, 40) if useful(k)][:10]
    common = Counter(i.split(":")[0] for x in group for i in x["issues"]).most_common(2)
    return {"count": len(group), "type": ptype, "lo": lo, "hi": max(hi, lo), "keywords": kws, "note": note,
            "issues": [f"{FRIENDLY.get(k, k)} ({v}/{len(group)} title)" for k, v in common]}  # fmt: skip


def quick_read(items: list[dict], keywords: list[dict], report: Report | None) -> list[dict]:
    """Phần đọc nhanh bằng tiếng Việt dễ hiểu: hiện trên giao diện và ở sheet đầu của báo cáo."""
    from prompt_tuan import product_type

    top = items[: max(1, len(items) // 4)]
    chars = sorted(x["chars"] for x in top)
    lo, hi = chars[len(chars) // 4], min(200, chars[(len(chars) * 3) // 4])
    clean = sum(not x["issues"] for x in items)
    common = Counter(i.split(":")[0] for x in items for i in x["issues"]).most_common(4)
    secs = [
        {"title": "Dữ liệu", "lines": [f"Đã xem {len(items)} title đối thủ, xếp theo lượng bán."
                                       + (" Hơi ít, kết quả chỉ để tham khảo." if len(items) < 20 else "")]},
        {"title": "Nên viết title dài bao nhiêu", "lines": [
            f"{len(top)} title bán chạy nhất thường dài {lo}–{hi} ký tự (ở giữa là {median(chars):.0f}).",
            f"→ Viết title của bạn khoảng {lo}–{hi} ký tự. Không bao giờ quá 200."]},
        {"title": "Đừng chép nguyên title đối thủ", "lines": [
            f"Chỉ {clean}/{len(items)} title đối thủ không dính lỗi chính sách. Lỗi hay gặp:",
            *(f"• {FRIENDLY.get(k, k)}: {v} title" for k, v in common),
            "→ Học cách chọn từ và thứ tự từ, nhưng tự viết lại cho đúng luật."]},
    ]
    groups: dict[str, list[dict]] = {}
    for x in items:
        groups.setdefault(product_type(x["title"]), []).append(x)
    kw_lines, brands = [], competitor_brands(items)

    def useful(k: dict) -> bool:
        ws = k["keyword"].split()
        return k["n"] <= 2 and not set(ws) & brands and ws[0] not in SMALL_WORDS and ws[-1] not in SMALL_WORDS

    for name, g in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if len(g) >= 3:
            kws = [k["keyword"] for k in keyword_table(g, 40) if useful(k)][:8]
            kw_lines.append(f"• {name} ({len(g)} title): {', '.join(kws)}")
    if kw_lines:
        secs.append({"title": "Từ khóa hay có trong title bán chạy, theo loại hàng", "lines": [
            *kw_lines, "→ Chỉ dùng từ đúng với sản phẩm của bạn; không thêm chất liệu, kiểu dáng mà hàng không có."]})
    if report and report.insights:
        secs.append({"title": "AI nhận xét (nên kiểm tra lại)", "lines": [f"• {s}" for s in report.insights[:6]]})
    secs.append({"title": "Làm gì tiếp", "lines": [
        "1. Sang tab 2, chọn tuần mới nhất và lọc đúng loại hàng của bạn.",
        "2. Bấm Top 15 → Chọn, rồi Tạo prompt.",
        "3. Dán prompt vào ChatGPT/Gemini, điền thông tin sản phẩm ở cuối.",
        "4. Đọc lại title AI viết: không lặp từ, không quá 200 ký tự, không có thương hiệu shop khác."]})
    return secs


def write_report(path: Path, items: list[dict], stats: dict, keywords: list[dict], report: Report | None) -> None:
    wb = Workbook()
    quick: list[list] = []
    for s in quick_read(items, keywords, report):
        quick += [[s["title"].upper(), ""], *(["", line] for line in s["lines"]), ["", ""]]
    ws = sheet(wb, "Doc nhanh", [("Phần", 34), ("Nội dung", 120)], quick, first=True)
    for row in ws.iter_rows(min_row=2):
        if row[0].value:
            row[0].font = Font(bold=True)
    summary = [[k, v] for k, v in stats.items()]
    if report:
        summary += [["", ""], ["NHẬN ĐỊNH TỪ ĐỐI THỦ", ""], *([f"{i}.", s] for i, s in enumerate(report.insights, 1))]
        summary += [["", ""], ["TỪ KHÓA NÊN DÙNG", ", ".join(report.keywords_to_use)]]
        summary += [["", ""], ["QUY TRÌNH CHẠY TEST", ""], *([f"Bước {i}", s] for i, s in enumerate(report.test_process, 1))]
    summary += [["", ""], ["CHÍNH SÁCH ÁP DỤNG", POLICY_SUMMARY]]
    sheet(wb, "So lieu", [("Mục", 32), ("Nội dung", 120)], summary)

    from prompt_tuan import product_type

    rows = [[i, x["title"], x["sold"], x["chars"], product_type(x["title"]), "\n".join(map(friendly, x["issues"])) or "OK",
             x["url"]] for i, x in enumerate(items, 1)]  # fmt: skip
    ws = sheet(wb, "Kiem tra title", [("#", 5), ("Title", 70), ("Đã bán", 11), ("Ký tự", 7), ("Loại hàng", 18),
               ("Lỗi chính sách", 50), ("Link", 30)], rows)  # fmt: skip
    for row in ws.iter_rows(min_row=2):
        row[5].fill = GOOD if row[5].value == "OK" else BAD

    sheet(wb, "Tu khoa", [("Từ khóa / cụm từ", 32), ("Số từ", 7), ("Số title có", 12), ("Tổng đã bán", 14)],
          [[k["keyword"], k["n"], k["titles"], k["sold"]] for k in keywords])  # fmt: skip
    if report:
        brands = competitor_brands(items)
        sheet(wb, "Cong thuc doi thu", [("Công thức", 42), ("Số title", 9), ("Vì sao hiệu quả", 60), ("Ví dụ", 60)],
              [[p.formula, p.titles_using, p.why_it_works, p.example] for p in report.patterns])  # fmt: skip
        rows = []
        for t in sorted(report.tests, key=lambda t: t.priority):
            for j, v in enumerate(t.variants):
                issues = [friendly(i) for i in check_written(v.title, brands)]
                rows.append([t.priority, t.hypothesis if j == 0 else "", t.variable if j == 0 else "",
                             ("Đối chứng: " if j == 0 else "") + v.name, v.title, len(v.title),
                             "\n".join(issues) or "OK", v.formula, t.metric if j == 0 else "",
                             t.duration_days if j == 0 else ""])  # fmt: skip
        ws = sheet(wb, "Plan test", [("Ưu tiên", 8), ("Giả thuyết", 40), ("Yếu tố thay đổi", 22), ("Biến thể", 22),
                   ("Title", 60), ("Ký tự", 7), ("Kiểm tra chính sách", 28), ("Công thức", 30), ("Chỉ số", 18),
                   ("Số ngày", 8)], rows)  # fmt: skip
        for row in ws.iter_rows(min_row=2):
            row[6].fill = GOOD if row[6].value == "OK" else BAD
    wb.save(path)


# ------------------------------------------------------------------ 6. CHẠY
def main() -> Path | None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Phân tích title TikTok Shop US từ file Excel đã cào")
    ap.add_argument("files", nargs="*", help="File Excel (mặc định: mọi file tiktok_shop_us_*.xlsx trong thư mục)")
    ap.add_argument("--product", default="", help="Mô tả sản phẩm của bạn để AI viết các title test")
    ap.add_argument("--model", default="", help="Model AI (mặc định: LLM_MODEL trong .env)")
    ap.add_argument("--no-ai", action="store_true", help="Chỉ kiểm tra chính sách và thống kê, không gọi AI")
    ap.add_argument("--out", help=argparse.SUPPRESS)
    args = ap.parse_args()

    from duong_dan import EXCEL, REPORTS

    files = [Path(f) for f in args.files] or sorted(EXCEL.glob("tiktok_shop_us_*.xlsx"))
    if missing := [str(f) for f in files if not f.exists()]:
        sys.exit("Không thấy file: " + ", ".join(missing))
    items = load_titles(files)
    if not items:
        sys.exit("Không có title nào để phân tích. Hãy cào dữ liệu trước.")
    print(f"Đọc {len(files)} file, có {len(items)} title khác nhau.")
    if len(items) < 15:
        print(f"Lưu ý: {len(items)} title là ít, nhận định về đối thủ chưa đáng tin. Nên có từ 20-30 title trở lên.")

    stats, keywords = overview(items), keyword_table(items)
    report = None
    if not args.no_ai:
        model_name = args.model or os.environ.get("LLM_MODEL", "").strip()
        if not model_name:
            sys.exit("Chưa có LLM_MODEL trong .env (hoặc dùng --no-ai).")
        print(f"Đang nhờ AI phân tích ({model_name}), 1 lượt gọi…")
        try:
            report = ask_ai(items, stats, keywords, args.product.strip(), model_name)
        except Exception as e:  # vẫn xuất phần kiểm tra bằng code
            print(f"AI lỗi, chỉ xuất phần kiểm tra chính sách và thống kê: {type(e).__name__}: {str(e)[:300]}")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = Path(args.out) if args.out else REPORTS / f"phan_tich_title_{stamp}.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_report(out, items, stats, keywords, report)
    out.with_suffix(".json").write_text(json.dumps(quick_read(items, keywords, report), ensure_ascii=False), encoding="utf-8")
    prompt = out.with_name(f"prompt_listing_{stamp}.md")
    prompt.write_text(build_prompt(items, keywords, report), encoding="utf-8")
    print(f"Title không thấy lỗi chính sách: {stats['Title không thấy lỗi chính sách']}")
    if report:
        print(f"AI: {len(report.patterns)} công thức đối thủ, {len(report.tests)} thử nghiệm.")
    print(f"Prompt để dán vào AI khác (viết title + mô tả):\n{prompt}")
    print(f"Đã lưu báo cáo:\n{out}")
    return out


if __name__ == "__main__":
    main()
