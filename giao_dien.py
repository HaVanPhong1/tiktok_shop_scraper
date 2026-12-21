"""Giao diện giao việc cho scrape_tiktok_shop.py. Chạy: python giao_dien.py (hoặc bấm đúp Mo_giao_dien.bat).

Trang chỉ mở được trên chính máy này (127.0.0.1). Các việc được xếp hàng và chạy lần lượt.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
import shutil
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

BASE_ENV = dict(os.environ)  # chụp trước khi import: script con tự đọc .env mới nhất

from dotenv import dotenv_values  # noqa: E402

import apify_ui  # noqa: E402
from scrape_tiktok_shop import DEFAULT_FIELDS, FIELDS, MAX_LIMIT, OPENAI_COMPATIBLE, load_products  # noqa: E402

HERE = Path(__file__).resolve().parent
from duong_dan import APIFY, ARCHIVE, EXCEL, PROMPT_TUAN, REPORTS, RUNS, STRUCT, TUAN  # noqa: E402

ENV_FILE, SCRAPER = HERE / ".env", HERE / "scrape_tiktok_shop.py"
PORT = int(os.environ.get("GIAO_DIEN_PORT", "8765"))
KEY_NAMES = {
    "openai": "OPENAI_API_KEY", "google": "GOOGLE_API_KEY", "anthropic": "ANTHROPIC_API_KEY",
    "bu": "BROWSER_USE_API_KEY",
    **{p: name for p, (_, name) in OPENAI_COMPATIBLE.items() if name and p != "custom"},
}  # fmt: skip
KEY_OPTIONAL = {"omniroute"}  # lưu được key nhưng không bắt buộc
BASE_URL_PROVIDERS = {"omniroute"}  # cho nhập địa chỉ API trên giao diện
ASK = ">>> Cần bạn xử lý trong cửa sổ Chrome:"
ACTIVE = ("cho", "chay", "can_ban", "dang_dung")
lock = threading.RLock()


# ------------------------------------------------------------------ CÀI ĐẶT (.env)
def normalize_proxy(raw: str) -> str:
    """Nhận mọi dạng bên bán proxy hay đưa, trả về http(s)/socks5://user:pass@host:port (đã mã hóa ký tự đặc biệt).
    Không ghi loại thì coi là HTTP; proxy SOCKS5 thì thêm socks5:// ở đầu."""
    raw = raw.strip()
    scheme, sep, rest = raw.partition("://")
    if not sep:
        scheme, rest = "http", raw
    scheme = {"http": "http", "https": "http", "socks5": "socks5", "socks5h": "socks5"}.get(scheme.lower(), "")
    if not scheme:
        raise ValueError("Chỉ dùng được proxy HTTP hoặc SOCKS5. Ví dụ: socks5://123.45.67.89:8000:user:pass")
    rest = rest.rstrip("/")
    user = password = ""
    if m := re.fullmatch(r"([A-Za-z0-9.-]+:\d+):([^:]*):(.*)", rest):  # HOST:PORT:USER:PASS, mật khẩu có thể chứa @ hoặc :
        address, user, password = m.groups()
    elif "@" in rest:
        login, _, address = rest.rpartition("@")
        user, _, password = login.partition(":")
        user, password = unquote(user), unquote(password)
    else:
        parts = rest.split(":", 3)
        if len(parts) == 4:
            user, password, address = parts[0], parts[1], f"{parts[2]}:{parts[3]}"
        else:
            address = rest
    host, _, port = address.rpartition(":")
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host) or not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError("Proxy sai định dạng. Ví dụ đúng: 123.45.67.89:8000:user:pass")
    login = f"{quote(user, safe='')}:{quote(password, safe='')}@" if user else ""
    return f"{scheme}://{login}{host}:{port}"


def provider_of(model: str) -> str:
    return "bu" if model.startswith("bu-") else model.partition(":")[0]


def read_settings() -> dict:
    """Không bao giờ trả mật khẩu hay key ra trang, chỉ báo đã có hay chưa."""
    env = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    proxy, model = env.get("PROXY_URL") or "", env.get("LLM_MODEL") or ""
    scheme, sep, rest = proxy.partition("://")
    address = rest.rpartition("@")[2] if sep else proxy.rpartition("@")[2]
    if address == "host:port":  # còn nguyên chữ mẫu
        address = ""
    elif address and scheme.lower().startswith("socks"):
        address = f"socks5://{address}"
    keys = {p: bool(env.get(name)) for p, name in KEY_NAMES.items()}
    provider = provider_of(model)
    ready = bool(address and model and (keys.get(provider, True) or provider in KEY_OPTIONAL))
    bases = {p: env.get(f"{p.upper()}_BASE_URL") or "" for p in BASE_URL_PROVIDERS}  # địa chỉ, không phải bí mật
    return {"proxy": address, "model": model, "keys": keys, "ready": ready, "apify": bool(env.get("APIFY_TOKEN")),
            "bases": bases}


