"""Lấy title + mô tả sản phẩm bán chạy trên TikTok Shop US bằng browser-use, xuất ra Excel.

Ví dụ:
    python scrape_tiktok_shop.py --check-proxy
    python scrape_tiktok_shop.py --category "Women's Dresses" --limit 5
    python scrape_tiktok_shop.py --category "Women's Dresses" --category "Women's Tops" --limit 20
    python scrape_tiktok_shop.py --limit 10 --fields title,description,rating,shop

Script chỉ đọc trang công khai, không đăng nhập. Gặp CAPTCHA thì dừng lại chờ bạn tự xử lý.
"""

from __future__ import annotations

import _thread
import argparse
import asyncio
import base64
import ipaddress
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env", override=True)

from browser_use import Agent, Browser, Tools  # noqa: E402  (phải nạp .env trước)
from browser_use.browser import local as bu_local  # noqa: E402
from browser_use.llm import ChatOpenAI  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402

START_URL = "https://shop.tiktok.com/us"
PRODUCT_ID = re.compile(r"shop\.tiktok\.com/.*?(\d{15,})")
MAX_LIMIT = 100

# Thông tin chọn được bằng --fields hoặc FIELDS trong .env:
# tên -> (tiêu đề cột Excel, độ rộng cột, hướng dẫn cho agent)
FIELDS = {
    "title": ("Title", 55, "the full product title, exactly as shown"),
    "description": (
        "Mô tả", 90,
        'the complete text of the product description section, exactly as shown. Expand "See more" first. '
        'Not the reviews, shipping policy or related products. If it only contains images, use ""',
    ),
    "sold": ("Đã bán", 12, 'the sold text, e.g. "2.3K sold"'),
    "price": ("Giá", 14, "the current price text"),
    "original_price": ("Giá gốc", 14, "the crossed-out price before discount"),
    "rating": ("Điểm đánh giá", 14, "the average star rating, e.g. 4.8"),
    "reviews": ("Số đánh giá", 14, "the number of reviews"),
    "shop": ("Tên shop", 26, "the name of the shop selling it"),
    "variants": ("Phân loại", 45, 'the option names and values, e.g. "Color: Black, Red | Size: S, M, L"'),
    "specs": ("Thông số", 45, 'the product details / specifications table, one "name: value" per line'),
    "images": ("Link ảnh", 50, "the URLs of the main gallery images, one per line"),
    "category": ("Danh mục", 24, "the real name of the category it was found in"),
    "url": ("Link", 50, "the product page URL"),
}  # fmt: skip
DEFAULT_FIELDS = "title,description,sold,price,category,url"
REQUIRED = ("title", "sold", "url")  # luôn thu thập để lọc trùng và xếp hạng, chỉ hiện trong Excel nếu được chọn


# ------------------------------------------------------------------ 1. PROXY
class Upstream(NamedTuple):
    scheme: str  # "http" hoặc "socks5"
    host: str
    port: int
    user: str
    password: str


def parse_proxy(raw: str) -> Upstream:
    """'http://user:pass@host:port' hoặc 'socks5://user:pass@host:port' -> Upstream."""
    raw = raw.strip()
    u = urlsplit(raw if "://" in raw else f"http://{raw}")
    scheme = {"http": "http", "https": "http", "socks5": "socks5", "socks5h": "socks5"}.get(u.scheme.lower())
    if not scheme:
        sys.exit("PROXY_URL phải là proxy HTTP hoặc SOCKS5, ví dụ socks5://user:pass@host:port")
    try:
        port = u.port
    except ValueError:
        port = None
    if not u.hostname or not port:
        sys.exit(f"PROXY_URL sai định dạng. Đúng: {scheme}://user:pass@host:port")
    return Upstream(scheme, u.hostname, port, unquote(u.username or ""), unquote(u.password or ""))


class ProxyFailure(Exception):
    def __init__(self, status: str, reason: str):
        super().__init__(reason)
        self.status = status


