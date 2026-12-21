"""Lấy dữ liệu TikTok Shop qua Apify (Actor pro100chok/tiktok-shop-scraper-usage) cho giao diện.

Chạy ở nền: gửi yêu cầu -> Apify chạy (hỏi trạng thái mỗi 5 giây) -> tải về -> lọc -> xuất Excel cho tab 2.
Mỗi lần chạy tính phí vào tài khoản Apify của bạn (khoảng $0.002/sản phẩm ở gói Free), luôn có trần chi phí.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from openpyxl import Workbook

HERE = Path(__file__).resolve().parent
from duong_dan import APIFY, EXCEL  # noqa: E402
API = os.environ.get("APIFY_API_BASE", "https://api.apify.com").rstrip("/")  # đổi được để chạy thử không tốn tiền
ACTOR = "pro100chok~tiktok-shop-scraper-usage"
PRICE_PER_ITEM = 0.002  # gói Free của Apify, theo bảng giá Actor
SORTS = {"best_sellers", "relevance", "price_asc", "price_desc"}
REGIONS = {"us", "sg", "my", "th", "vn", "ph"}
CATEGORY_URL = re.compile(r"https://(?:shop\.tiktok\.com|www\.tiktok\.com/shop)/[a-z]{2}/c/[\w-]+/\d+")
CATEGORY_NAMES = {"womenswear-underwear": "Womenswear & Underwear", "menswear-underwear": "Menswear & Underwear",
                  "beauty-personal-care": "Beauty & Personal Care", "shoes": "Shoes", "fashion-accessories": "Fashion Accessories",
                  "sports-outdoor": "Sports & Outdoor", "phones-electronics": "Phones & Electronics"}  # fmt: skip
STEPS = ["gui", "chay", "tai", "loc", "xong"]  # thứ tự các bước hiện trên giao diện

state: dict = {"status": "", "step": "", "message": "", "run_id": None, "items": 0, "cost": 0.0, "max_items": 0,
               "cap": 0.0, "started": None, "finished": None, "file": None, "json": None, "kept": 0, "total": 0,
               "prompt": None, "label": "", "abort": False}  # fmt: skip
lock = threading.RLock()


def call(method: str, path: str, token: str, body: dict | None = None, timeout: int = 60) -> dict | list:
    req = urllib.request.Request(f"{API}{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})  # fmt: skip
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        text = e.read().decode(errors="replace")
        try:
            text = json.loads(text)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            pass
        if e.code == 401:
            text = "Token Apify sai hoặc đã bị xóa. Vào Cài đặt kết nối để nhập lại."
        elif e.code == 402:
            text = "Tài khoản Apify hết tiền hoặc hết hạn mức tháng. Nạp thêm trên Apify Console."
        raise RuntimeError(f"Apify báo lỗi {e.code}: {str(text)[:300]}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(f"Không kết nối được Apify: {getattr(e, 'reason', e)}") from None


def build_input(data: dict) -> tuple[dict, str]:
    """Đọc lựa chọn trên giao diện, trả về input cho Actor và nhãn danh mục cho file Excel."""
    mode = data.get("mode")
    region = str(data.get("region") or "us")
    if region not in REGIONS:
        raise ValueError("Chợ không hợp lệ.")
    max_items = int(data.get("max_items") or 0)
    if not 1 <= max_items <= 1000:
        raise ValueError("Số sản phẩm phải từ 1 đến 1000.")
    body = {"region": region, "maxItems": max_items, "includeReviews": False}
    if mode == "category":
        urls = [u.strip().split("?")[0] for u in str(data.get("urls") or "").splitlines() if u.strip()]
        bad = [u for u in urls if not CATEGORY_URL.fullmatch(u)]
        if not urls or bad:
            raise ValueError("Link danh mục phải có dạng https://shop.tiktok.com/us/c/ten-danh-muc/601152"
                             + (f"\nLink sai: {bad[0]}" if bad else ""))  # fmt: skip
        body |= {"scrapeType": "category", "categoryUrls": urls[:10]}
        names = [CATEGORY_NAMES.get(urlsplit(u).path.split("/")[-2], urlsplit(u).path.split("/")[-2].replace("-", " ").title())
                 for u in urls[:10]]  # fmt: skip
        label = " + ".join(names)
    elif mode == "search":
        words = [w.strip()[:80] for w in str(data.get("keywords") or "").splitlines() if w.strip()][:10]
        if not words:
            raise ValueError("Nhập ít nhất 1 từ khóa, mỗi dòng một từ khóa.")
        sort = str(data.get("sort") or "best_sellers")
        if sort not in SORTS:
            raise ValueError("Cách sắp xếp không hợp lệ.")
        body |= {"scrapeType": "search", "searchKeywords": words, "sortBy": sort, "maxItems": min(max_items, 199)}
        label = "Tìm: " + ", ".join(words)
    else:
        raise ValueError("Chọn cách lấy: theo danh mục hoặc theo từ khóa.")
    return body, label


def read_filters(data: dict) -> dict:
    def number(name: str) -> float | None:
        v = str(data.get(name) or "").strip().replace(",", ".")
        if not v:
            return None
        try:
            return max(0.0, float(v))
        except ValueError:
            raise ValueError("Ô lọc số đã bán/giá chỉ nhập số.") from None

    return {"min_sold": number("min_sold"), "price_min": number("price_min"), "price_max": number("price_max"),
            "small_only": bool(data.get("small_only"))}  # fmt: skip


def start(data: dict, token: str) -> None:
    if not token:
        raise ValueError("Chưa có token Apify. Vào tab Cài đặt kết nối, dán token rồi bấm Lưu token Apify.")
    body, label = build_input(data)
    filters = read_filters(data)
    cap = float(data.get("cap") or 0)
    if not 0.05 <= cap <= 20:
        raise ValueError("Trần chi phí phải từ $0.05 đến $20.")
    with lock:
        if state["status"] == "chay":
            raise ValueError("Đang có một lần lấy dữ liệu Apify, chờ xong hoặc bấm Hủy.")
        state.update(status="chay", step="gui", message="Đang gửi yêu cầu tới Apify…", run_id=None, items=0, cost=0.0,
                     max_items=body["maxItems"] * len(body.get("categoryUrls") or body.get("searchKeywords")), cap=cap,
                     started=time.time(), finished=None, file=None, json=None, kept=0, total=0, prompt=None,
                     label=label, abort=False)  # fmt: skip
    threading.Thread(target=work, args=(body, label, filters, cap, token, bool(data.get("weekly"))), daemon=True).start()


def cancel(token: str) -> None:
    with lock:
        if state["status"] != "chay":
            return
        state["abort"] = True
        run_id = state["run_id"]
    if run_id:
        try:
            call("POST", f"/v2/actor-runs/{run_id}/abort", token)
        except RuntimeError:
            pass


def work(body: dict, label: str, filters: dict, cap: float, token: str, weekly: bool) -> None:
    try:
        run = call("POST", f"/v2/acts/{ACTOR}/runs?maxTotalChargeUsd={cap}&timeout=900", token, body)["data"]
        run_id, dataset = run["id"], run["defaultDatasetId"]
        with lock:
            state.update(run_id=run_id, step="chay", message="Apify đang lấy dữ liệu…")
            abort_now = state["abort"]
        if abort_now:  # bấm Hủy trước khi có mã lần chạy
            call("POST", f"/v2/actor-runs/{run_id}/abort", token)
        status = run.get("status", "READY")
        while status in ("READY", "RUNNING", "ABORTING"):
            time.sleep(5)
            status = call("GET", f"/v2/actor-runs/{run_id}", token)["data"]["status"]
            count = call("GET", f"/v2/datasets/{dataset}", token)["data"].get("itemCount") or 0
            with lock:
                state.update(items=count, cost=round(count * PRICE_PER_ITEM, 3))
        aborted = status == "ABORTED"
        if status not in ("SUCCEEDED", "ABORTED", "TIMED-OUT"):
            raise RuntimeError(f"Lần chạy trên Apify kết thúc với trạng thái {status}. Xem Log trên Apify Console, mã lần chạy {run_id}.")
        with lock:
            state.update(step="tai", message="Đang tải dữ liệu từ Apify về máy…")
        items = call("GET", f"/v2/datasets/{dataset}/items?clean=1&format=json", token, timeout=180)
        items = [x for x in items if isinstance(x, dict) and x.get("type") not in ("notice", "error")]
        out = APIFY / f"{run_id}.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        with lock:
            state.update(step="loc", message="Đang lọc và xuất Excel…", json=out.name, items=len(items),
                         cost=round(len(items) * PRICE_PER_ITEM, 3))  # fmt: skip
        if not items:
            raise RuntimeError("Apify chạy xong nhưng không có sản phẩm nào. Xem lại link danh mục/từ khóa.")
        xlsx, kept, total = export(out, label, filters)
        prompt = make_weekly(out) if weekly else None
        done = "Đã hủy giữa chừng, giữ lại dữ liệu đã lấy được. " if aborted else ""
        msg = f"{done}Hoàn tất: tải {total} sản phẩm từ Apify, giữ {kept} sau khi lọc, đã lưu {xlsx.name}."
        if weekly:
            msg += f"\nPrompt tuần: {prompt}." if prompt else "\nKhông tạo được prompt tuần (xem nhật ký)."
        with lock:
            state.update(status="xong", step="xong", message=msg, file=xlsx.name, kept=kept, total=total, prompt=prompt,
                         finished=time.time())  # fmt: skip
    except Exception as e:  # noqa: BLE001 - báo mọi lỗi lên giao diện
        with lock:
            stopped = state["abort"] and not state["json"]
            state.update(status="da_dung" if stopped else "loi", message="Đã hủy." if stopped else str(e), finished=time.time())


def export(path: Path, label: str, filters: dict) -> tuple[Path, int, int]:
    from prompt_tuan import load  # dùng chung cách đọc trường dữ liệu, phân loại hàng, đánh dấu shop lớn

    items = load([path])

    def price_of(x: dict) -> float | None:
        m = re.search(r"\d+(?:\.\d+)?", (x["price"] or "").replace(",", ""))
        return float(m[0]) if m else None

    def keep(x: dict) -> bool:
        p = price_of(x)
        if filters["min_sold"] is not None and (x["sold"] or 0) < filters["min_sold"]:
            return False
        if filters["price_min"] is not None and (p is None or p < filters["price_min"]):
            return False
        if filters["price_max"] is not None and (p is None or p > filters["price_max"]):
            return False
        return not (filters["small_only"] and x["big"])

    kept = sorted((x for x in items if keep(x)), key=lambda x: x["sold"] or 0, reverse=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "San pham"
    ws.append(["Title", "Đã bán", "Giá", "Danh mục", "Tên shop", "Link"])
    for x in kept:
        p = price_of(x)
        cat = label if x["type"] == "Khác" else f"{label} > {x['type']}"
        ws.append([x["title"], x["sold"], f"${p:g}" if p is not None else "", cat, x["shop"], x["url"]])
    for col, width in zip("ABCDEF", (90, 12, 10, 40, 24, 60)):
        ws.column_dimensions[col].width = width
    out = EXCEL / f"tiktok_shop_us_apify_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    wb.save(out)
    return out, len(kept), len(items)


def make_weekly(path: Path) -> str | None:
    """Prompt tuần học từ mọi lần lấy Apify trong tuần này, không chỉ lần vừa chạy."""
    week = datetime.now().isocalendar()[:2]
    files = sorted({path, *(f for f in path.parent.glob("*.json")
                            if datetime.fromtimestamp(f.stat().st_mtime).isocalendar()[:2] == week)})  # fmt: skip
    try:
        p = subprocess.run([sys.executable, "-u", str(HERE / "prompt_tuan.py"), *map(str, files)], cwd=HERE, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=300,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = re.findall(r"prompt_tuan_\d{4}_W\d\d\.md", p.stdout)
    return found[0] if found else None


def view() -> dict:
    with lock:
        return {k: v for k, v in state.items() if k != "abort"} | {"steps": STEPS}