def save_settings(data: dict) -> None:
    updates = {}
    if proxy := str(data.get("proxy") or "").strip():
        updates["PROXY_URL"] = normalize_proxy(proxy)
    model = str(data.get("model") or "").strip()
    prefix, _, name = model.partition(":")
    if model.startswith("bu-") or not name.strip():
        ok = re.fullmatch(r"bu-[\w.-]+", model)
    elif prefix in ("omniroute", "custom", "ollama", "openrouter"):  # tên combo/model tự đặt: chữ có dấu, khoảng trắng, @...
        ok = re.fullmatch(r"[a-z-]+", prefix) and not re.search(r"[\x00-\x1f#\"'`\\]", name)
    else:
        ok = re.fullmatch(r"[a-z-]+:[\w./:@+-]+", model)
    if not ok:
        if prefix and not name.strip() and not model.startswith("bu-"):
            raise ValueError("Chưa chọn model. Bấm Lấy danh sách model rồi chọn một model hoặc combo.")
        raise ValueError(f"Tên model sai: {model!r}. Ví dụ đúng: openai:gpt-6-luna, omniroute:tên-combo hoặc bu-4.0")
    updates["LLM_MODEL"] = model
    if provider_of(model) in BASE_URL_PROVIDERS and (base := clean_base(data.get("base_url"))):
        updates[f"{provider_of(model).upper()}_BASE_URL"] = base
    if key := str(data.get("key") or "").strip():
        if not re.fullmatch(r"[\x21-\x7e]+", key) or "#" in key:
            raise ValueError("API key có khoảng trắng hoặc ký tự lạ, hãy copy lại.")
        if provider_of(model) not in KEY_NAMES:
            raise ValueError("Chưa hỗ trợ nhập key cho nhà cung cấp này, hãy điền trong file .env.")
        updates[KEY_NAMES[provider_of(model)]] = key
    write_env(updates)


def clean_base(raw: object) -> str:
    """Địa chỉ API dạng http(s)://host:port/v1. Thiếu /v1 thì tự thêm."""
    base = str(raw or "").strip().rstrip("/")
    if not base:
        return ""
    if not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+(?:/[\w.\-/]*)?", base):
        raise ValueError("Địa chỉ API sai. Ví dụ đúng: http://localhost:20128/v1")
    return base if re.search(r"/v\d+$", base) else base + "/v1"


def check_token_format(token: str) -> str:
    token = token.strip()
    if not re.fullmatch(r"apify_api_[A-Za-z0-9]{20,}", token):
        raise ValueError("Token Apify phải bắt đầu bằng apify_api_. Lấy ở Apify Console > Settings > API & Integrations.")
    return token


def save_apify_token(data: dict) -> dict:
    """Chạy thử token với Apify trước, chạy được mới lưu vào .env."""
    token = check_token_format(str(data.get("token") or ""))
    result = apify_check({"token": token})
    if not result["ok"]:
        raise ValueError("Chưa lưu: " + result["message"])
    write_env({"APIFY_TOKEN": token})
    return result


def apify_check(data: dict | None = None) -> dict:
    """Chạy thử token Apify (token vừa nhập, hoặc token đã lưu): đọc tài khoản và hạn mức tháng.
    Chỉ đọc thông tin, không chạy Actor nên không tốn tiền."""
    import apify_ui

    typed = str((data or {}).get("token") or "").strip()
    token = check_token_format(typed) if typed else apify_token()
    if not token:
        return {"ok": False, "message": "Chưa có token."}
    try:
        me = apify_ui.call("GET", "/v2/users/me", token, timeout=15).get("data") or {}
    except RuntimeError as e:
        return {"ok": False, "message": str(e)}
    out = {"ok": True, "user": me.get("username") or "", "plan": (me.get("plan") or {}).get("id") or ""}
    try:  # hạn mức tháng: không lấy được thì bỏ qua
        lim = apify_ui.call("GET", "/v2/users/me/limits", token, timeout=15).get("data") or {}
        used = (lim.get("current") or {}).get("monthlyUsageUsd")
        cap = (lim.get("limits") or {}).get("maxMonthlyUsageUsd")
        if used is not None and cap:
            out.update(used=round(float(used), 2), cap=round(float(cap), 2))
    except (RuntimeError, ValueError, TypeError, AttributeError):
        pass
    return out


def apify_token() -> str:
    return (dotenv_values(ENV_FILE).get("APIFY_TOKEN") or "").strip() if ENV_FILE.exists() else ""