SOCKS_ERRORS = {
    1: "lỗi chung của máy chủ SOCKS", 2: "máy chủ SOCKS không cho phép kết nối", 3: "mạng không tới được",
    4: "máy đích không tới được", 5: "máy đích từ chối kết nối", 6: "hết thời gian (TTL)",
    7: "lệnh không được hỗ trợ", 8: "kiểu địa chỉ không được hỗ trợ",
}  # fmt: skip


class ProxyRelay:
    """Cổng HTTP trung gian trên 127.0.0.1: Chrome không nhận user:pass trong --proxy-server
    (và không hỗ trợ SOCKS5 có mật khẩu), nên cổng này nhận kết nối từ Chrome rồi tự đăng nhập
    vào proxy thật (HTTP hoặc SOCKS5) trước khi chuyển đi."""

    def __init__(self, upstream: Upstream):
        self.up = upstream
        self.local_port = 0
        self._ready = threading.Event()
        self.auth = None
        self.last_error = ""
        if upstream.scheme == "http" and upstream.user:
            pair = f"{upstream.user}:{upstream.password}"
            self.auth = "Basic " + base64.b64encode(pair.encode()).decode()

    def start(self) -> str:
        threading.Thread(target=lambda: asyncio.run(self._serve()), daemon=True).start()
        if not self._ready.wait(10):
            sys.exit("Không mở được cổng proxy trung gian trên máy.")
        return f"http://127.0.0.1:{self.local_port}"

    async def _serve(self) -> None:
        def quiet(loop, ctx):  # khi script thoát, các kết nối đang mở bị bỏ dở: không cần báo
            if not str(ctx.get("message", "")).startswith("Task was destroyed"):
                loop.default_exception_handler(ctx)

        asyncio.get_running_loop().set_exception_handler(quiet)
        server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.local_port = server.sockets[0].getsockname()[1]
        self._ready.set()
        async with server:
            await server.serve_forever()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        up_writer = None
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            first, _, rest = head.partition(b"\r\n")
            if self.up.scheme == "socks5":
                up_reader, up_writer = await self._open_socks5(first, rest, writer)
            else:
                extra = f"Proxy-Authorization: {self.auth}\r\n".encode() if self.auth else b""
                if not first.startswith(b"CONNECT "):  # http thường: mỗi kết nối một request
                    rest = re.sub(rb"(?im)^(proxy-)?connection:[^\r\n]*\r\n", b"", rest)
                    extra += b"Connection: close\r\n"
                up_reader, up_writer = await asyncio.open_connection(self.up.host, self.up.port)
                up_writer.write(first + b"\r\n" + extra + rest)
                await up_writer.drain()
            await asyncio.gather(self._pipe(reader, up_writer), self._pipe(up_reader, writer))
        except ProxyFailure as e:
            self.last_error = str(e)
            body = f"Proxy SOCKS5: {e}".encode()
            writer.write(
                f"HTTP/1.1 {e.status}\r\nContent-Type: text/plain; charset=utf-8\r\n"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body
            )
            await writer.drain()
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError):
            pass
        finally:
            for w in (writer, up_writer):
                if w is not None:
                    w.close()

    async def _open_socks5(self, first: bytes, rest: bytes, client: asyncio.StreamWriter):
        """Đọc request HTTP của Chrome, mở đường hầm SOCKS5 tới máy đích rồi trả về luồng đã nối."""
        method, target, version = first.decode("latin-1").split(" ", 2)
        if method == "CONNECT":  # https
            host, _, port = target.rpartition(":")
            host, port = host.strip("[]"), int(port or 443)
        else:  # http thường: Chrome gửi URL đầy đủ, máy đích cần dạng /path
            u = urlsplit(target)
            host, port = u.hostname or "", u.port or 80
            path = (u.path or "/") + (f"?{u.query}" if u.query else "")
            rest = re.sub(rb"(?im)^(proxy-)?connection:[^\r\n]*\r\n", b"", rest)
            rest = re.sub(rb"(?im)^proxy-authorization:[^\r\n]*\r\n", b"", rest)
            first = f"{method} {path} {version}".encode("latin-1")
        if not host:
            raise ProxyFailure("400 Bad Request", "không đọc được địa chỉ máy đích")
        try:
            up_reader, up_writer = await asyncio.wait_for(asyncio.open_connection(self.up.host, self.up.port), 30)
        except (OSError, asyncio.TimeoutError) as e:
            raise ProxyFailure("502 Bad Gateway", f"không kết nối được tới {self.up.host}:{self.up.port} ({e})") from e
        try:
            await asyncio.wait_for(self._socks5_handshake(up_reader, up_writer, host, port), 30)
        except asyncio.IncompleteReadError as e:
            up_writer.close()
            raise ProxyFailure("502 Bad Gateway", "máy chủ ngắt kết nối giữa chừng, có thể cổng này không phải SOCKS5") from e
        except BaseException:
            up_writer.close()
            raise
        if method == "CONNECT":
            client.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await client.drain()
        else:
            up_writer.write(first + b"\r\nConnection: close\r\n" + rest)
            await up_writer.drain()
        return up_reader, up_writer

    async def _socks5_handshake(self, r: asyncio.StreamReader, w: asyncio.StreamWriter, host: str, port: int) -> None:
        user, password = self.up.user.encode(), self.up.password.encode()
        w.write(b"\x05\x02\x00\x02" if user else b"\x05\x01\x00")  # 0 = không mật khẩu, 2 = user/pass
        await w.drain()
        ver, chosen = await r.readexactly(2)
        if ver != 5:
            raise ProxyFailure("502 Bad Gateway", "cổng này không phải proxy SOCKS5")
        if chosen == 2:
            if not user:
                raise ProxyFailure("407 Proxy Authentication Required", "proxy đòi user/pass nhưng chưa điền")
            w.write(b"\x01" + bytes([len(user)]) + user + bytes([len(password)]) + password)
            await w.drain()
            _, status = await r.readexactly(2)
            if status != 0:
                raise ProxyFailure("407 Proxy Authentication Required", "sai user hoặc pass")
        elif chosen != 0:
            raise ProxyFailure("407 Proxy Authentication Required", "proxy không chấp nhận cách đăng nhập này")
        try:
            ip = ipaddress.ip_address(host)
            addr = (b"\x01" if ip.version == 4 else b"\x04") + ip.packed
        except ValueError:  # tên miền: để proxy tự phân giải DNS ở Mỹ
            name = host.encode("idna")
            addr = b"\x03" + bytes([len(name)]) + name
        w.write(b"\x05\x01\x00" + addr + port.to_bytes(2, "big"))
        await w.drain()
        _, rep, _, atyp = await r.readexactly(4)
        if rep != 0:
            raise ProxyFailure("502 Bad Gateway", f"{SOCKS_ERRORS.get(rep, f'mã lỗi {rep}')} ({host}:{port})")
        size = {1: 4, 4: 16}.get(atyp) or (await r.readexactly(1))[0]
        await r.readexactly(size + 2)  # bỏ qua địa chỉ proxy báo lại

    @staticmethod
    async def _pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
        try:
            while data := await src.read(65536):
                dst.write(data)
                await dst.drain()
            if dst.can_write_eof():
                dst.write_eof()
        except OSError:
            dst.close()


def check_proxy(proxy: str, relay: ProxyRelay | None = None) -> None:
    """Dừng sớm nếu proxy chết hoặc không phải IP Mỹ."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    try:
        with opener.open("https://ipinfo.io/json", timeout=30) as r:
            info = json.load(r)
    except Exception as e:
        reason = f"{e} - {relay.last_error}" if relay and relay.last_error else e
        sys.exit(f"Không kết nối được qua proxy: {reason}\nKiểm tra host, port, user, pass và hạn dùng của proxy.")
    print(f"Proxy OK: IP {info.get('ip')} - {info.get('city')}, {info.get('country')}")
    if info.get("country") != "US":
        sys.exit("Proxy này không ra IP Mỹ nên trang sản phẩm US sẽ không mở được.")


def use_proxy_in_chrome(proxy: str) -> None:
    """browser-use 1.0 chưa có tham số proxy cho Chrome trên máy, nên thêm cờ khởi động của Chrome."""
    original = bu_local.chrome_args

    def with_proxy(*args, **kwargs):
        flags = original(*args, **kwargs)
        return [*flags[:-1], f"--proxy-server={proxy}", "--lang=en-US", flags[-1]]

    bu_local.chrome_args = with_proxy


# ------------------------------------------------------------------ 2. MODEL AI
# Có sẵn trong browser-use: openai:..., google:..., anthropic:..., bu-...
# Thêm các nhà cung cấp dùng chung chuẩn API của OpenAI: tiền tố trong LLM_MODEL -> (địa chỉ API, biến chứa key)
OPENAI_COMPATIBLE = {
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "cerebras": ("https://api.cerebras.ai/v1", "CEREBRAS_API_KEY"),
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "deepseek": ("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY"),
    "xai": ("https://api.x.ai/v1", "XAI_API_KEY"),
    "omniroute": ("http://localhost:20128/v1", "OMNIROUTE_API_KEY"),  # cổng AI OmniRoute, key tạo ở trang Endpoints
    "ollama": ("http://localhost:11434/v1", None),  # chạy model trên chính máy này, không cần key
    "custom": ("", "CUSTOM_API_KEY"),  # nhà cung cấp khác: điền CUSTOM_BASE_URL
}  # fmt: skip


def make_llm(name: str) -> object:
    """'groq:<model>' -> ChatOpenAI trỏ tới Groq. Tên của browser-use (openai:, google:, ...) giữ nguyên."""
    prefix, _, model = name.partition(":")
    if prefix not in OPENAI_COMPATIBLE:
        return name
    url, key_name = OPENAI_COMPATIBLE[prefix]
    url = os.environ.get(f"{prefix.upper()}_BASE_URL", "").strip() or url
    if not url:
        sys.exit(f"Chưa có {prefix.upper()}_BASE_URL trong .env (địa chỉ API, thường kết thúc bằng /v1).")
    if not model:
        sys.exit(f"LLM_MODEL thiếu tên model. Ví dụ: {prefix}:<tên model>")
    key = os.environ.get(key_name, "").strip() if key_name else ""
    if key_name and not key and prefix not in ("custom", "omniroute"):  # OmniRoute có thể tắt yêu cầu key
        sys.exit(f"Chưa có {key_name} trong file .env.")
    return ChatOpenAI(model, api_key=key or "none", base_url=url)


# ------------------------------------------------------------------ 3. AGENT
TASK = """Collect best-selling products from the public TikTok Shop US website.