def write_env(updates: dict[str, str]) -> None:
    source = ENV_FILE if ENV_FILE.exists() else HERE / "env.example"
    lines = source.read_text(encoding="utf-8-sig").splitlines() if source.exists() else []
    for name, value in updates.items():
        spots = [i for i, line in enumerate(lines) if re.match(rf"\s*{name}\s*=", line)]
        if spots:
            lines[spots[0]] = f"{name}={value}"
            lines = [line for i, line in enumerate(lines) if i not in spots[1:]]
        else:
            lines.append(f"{name}={value}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ DANH SÁCH MODEL
SKIP_MODEL = re.compile(r"embed|tts|whisper|dall-e|moderation|transcri|audio|realtime|image|vision-only|rerank|guard", re.I)


def model_request(provider: str, key: str, base_url: str = "") -> urllib.request.Request:
    """Request liệt kê model của nhà cung cấp (miễn phí, không tốn lượt AI)."""
    if provider == "google":
        url = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"
        return urllib.request.Request(url, headers={"x-goog-api-key": key})
    if provider == "anthropic":
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        return urllib.request.Request("https://api.anthropic.com/v1/models?limit=1000", headers=headers)
    if provider == "openai":
        base = "https://api.openai.com/v1"
    elif provider == "bu":
        from browser_use.llm import GATEWAY_URL

        base = GATEWAY_URL
    elif provider in OPENAI_COMPATIBLE:
        env = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
        base = base_url or (env.get(f"{provider.upper()}_BASE_URL") or "").strip() or OPENAI_COMPATIBLE[provider][0]
    else:
        raise ValueError("Không biết nhà cung cấp này.")
    if not base:
        raise ValueError(f"Chưa có {provider.upper()}_BASE_URL trong file .env.")
    return urllib.request.Request(f"{base.rstrip('/')}/models", headers={"Authorization": f"Bearer {key or 'none'}"})


def list_models(data: dict) -> dict:
    """Dùng key vừa nhập (hoặc key đã lưu) để lấy danh sách model, cho người dùng chọn thay vì tự gõ tên."""
    from browser_use.utils import urlopen_keyed  # không đi theo chuyển hướng, để key không lọt sang trang khác

    provider = str(data.get("provider") or "")
    key = str(data.get("key") or "").strip()
    if not key and provider in KEY_NAMES:
        key = (dotenv_values(ENV_FILE).get(KEY_NAMES[provider]) if ENV_FILE.exists() else "") or ""
    if not key and provider in KEY_NAMES and provider not in KEY_OPTIONAL:
        raise ValueError("Nhập API key trước để lấy danh sách model.")
    base_url = clean_base(data.get("base_url")) if provider in BASE_URL_PROVIDERS else ""
    try:
        with urlopen_keyed(model_request(provider, key, base_url), 20) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            more = " OmniRoute đang bật yêu cầu key: tạo key ở trang Endpoints rồi dán vào." if provider == "omniroute" and not key else ""
            raise ValueError(f"Key bị từ chối ({e.code}). Kiểm tra lại key hoặc tài khoản.{more}") from None
        try:
            err = json.loads(e.read()).get("error") or {}
            detail = err.get("message") if isinstance(err, dict) else str(err)
        except (ValueError, AttributeError, OSError):
            detail = ""
        raise ValueError(f"Nhà cung cấp trả lỗi {e.code}. {str(detail or '')[:200]}".strip()) from None
    except (OSError, ValueError) as e:
        hint = {"ollama": " Ollama đã bật chưa?", "omniroute": " OmniRoute đã chạy chưa, địa chỉ có đúng không?"}.get(provider, "")
        raise ValueError(f"Không lấy được danh sách model: {e}.{hint}") from None
    if provider == "google":
        items = body.get("models") or []
        ids = [m["name"].removeprefix("models/") for m in items if "generateContent" in m.get("supportedGenerationMethods", [])]
    else:
        ids = [m.get("id") for m in body.get("data") or [] if isinstance(m, dict) and m.get("id")]
    ids = sorted({i for i in ids if not SKIP_MODEL.search(i)})
    if provider == "openrouter":  # model miễn phí lên đầu
        ids.sort(key=lambda i: not i.endswith(":free"))
    if provider == "omniroute":
        return omniroute_split(ids, key, base_url)
    return {"models": ids}


def omniroute_combos(key: str, base_url: str) -> list[str] | None:
    """Tên các combo đã lưu trong OmniRoute (GET /api/combos). Key thường không có quyền thì trả None."""
    from browser_use.utils import urlopen_keyed

    env = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    base = base_url or (env.get("OMNIROUTE_BASE_URL") or "").strip() or OPENAI_COMPATIBLE["omniroute"][0]
    root = re.sub(r"/v\d+/?$", "", base.rstrip("/"))
    req = urllib.request.Request(f"{root}/api/combos", headers={"Authorization": f"Bearer {key or 'none'}"})
    try:
        with urlopen_keyed(req, 10) as r:
            body = json.load(r)
    except (OSError, ValueError):
        return None
    items = body if isinstance(body, list) else next((body[k] for k in ("combos", "data", "items")
                                                     if isinstance(body, dict) and isinstance(body.get(k), list)), None)  # fmt: skip
    if items is None:
        return None
    names = []
    for c in items:
        if isinstance(c, str):
            names.append(c)
        elif isinstance(c, dict) and (c.get("name") or c.get("id")):
            if c.get("enabled") is False or c.get("isActive") is False or c.get("active") is False:
                continue  # combo đang tắt
            names.append(str(c.get("name") or c.get("id")))
    return names


def omniroute_split(ids: list[str], key: str, base_url: str) -> dict:
    """Combo của người dùng lên đầu. Lấy từ /api/combos; không được thì đoán: model có dạng nhà-cung-cấp/model,
    combo là tên trơn không có dấu /."""
    combos = omniroute_combos(key, base_url)
    sure = combos is not None
    if combos is None:
        combos = [i for i in ids if "/" not in i and i != "auto"]
    combos = sorted(dict.fromkeys(combos), key=str.lower)
    rest = [i for i in ids if i not in combos]
    return {"models": combos + rest, "combos": combos, "combos_sure": sure}


# ------------------------------------------------------------------ CÁC VIỆC
class Job:
    def __init__(self, id: str, categories: list[str], limit: int, fields: list[str], delay: int, status: str = "cho"):
        self.id, self.categories, self.limit, self.fields, self.delay = id, categories, limit, fields, delay
        self.status, self.message, self.log = status, "", []
        self.started: float | None = None  # giờ bắt đầu và kết thúc cào (giây kể từ 1970)
        self.finished: float | None = None
        self.proc: subprocess.Popen | None = None

    @property
    def dir(self) -> Path:
        return RUNS / self.id

    @property
    def excel(self) -> Path:
        return EXCEL / f"tiktok_shop_us_{self.id}.xlsx"

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        keep = ("id", "categories", "limit", "fields", "delay", "status", "message", "started", "finished")
        data = {k: getattr(self, k) for k in keep}
        (self.dir / "job.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def command(self, *extra: str) -> list[str]:
        return [
            sys.executable, "-u", str(SCRAPER), f"--run-name={self.id}", f"--limit={self.limit}",
            f"--fields={','.join(self.fields)}", f"--delay={self.delay}",
            *(f"--category={c}" for c in self.categories), *extra,
        ]  # fmt: skip

    def products(self) -> list[dict]:
        try:
            return load_products(self.dir / "products.json")
        except (OSError, ValueError):
            return []

    def view(self) -> dict:
        rows = self.products()
        return {
            "id": self.id, "categories": self.categories, "limit": self.limit, "fields": self.fields,
            "status": self.status, "message": self.message, "log": self.log[-200:],
            "started": self.started, "finished": self.finished,
            "done": len(rows), "total": self.limit * len(self.categories),
            "excel": self.excel.name if self.excel.exists() else None,
            "preview": [{"title": p["title"], "sold": p["sold_n"], "url": p["url"]} for p in rows[:5]],
        }  # fmt: skip


jobs: dict[str, Job] = {}
wake = threading.Event()


def load_history() -> None:
    for path in sorted(RUNS.glob("*/job.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            job = Job(*(data[k] for k in ("id", "categories", "limit", "fields", "delay", "status")))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        job.message = data.get("message", "")
        job.started, job.finished = data.get("started"), data.get("finished")
        if job.status in ACTIVE:
            job.status, job.message = "loi", "Giao diện đã tắt khi việc này chưa xong."
            if job.started and not job.finished:
                job.finished = path.stat().st_mtime  # lần cuối việc này được ghi lại
        jobs[job.id] = job


def add_job(data: dict) -> Job:
    categories = list(dict.fromkeys(" ".join(str(c).split()) for c in data.get("categories") or [] if str(c).strip()))
    if not 1 <= len(categories) <= 10 or any(len(c) > 80 for c in categories):
        raise ValueError("Chọn từ 1 đến 10 danh mục.")
    try:
        limit, delay = int(data.get("limit")), int(data.get("delay") or 5)
    except (TypeError, ValueError):
        raise ValueError("Số lượng phải là số.") from None
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"Số lượng phải từ 1 đến {MAX_LIMIT}.")
    if not 3 <= delay <= 60:
        raise ValueError("Thời gian nghỉ phải từ 3 đến 60 giây.")
    fields = [f for f in FIELDS if f in (data.get("fields") or [])]
    if not fields:
        raise ValueError("Chọn ít nhất một thông tin cần lấy.")
    if not read_settings()["ready"]:
        raise ValueError("Chưa cài đặt xong proxy hoặc API key.")
    with lock:
        stamp = id = datetime.now().strftime("%Y%m%d_%H%M%S")
        n = 1
        while id in jobs or (RUNS / id).exists():
            n += 1
            id = f"{stamp}_{n}"
        job = jobs[id] = Job(id, categories, limit, fields, delay)
        job.save()
    wake.set()
    return job


def child_options() -> dict:
    env = {**BASE_ENV, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    return {
        "cwd": HERE, "env": env, "text": True, "encoding": "utf-8", "errors": "replace",
        "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT,
    }  # fmt: skip


def own_lines(log: list[str]) -> list[str]:
    """Các dòng do script in ra, bỏ log kỹ thuật của browser-use."""
    return [x for x in log if x.strip() and not re.match(r"(INFO|DEBUG|WARNING|ERROR)\b|\s", x)]


def run_job(job: Job) -> None:
    with lock:
        if job.status != "cho":
            return
        job.status, job.started = "chay", time.time()
        job.save()
        group = {} if os.name == "nt" else {"start_new_session": True}
        job.proc = subprocess.Popen(job.command(), stdin=subprocess.PIPE, **group, **child_options())
    for line in job.proc.stdout:
        line = line.rstrip()
        job.log = [*job.log[-999:], line]
        if ASK in line:
            with lock:
                if job.status == "chay":
                    job.status, job.message = "can_ban", line.partition(ASK)[2].strip()
    job.proc.wait()
    with lock:
        stopped = job.status == "dang_dung"
    if not job.excel.exists() and job.products():  # bị tắt ngang trước khi kịp xuất
        subprocess.run(job.command("--export-run"), **child_options())
    with lock:
        if stopped:
            job.status = "da_dung"
            job.message = "Đã dừng theo yêu cầu."
        elif job.excel.exists():
            job.status, job.message = "xong", ""
        else:
            job.status, job.message = "loi", "\n".join(own_lines(job.log)[-4:]) or "Script dừng mà không báo lý do."
        job.finished = time.time()
        job.save()


def worker() -> None:
    while True:
        job = next((j for j in list(jobs.values()) if j.status == "cho"), None)
        if job is None:
            wake.wait()
            wake.clear()
            continue
        try:
            run_job(job)
        except Exception as e:
            with lock:
                job.status, job.message = "loi", f"Không chạy được: {e}"
                job.finished = job.finished or time.time()
                job.save()


def answer(job: Job, text: str) -> None:
    try:
        job.proc.stdin.write(text + "\n")
        job.proc.stdin.flush()
    except (OSError, ValueError):
        pass


def continue_job(job: Job) -> None:
    with lock:
        if job.status == "can_ban":
            job.status, job.message = "chay", ""
            answer(job, "")


def stop_job(job: Job) -> None:
    with lock:
        if job.status == "cho":
            job.status, job.message = "da_dung", "Đã hủy trước khi chạy."
            job.save()
        elif job.status in ("chay", "can_ban"):
            waiting, job.status, job.message = job.status == "can_ban", "dang_dung", "Đang dừng và xuất phần đã lấy…"
            if waiting:
                answer(job, "q")
            (job.dir / "STOP").touch()
            threading.Thread(target=force_stop, args=(job.proc,), daemon=True).start()


def force_stop(proc: subprocess.Popen) -> None:
    try:
        proc.wait(45)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            os.killpg(proc.pid, signal.SIGKILL)


# ------------------------------------------------------------------ DỮ LIỆU ĐÃ CÀO + CẤU TRÚC
def week_of(f: Path) -> str:
    """Tuần của file dữ liệu: theo tên file (..._2026_W51.xlsx hoặc ..._20261219_...), không có thì theo ngày sửa file."""
    if m := re.search(r"_(\d{4})_W(\d\d)\.xlsx$", f.name):
        return f"{m[1]}-W{m[2]}"
    try:
        day = datetime.strptime(re.search(r"_(\d{8})_\d{6}\.xlsx$", f.name)[1], "%Y%m%d")
    except (TypeError, ValueError):
        day = datetime.fromtimestamp(f.stat().st_mtime)
    y, w, _ = day.isocalendar()
    return f"{y}-W{w:02d}"


def data_files(week: str = "") -> list[Path]:
    files = sorted(EXCEL.glob("tiktok_shop_us_*.xlsx"))
    return [f for f in files if not week or week_of(f) == week]




def keep_weeks() -> int:
    """Số tuần dữ liệu giữ lại (0 = không tự dọn). Lưu trong .env: DATA_KEEP_WEEKS."""
    raw = (dotenv_values(ENV_FILE).get("DATA_KEEP_WEEKS") if ENV_FILE.exists() else None) or "4"
    return int(raw) if raw.isdigit() else 4


def archive_old() -> list[str]:
    """Chuyển dữ liệu cũ hơn N tuần vào luu_tru/<tuần>/ (không xóa hẳn), để prompt không học dữ liệu đã cũ."""
    weeks = keep_weeks()
    if weeks <= 0:
        return []
    monday = datetime.now() - timedelta(days=datetime.now().weekday() + 7 * (weeks - 1))
    cutoff = "{}-W{:02d}".format(*monday.isocalendar()[:2])  # tuần cũ nhất còn giữ

    def file_week(f: Path) -> str:
        if f.suffix == ".xlsx":
            return week_of(f)
        if f.parent.name == "tuan":
            return f.stem
        y, w, _ = datetime.fromtimestamp(f.stat().st_mtime).isocalendar()
        return f"{y}-W{w:02d}"

    snaps = sorted(TUAN.glob("*-W*.json"))
    candidates = [*data_files(), *APIFY.glob("*.json"), *snaps[:-2]]  # luôn giữ 2 ảnh chụp tuần mới nhất để so sánh
    moved = []
    for f in candidates:
        week = file_week(f)
        if week < cutoff:
            dest = ARCHIVE / week / f.parent.name / f.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(dest))
            moved.append(f.name)
    return moved


def save_keep_weeks(data: dict) -> dict:
    weeks = int(data.get("weeks") or 0)
    if weeks not in (0, 1, 2, 3, 4, 6, 8, 12):
        raise ValueError("Số tuần không hợp lệ.")
    write_env({"DATA_KEEP_WEEKS": str(weeks)})
    return {"weeks": weeks, "moved": archive_old()}


def scraped_items(week: str = "") -> list[dict]:
    from phan_tich_title import load_titles  # nạp khi cần: thư viện AI nặng

    return load_titles(data_files(week))


def samples(week: str = "") -> dict:
    moved = archive_old()
    weeks = sorted({week_of(f) for f in data_files()}, reverse=True)
    if week == "latest":
        week = weeks[0] if weeks else ""
    import cau_truc  # loại hàng do AI chia ở bước 2 (chưa chia thì tạm đoán)

    items, known = scraped_items(week), cau_truc.ai_type_map()
    price = lambda v: float(m[0]) if (m := re.search(r"\d+(?:\.\d+)?", (v or "").replace(",", ""))) else None  # noqa: E731
    rows = [{"key": x["key"], "title": x["title"], "sold": x["sold"], "price": x["price"], "category": x["category"],
             "type": cau_truc.type_of(x["title"], known), "ai_type": cau_truc.norm(x["title"]) in known,
             "price_num": price(x["price"]),
             "url": x["url"] if x["url"].startswith("https://") else "", "chars": x["chars"], "issues": x["issues"],
             "description": x["description"][:1500], "desc_chars": len(x["description"])} for x in items]  # fmt: skip
    return {"items": rows, "files": len(data_files(week)), "week": week, "weeks": weeks, "keep_weeks": keep_weeks(),
            "moved": moved}  # fmt: skip


def resolve_week(week: str) -> str:
    weeks = sorted({week_of(f) for f in data_files()}, reverse=True)
    return weeks[0] if week in ("", "latest") and weeks else week


def structure_view(week: str) -> dict:
    """Cấu trúc đã lưu (mới nhất), từ khóa hot và hashtag của tuần đang chọn."""
    import cau_truc

    week = resolve_week(week)
    items = scraped_items(week)
    saved = cau_truc.latest()
    tags = cau_truc.hashtags(items, week)
    hfile = cau_truc.hashtag_file(week)
    if saved and saved["week"] == week and hfile.exists() and hfile.stat().st_mtime > (STRUCT / saved["file"]).stat().st_mtime:
        cau_truc.attach_hashtags(tags)  # vừa lấy hashtag sau khi lưu cấu trúc
        saved = cau_truc.latest()
    prompt = (STRUCT / f"prompt_cau_truc_{saved['week'].replace('-', '_')}.md") if saved else None
    return {"week": week, "saved": saved, "prompt_file": prompt.name if prompt and prompt.exists() else None,
            "prompt": prompt.read_text(encoding="utf-8") if prompt and prompt.exists() else "",
            "hot": cau_truc.hot_keywords(items, week), "hashtags": tags}  # fmt: skip


def classify_titles(items: list[dict]) -> int:
    """AI chia loại hàng cho các title chưa chia (kết quả được nhớ). Trả số title vừa chia."""
    import cau_truc

    known = cau_truc.ai_type_map()
    todo = list(dict.fromkeys(x["title"] for x in items if cau_truc.norm(x["title"]) not in known))
    if todo:
        got = run_ai_script("hoc_cau_truc.py", {"mode": "classify", "titles": todo, "types": cau_truc.TYPE_EN},
                            "AI không chia được loại hàng", timeout=600)  # fmt: skip
        cau_truc.save_ai_types(dict(zip(todo, got["types"])))
    return len(todo)


def classify_week(data: dict) -> dict:
    """Bước 1: AI chia loại hàng cho dữ liệu của tuần đang chọn ("" = tất cả các tuần)."""
    import cau_truc
    from collections import Counter

    week = str(data.get("week") or "")
    items = scraped_items(resolve_week(week) if week == "latest" else week)
    if not items:
        raise ValueError("Chưa có dữ liệu để chia loại hàng. Lấy dữ liệu ở bước 1 trước.")
    new = classify_titles(items)
    known = cau_truc.ai_type_map()
    return {"new": new, "total": len(items), "types": Counter(cau_truc.type_of(x["title"], known) for x in items)}


def save_structure(data: dict) -> dict:
    """AI học cấu trúc từ title sản phẩm đã chọn (không chọn = cả tuần) rồi lưu cau_truc_<tuần>.json + prompt_cau_truc_<tuần>.md."""
    import cau_truc

    week = resolve_week(str(data.get("week") or ""))
    items = scraped_items(week)
    if not items:
        raise ValueError("Tuần này chưa có dữ liệu. Sang bước 1 để lấy dữ liệu.")
    keys = set(data.get("keys") or [])
    picked = [x for x in items if x["key"] in keys] if keys else items
    if keys and len(picked) < len(keys):
        raise ValueError(f"{len(keys) - len(picked)}/{len(keys)} sản phẩm đã chọn không còn trong dữ liệu. "
                         "Bấm Tải lại dữ liệu rồi chọn lại.")  # fmt: skip
    if len(picked) < 4:
        raise ValueError("Cần ít nhất 4 sản phẩm để học cấu trúc.")
    classify_titles(items)  # thường đã chia ở bước 1; còn title mới thì chia nốt
    struct = cau_truc.learn(picked, week, bool(keys))  # code gom theo loại AI chia và đếm số liệu
    groups = cau_truc.ai_groups(picked, struct)
    todo, reused = cau_truc.reuse_ai(groups)  # loại hàng không đổi so với lần học trước: dùng lại, không gọi AI
    ai = run_ai_script("hoc_cau_truc.py", {"groups": todo}, "AI không học được cấu trúc", timeout=600) if todo else {}
    ai = {**ai, "types": [*ai.get("types", []), *reused]}  # mỗi loại hàng 1 lượt AI, chạy cùng lúc
    cau_truc.save(cau_truc.apply_ai(struct, ai, picked, groups), cau_truc.hot_keywords(items, week),
                  cau_truc.hashtags(items, week))  # fmt: skip
    return {**structure_view(week), "ai_failed": ai.get("failed", []), "ai_errors": ai.get("errors", []),
            "ai_seconds": ai.get("seconds"), "ai_reused": len(reused), "ai_learned": len(todo)}  # fmt: skip


def shape(data: dict) -> dict:
    """Cấu trúc hiện tại của một title so với cấu trúc tuần đã lưu (không gọi AI)."""
    import cau_truc
    from phan_tich_title import check_title, friendly
    struct = cau_truc.latest()
    if not struct:
        return {"saved": False}
    title = str(data.get("title") or "")[:600]
    known = cau_truc.ai_type_map()
    ptype = str(data.get("type") or "") or (cau_truc.type_of(title, known) if title.strip() else "")
    found, used = cau_truc.for_type(struct, ptype)
    target = [p["slot"] for p in found["parts"] if p["main"]] if found else []
    tags = cau_truc.tag(title, set(struct.get("brands") or [])) if title.strip() else []
    order = cau_truc.order_of(tags)
    return {"saved": True, "week": struct["week"], "file": struct["file"], "type": used, "detected": ptype,
            "detected_by": "AI" if cau_truc.norm(title) in known else "đoán",
            "types": [[k, v["count"]] for k, v in struct["types"].items()], "shape": found, "tags": tags,
            "missing": [x for x in target if x not in order], "ordered": cau_truc.in_order(order, target),
            "brand": "Thương hiệu" in order, "chars": len(title.strip()),
            "issues": [friendly(i) for i in check_title(title) if not i.startswith(("Quá dài", "Quá ngắn"))] if title.strip() else [], "hot": [r for r in struct.get("hot", [])
            if r["type"] == used or used == "Tất cả loại hàng"][:10]}  # fmt: skip


def start_hashtags(data: dict) -> dict:
    import cau_truc

    cau_truc.start_hashtags(apify_token(), resolve_week(str(data.get("week") or "")))
    return {"ok": True}


def hashtag_state() -> dict:
    mod = sys.modules.get("cau_truc")  # chưa nạp thì chưa chạy lần nào
    return dict(mod.tag_state) if mod else {}


def run_ai_script(script: str, ask: dict, fail: str, timeout: int = 240) -> dict:
    """Chạy script viết/sửa title bằng AI ở tiến trình riêng: gửi JSON qua stdin, đọc dòng RESULT_JSON."""
    try:
        p = subprocess.run([sys.executable, "-u", str(HERE / script)], input=json.dumps(ask), timeout=timeout,
                           **child_options())  # fmt: skip
    except subprocess.TimeoutExpired:
        raise ValueError(f"AI trả lời quá {timeout // 60} phút nên đã dừng. Thử lại sau.") from None
    line = next((x for x in reversed(p.stdout.splitlines()) if x.startswith("RESULT_JSON:")), None)
    if not line:
        raise ValueError(fail + ":\n" + "\n".join(own_lines(p.stdout.splitlines())[-4:]))
    out = json.loads(line.removeprefix("RESULT_JSON:"))
    if "error" in out:
        raise ValueError(out["error"])
    return out


def write_title(data: dict) -> dict:
    """Cải tạo title: AI viết theo prompt cấu trúc tuần (viet_title.py)."""
    import cau_truc

    struct = cau_truc.latest()
    if not struct:  # chưa lưu cấu trúc lần nào: học từ cả tuần mới nhất rồi lưu luôn
        save_structure({"week": "latest"})
        struct = cau_truc.latest()
    ask = {k: data.get(k) for k in ("original", "product", "type", "avoid")}
    ask["structure_file"] = struct["file"]
    return run_ai_script("viet_title.py", ask, "Không viết được title")


def kbt_title(data: dict) -> dict:
    """Sửa theo KBT: AI sửa theo prompt/mau/prompt_kbt.md (sua_kbt.py)."""
    ask = {k: data.get(k) for k in ("original", "product", "description", "avoid")}
    return run_ai_script("sua_kbt.py", ask, "Không sửa được title")


def policy_fix(data: dict) -> dict:
    """Sửa theo luật TikTok: AI sửa theo prompt/mau/prompt_luat_tiktok.md (sua_luat.py)."""
    return run_ai_script("sua_luat.py", {"title": data.get("title")}, "Không sửa được title")


def check_proxy() -> dict:
    p = subprocess.run([sys.executable, "-u", str(SCRAPER), "--check-proxy"], timeout=90, **child_options())
    return {"ok": p.returncode == 0, "message": "\n".join(own_lines(p.stdout.splitlines())[-3:])}


# ------------------------------------------------------------------ MÁY CHỦ
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def reply(self, code: int, body: bytes, kind: str, **headers: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def json(self, data: object, code: int = 200) -> None:
        self.reply(code, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def allowed(self) -> bool:
        """Chặn trang web khác trong trình duyệt gọi vào giao diện này."""
        hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or urlsplit(origin).netloc in hosts)

    def do_GET(self) -> None:
        if not self.allowed():
            return self.json({"error": "Không được phép"}, 403)
        path, query = urlsplit(self.path).path, urlsplit(self.path).query
        if path == "/":
            return self.reply(200, (HERE / "giao_dien.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/options":
            fields = [{"id": f, "label": v[0]} for f, v in FIELDS.items()]
            return self.json({"fields": fields, "default": DEFAULT_FIELDS.split(","), "max": MAX_LIMIT})
        if path == "/api/state":
            return self.json({"settings": read_settings(), "jobs": [j.view() for j in reversed(list(jobs.values()))],
                              "hashtag": hashtag_state(), "apify": apify_ui.view()})  # fmt: skip
        if path == "/api/structure":
            week = (re.search(r"(?:^|&)week=(latest|\d{4}-W\d\d)", query) or [None, ""])[1]
            return self.json(structure_view(week))
        if path == "/api/samples":
            week = (re.search(r"(?:^|&)week=(latest|\d{4}-W\d\d)", query) or [None, ""])[1]
            return self.json(samples(week))
        if m := re.fullmatch(r"/file/(prompt_cau_truc_[0-9]{4}_W[0-9]{2}\.md|prompt_tuan_[0-9]{4}_W[0-9]{2}[\w-]*\.md)", path):
            f = (STRUCT if m[1].startswith("prompt_cau_truc_") else PROMPT_TUAN) / m[1]
            if f.exists():
                download = {"Content_Disposition": f'attachment; filename="{m[1]}"'} if "dl" in query else {}
                return self.reply(200, f.read_bytes(), "text/plain; charset=utf-8", **download)
        if m := re.fullmatch(r"/file/((?:tiktok_shop_us|tiktok_shop_us_apify|phan_tich_title)_[0-9_W]+\.xlsx)", path):
            f = (REPORTS if m[1].startswith("phan_tich_title_") else EXCEL) / m[1]
            if f.exists():
                kind = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                return self.reply(200, f.read_bytes(), kind, Content_Disposition=f'attachment; filename="{m[1]}"')
        self.json({"error": "Không tìm thấy"}, 404)

    def do_POST(self) -> None:
        if not self.allowed() or self.headers.get("Content-Type") != "application/json":
            return self.json({"error": "Không được phép"}, 403)
        try:
            data = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 100_000)) or b"{}")
            if self.path == "/api/settings":
                save_settings(data)
                return self.json({"ok": True})
            if self.path == "/api/models":
                return self.json(list_models(data))
            if self.path == "/api/structure":
                return self.json(save_structure(data))
            if self.path == "/api/classify":
                return self.json(classify_week(data))
            if self.path == "/api/shape":
                return self.json(shape(data))
            if self.path == "/api/hashtags":
                return self.json(start_hashtags(data))
            if self.path == "/api/check-proxy":
                return self.json(check_proxy())
            if self.path == "/api/write-title":
                return self.json(write_title(data))
            if self.path == "/api/kbt-title":
                return self.json(kbt_title(data))
            if self.path == "/api/policy-fix":
                return self.json(policy_fix(data))
            if self.path == "/api/keep-weeks":
                return self.json(save_keep_weeks(data))
            if self.path == "/api/ai-check":
                return self.json(run_ai_script("kiem_tra_ai.py", {}, "Không gọi được AI"))
            if self.path == "/api/apify-check":
                return self.json(apify_check(data))
            if self.path == "/api/apify-token":
                return self.json(save_apify_token(data))
            if self.path == "/api/apify":
                apify_ui.start(data, apify_token())
                return self.json({"ok": True})
            if self.path == "/api/apify/cancel":
                apify_ui.cancel(apify_token())
                return self.json({"ok": True})
            if self.path == "/api/jobs":
                return self.json({"id": add_job(data).id})
            if (m := re.fullmatch(r"/api/jobs/([0-9_]+)/(stop|continue)", self.path)) and m[1] in jobs:
                (stop_job if m[2] == "stop" else continue_job)(jobs[m[1]])
                return self.json({"ok": True})
            self.json({"error": "Không tìm thấy"}, 404)
        except ValueError as e:
            self.json({"error": str(e)}, 400)
        except Exception as e:
            self.json({"error": f"Lỗi: {e}"}, 500)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    url = f"http://127.0.0.1:{PORT}"
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"Giao diện có vẻ đang mở sẵn tại {url}")
        webbrowser.open(url)
        return
    load_history()
    if moved := archive_old():
        print(f"Đã chuyển {len(moved)} file dữ liệu cũ vào {ARCHIVE.name}/")
    threading.Thread(target=worker, daemon=True).start()
    print(f"Giao diện đang chạy tại {url}\nGiữ cửa sổ này mở. Nhấn Ctrl+C để tắt.")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        running = [j for j in jobs.values() if j.proc and j.proc.poll() is None]
        for job in running:
            print("Đang dừng việc đang chạy…")
            stop_job(job)
            force_stop(job.proc)
        time.sleep(1 if running else 0)


if __name__ == "__main__":
    main()