Categories: {categories}
Products wanted: {limit} per category.

Step 1 - find candidates, for each category:
- Open {start} and find the category through the site's own category links (URLs look like /us/c/<name>/<id>).
  If there is no exact match, use the closest one and record its real name.
- Scroll or press "View more" until about {candidates} product cards are loaded, or no more appear.
- From each card read the product URL (/us/pdp/...) and the "sold" text (e.g. "2.3K sold"). The star rating sits right
  before it ("4.1298 sold" is rating 4.1 and 298 sold), so read the sold text from its own element.
- Keep the {limit} products with the highest sold number.

Step 2 - open each kept product page and read:
{field_rules}

Saving: keep a Python list `products` of dicts with keys
  {keys}
and call checkpoint('products.json', products) after EVERY product page. Copy text with js() straight into the
list. Never retype, summarise, translate or invent text. If a field is missing on the page, use "".

Finish with a one-line summary: how many products were saved and what failed."""

RULES = """Rules for this run:
- Go slowly, like a person. Before opening each product page, time.sleep(random.uniform({delay}, {delay_max})) (import random).
  After each scroll or "View more" click, time.sleep(random.uniform(2, 4)). Use one tab. Open at most 6 products
  per cell.
- If a CAPTCHA, "verify" or security check appears, do not touch or solve it and do not try another route to the
  page. Call the ask_human tool and wait. If it answers STOP, finish with what is already saved.
- If the site answers with an access-denied or rate-limit page, or says a product is unavailable in this region,
  do not retry more than once: skip that product, and after 3 in a row finish with what is saved.
- Read only. Do not log in, add to cart, follow, message or submit any form."""


NOTIFY_PS = r"""
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$n = New-Object System.Windows.Forms.NotifyIcon
$n.Icon = [System.Drawing.SystemIcons]::Warning
$n.Visible = $true
$n.ShowBalloonTip(15000, 'TikTok Shop scraper', $env:SCRAPER_NOTE, 'Warning')
Start-Sleep -Seconds 16
$n.Dispose()
"""


def alert(message: str) -> None:
    """Hiện thông báo Windows (không chặn script). Tắt bằng CAPTCHA_ALERT=off trong .env."""
    if os.name != "nt" or os.environ.get("CAPTCHA_ALERT", "on").strip().lower() in ("off", "0", "false", "no"):
        return
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-Command", NOTIFY_PS],
            env={**os.environ, "SCRAPER_NOTE": message[:250]},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )  # fmt: skip
    except OSError:
        pass


def build_tools(cooldown: int) -> Tools:
    tools = Tools()

    @tools.action("Ask the person at the computer to handle a CAPTCHA or security check in the open browser window.")
    def ask_human(reason: str) -> str:
        print(f"\n>>> Cần bạn xử lý trong cửa sổ Chrome: {reason}")
        alert("Gặp CAPTCHA, cần bạn xử lý trong cửa sổ Chrome rồi nhấn Enter ở cửa sổ chạy script.")
        try:
            answer = input(">>> Xong thì nhấn Enter. Muốn dừng thì gõ q rồi Enter: ")
        except EOFError:
            answer = "q"
        if answer.strip().lower() == "q":
            return "STOP"
        if cooldown:  # nghỉ thật (không phụ thuộc agent) để trang bớt nghi
            print(f">>> Nghỉ {cooldown} giây cho trang bớt nghi rồi chạy tiếp...")
            time.sleep(cooldown)
        return "Done. Check the page again and continue, slowly."

    return tools


# ------------------------------------------------------------------ 4. EXCEL
def sold_number(text: object) -> int | None:
    """'2.3K sold' -> 2300, '1,204 sold' -> 1204. Không đọc được thì None."""
    # (?:[0-5]\.\d(?=\d))? bỏ điểm đánh giá bị dính phía trước: '4.1298 sold' = 4.1 sao + 298 đã bán
    m = re.search(r"(?:[0-5]\.\d(?=\d))?(\d[\d.,]*)\s*([KMB]?)\+?\s*(?:items?\s*)?sold", str(text or ""), re.I) or re.fullmatch(
        r"\s*(\d[\d.,]*)\s*([KMB]?)\+?\s*", str(text or ""), re.I
    )
    if not m:
        return None
    scale = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[m[2].upper()]
    return round(float(m[1].rstrip(".,").replace(",", "")) * scale)


def load_products(path: Path) -> list[dict]:
    """Đọc dữ liệu agent đã lưu, bỏ dòng không có title hoặc link sản phẩm thật, bỏ trùng, xếp theo lượng bán."""
    if not path.exists():
        return []
    seen, rows = set(), []
    for p in json.loads(path.read_text(encoding="utf-8")):
        found = PRODUCT_ID.search(str(p.get("url") or ""))
        title = str(p.get("title") or "").strip()
        if not found or not title or found[1] in seen:
            continue
        seen.add(found[1])
        rows.append({**p, "title": title, "sold_n": sold_number(p.get("sold"))})
    rows.sort(key=lambda p: p["sold_n"] if p["sold_n"] is not None else -1, reverse=True)
    return rows


def write_excel(rows: list[dict], path: Path, fields: list[str]) -> None:
    columns = [("STT", 6), *(FIELDS[f][:2] for f in fields)]
    wb = Workbook()
    ws = wb.active
    ws.title = "San pham hot"
    ws.append([name for name, _ in columns])
    for i, p in enumerate(rows, 1):
        values = [i, *(p["sold_n"] if f == "sold" else p.get(f) for f in fields)]
        for col, value in enumerate(values, 1):
            cell = ws.cell(i + 1, col)
            if isinstance(value, int):
                cell.value = value
                cell.number_format = "#,##0"
            elif value:
                if isinstance(value, list):
                    value = "\n".join(map(str, value))
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", str(value))[:32767]  # giới hạn một ô của Excel
                cell.data_type = "s"  # chữ bắt đầu bằng "=" vẫn là chữ, không thành công thức
            cell.alignment = Alignment(vertical="top", wrap_text=columns[col - 1][1] >= 45)
    for col, (_, width) in enumerate(columns, 1):
        head = ws.cell(1, col)
        head.font = Font(bold=True, color="FFFFFF")
        head.fill = PatternFill("solid", fgColor="1F2937")
        ws.column_dimensions[head.column_letter].width = width
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions
    wb.save(path)


def export(run_dir: Path, out: Path, fields: list[str], total: int) -> Path | None:
    rows = load_products(run_dir / "products.json")
    if not rows:
        print(f"Chưa lấy được sản phẩm nào. Xem thư mục {run_dir}")
        return None
    write_excel(rows, out, fields)
    print(f"Đã lưu {len(rows)}/{total} sản phẩm vào:\n{out}")
    for f in fields:
        if empty := sum(p["sold_n"] is None if f == "sold" else not p.get(f) for p in rows):
            print(f"  - {FIELDS[f][0]}: {empty} sản phẩm không có dữ liệu")
    return out


# ------------------------------------------------------------------ 5. CHẠY
def duration(seconds: float) -> str:
    s = max(0, round(seconds))
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h} giờ {m} phút" if h else f"{m} phút {s:02d} giây" if m else f"{s} giây"


def stop_on_file(path: Path, finished: threading.Event) -> None:
    """Nút Dừng của giao diện tạo file STOP: dừng như khi nhấn Ctrl+C, phần đã lấy vẫn được xuất."""
    while not finished.wait(1):
        if path.exists():
            _thread.interrupt_main()
            return


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Lấy title + mô tả sản phẩm bán chạy trên TikTok Shop US ra Excel")
    ap.add_argument("--category", action="append", help="Tên danh mục tiếng Anh, lặp lại được nhiều lần")
    ap.add_argument("--limit", type=int, default=os.environ.get("LIMIT") or 10,
                    help=f"Số sản phẩm mỗi danh mục (mặc định 10, tối đa {MAX_LIMIT})")  # fmt: skip
    ap.add_argument("--fields", default=os.environ.get("FIELDS") or DEFAULT_FIELDS,
                    help=f"Thông tin cần lấy, cách nhau bằng dấu phẩy, hoặc all. Có: {', '.join(FIELDS)}")  # fmt: skip
    ap.add_argument("--cooldown", type=int, default=20, help="Số giây nghỉ thêm sau mỗi lần xử lý CAPTCHA (0 = không nghỉ)")
    ap.add_argument("--delay", type=int, default=5, help="Số giây nghỉ giữa hai trang sản phẩm (tối thiểu 3)")
    ap.add_argument("--check-proxy", action="store_true", help="Chỉ kiểm tra proxy rồi thoát")
    ap.add_argument("--run-name", help=argparse.SUPPRESS)  # giao diện đặt tên cho lần chạy
    ap.add_argument("--export-run", action="store_true", help=argparse.SUPPRESS)  # chỉ xuất lại Excel từ lần chạy đó
    args = ap.parse_args()
    if args.run_name and not re.fullmatch(r"[0-9_]+", args.run_name):
        ap.error("--run-name chỉ gồm số và dấu _")
    if not 1 <= args.limit <= MAX_LIMIT:
        ap.error(f"--limit phải từ 1 đến {MAX_LIMIT}")
    args.delay = max(args.delay, 3)
    args.cooldown = max(args.cooldown, 0)
    env_categories = [c.strip() for c in os.environ.get("CATEGORIES", "").split(";") if c.strip()]
    args.category = args.category or env_categories or ["Women's Dresses"]
    wanted = [f.strip().lower() for f in args.fields.split(",") if f.strip()]
    args.fields = list(FIELDS) if wanted == ["all"] else list(dict.fromkeys(wanted))
    if unknown := [f for f in args.fields if f not in FIELDS]:
        ap.error(f"không có thông tin: {', '.join(unknown)}. Chọn trong: {', '.join(FIELDS)}")
    if not args.fields:
        ap.error("--fields đang trống")
    return args


def main(llm: object = None) -> Path | None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # để Windows in được tiếng Việt
    args = parse_args()
    stamp = args.run_name or datetime.now().strftime("%Y%m%d_%H%M%S")
    from duong_dan import EXCEL, RUNS

    run_dir, out = RUNS / stamp, EXCEL / f"tiktok_shop_us_{stamp}.xlsx"
    total = args.limit * len(args.category)
    if args.export_run:
        return export(run_dir, out, args.fields, total)
    if not os.environ.get("PROXY_URL"):
        sys.exit("Chưa có PROXY_URL. Đổi tên env.example thành .env rồi điền thông tin.")
    relay = ProxyRelay(parse_proxy(os.environ["PROXY_URL"]))
    proxy = relay.start()
    check_proxy(proxy, relay)
    if args.check_proxy:
        return None
    llm = llm or make_llm(os.environ.get("LLM_MODEL", "").strip())
    if not llm:
        sys.exit("Chưa có LLM_MODEL trong file .env.")
    use_proxy_in_chrome(proxy)

    run_dir.mkdir(parents=True, exist_ok=True)
    collect = list(dict.fromkeys([*REQUIRED, *args.fields]))
    print(f"Danh mục: {'; '.join(args.category)} | {args.limit} sản phẩm/danh mục | Lấy: {', '.join(args.fields)}")
    agent = Agent(
        TASK.format(
            categories="; ".join(args.category), limit=args.limit, start=START_URL, candidates=max(40, args.limit * 3),
            field_rules="\n".join(f"- {f}: {FIELDS[f][2]}." for f in collect), keys=", ".join(collect),
        ),  # fmt: skip
        llm=llm,
        # Hồ sơ Chrome riêng cho script, không đụng tới Chrome hay KikiLogin của bạn
        browser=Browser(
            "chromium",
            headless=False if bu_local.has_display() else None,
            user_data_dir=HERE / "chrome_profile",
            allowed_domains=["tiktok.com", "*.tiktok.com"],
        ),
        tools=build_tools(args.cooldown),
        extend_system_message=RULES.format(delay=args.delay, delay_max=args.delay * 2),
        workspace=run_dir,
        judge=False,  # bỏ lượt chấm điểm cuối để đỡ tốn token
    )
    started = time.monotonic()
    finished = threading.Event()
    threading.Thread(target=stop_on_file, args=(run_dir / "STOP", finished), daemon=True).start()
    try:
        result = agent.run_sync(max_steps=40 + total * 3, timeout=900 + total * 90)
        finished.set()
        print(f"\nAgent: {result.final_result() or result.errors()}")
    except KeyboardInterrupt:
        print("\nĐã dừng, vẫn xuất phần đã lấy được.")
    path = export(run_dir, out, args.fields, total)
    print(f"Thời gian cào: {duration(time.monotonic() - started)}")
    return path


if __name__ == "__main__":
    main()
