"""AI chia loại hàng và học cấu trúc title.

- mode "classify": gửi prompt/mau/prompt_phan_loai.md + danh sách title, AI xếp mỗi title vào một loại hàng.
- mặc định: AI học cấu trúc title: gửi prompt (prompt/mau/prompt_hoc_cau_truc.md) + title bán chạy của từng loại hàng cho AI.

AI trả về cấu trúc từng loại hàng (thứ tự phần, phần chính/tùy chọn, ví dụ, độ dài, quy luật). Code chỉ đọc JSON AI trả.
Giao diện gọi script này: JSON vào stdin {"groups": {tên loại: {"en": ..., "titles": [{"title", "sold"}]}}},
kết quả in trên dòng RESULT_JSON:.
"""

from __future__ import annotations

import json
import os
import re
import sys

from duong_dan import TEMPLATES
from phan_tich_title import make_llm
from viet_title import main_errors

PROMPT_FILE = TEMPLATES / "prompt_hoc_cau_truc.md"
TYPE_PROMPT = TEMPLATES / "prompt_phan_loai.md"
BATCH = 150  # số title mỗi lượt AI phân loại
PARALLEL = 8  # học mọi loại hàng cùng lúc: tổng thời gian ≈ 1 lượt AI chậm nhất
# Yêu cầu model suy luận (Kimi, DeepSeek R1, o-series…) bớt "suy nghĩ": phần nghĩ chiếm ~90% thời gian.
# Model/cổng nào không nhận các tham số này thì tự gọi lại không kèm. Đặt AI_LESS_THINKING=0 trong .env để tắt.
LESS_THINKING = {"openai_reasoning_effort": "low",
                 "extra_body": {"thinking": {"type": "disabled"}, "enable_thinking": False}}  # fmt: skip
_plain_only = False  # đã biết model không nhận tham số bớt suy nghĩ
CALL_LIMIT = 300  # giây tối đa cho 1 loại hàng; loại nào quá thì giữ cấu trúc code đếm
TOTAL_LIMIT = 540  # giây tối đa cho cả lần học (giao diện chờ 10 phút)


def ask(system: str, message: str) -> str:
    from browser_use.llm import resolve_model
    from pydantic_ai import Agent

    model_name = os.environ.get("LLM_MODEL", "").strip()
    if not model_name:
        raise ValueError("Chưa chọn model AI. Vào Cài đặt kết nối để chọn.")
    model, settings = resolve_model(make_llm(model_name))
    global _plain_only
    base = {**(settings or {}), "timeout": CALL_LIMIT}  # 1 lượt AI treo quá lâu thì bỏ, không chờ mãi
    if not _plain_only and os.environ.get("AI_LESS_THINKING", "1") != "0":
        try:
            return str(Agent(model, instructions=system, model_settings={**base, **LESS_THINKING}).run_sync(message).output)
        except Exception as e:  # noqa: BLE001 - tham số lạ bị từ chối (400/422) thì gọi lại kiểu thường
            if not re.search(r"\b(400|422)\b|unsupported|unknown|unrecognized|extra|not allowed|invalid", str(e), re.I):
                raise
            _plain_only = True
    return str(Agent(model, instructions=system, model_settings=base).run_sync(message).output)


def parse_json(text: str) -> dict | None:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    try:
        out = json.loads(text[start : end + 1]) if start >= 0 else None
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


def classify(data: dict) -> dict:
    """AI xếp từng title vào một loại hàng (theo danh sách loại cho sẵn). Trả {"types": [tên loại theo thứ tự title]}."""
    titles, types = [str(t) for t in data.get("titles") or []], dict(data.get("types") or {})
    if not titles or not types:
        raise ValueError("Không có title nào để AI phân loại.")
    letters = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", types))
    other = next((k for k, v in letters.items() if str(types[v]).lower() == "other"), None)
    head = "Product types:\n" + "\n".join(f"{k} = {types[v]}" for k, v in letters.items())
    system, out = TYPE_PROMPT.read_text(encoding="utf-8"), []
    for i in range(0, len(titles), BATCH):
        batch = titles[i : i + BATCH]
        got = parse_json(ask(system, head + "\n\nTitles:\n" + "\n".join(f"{n}. {t}" for n, t in enumerate(batch, 1))))
        if got is None:
            raise ValueError("AI trả về sai định dạng khi chia loại hàng. Bấm lại hoặc đổi model mạnh hơn.")
        for n in range(1, len(batch) + 1):
            letter = str(got.get(str(n), "")).strip().strip('"').upper()[:1]
            out.append(letters.get(letter) or letters.get(other or "", ""))
    return {"types": out}


def parse(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    try:
        out = json.loads(text[start : end + 1]) if start >= 0 else None
    except ValueError:
        out = None
    if not isinstance(out, dict) or not isinstance(out.get("types"), list):
        raise ValueError("AI trả về sai định dạng (không phải JSON cấu trúc). Bấm lại hoặc đổi model mạnh hơn.")
    return out


def learn_one(system: str, name: str, g: dict) -> dict:
    """AI học cấu trúc của MỘT loại hàng (yêu cầu nhỏ, trả lời ngắn nên nhanh)."""
    lines = [f"{x['sold'] if x.get('sold') is not None else '?'} sold | {str(x['title'])[:170]}" for x in g["titles"]]
    block = (f'<group name="{name}" product_type="{g.get("en", name)}" titles="{len(lines)}">\n'
             + "\n".join(lines) + "\n</group>")  # fmt: skip
    found = [t for t in parse(ask(system, block))["types"] if isinstance(t, dict)]
    if not found:
        raise ValueError("AI không trả về cấu trúc")
    return {**found[0], "type": name}


def learn(data: dict) -> dict:
    """Mỗi loại hàng là một lượt AI riêng, chạy song song PARALLEL lượt. Loại nào lỗi/quá giờ thì báo lại, không hỏng cả lần."""
    import time
    from concurrent.futures import ThreadPoolExecutor, wait

    groups = data.get("groups") or {}
    if not groups:
        raise ValueError("Không có title nào để AI học.")
    system, started = PROMPT_FILE.read_text(encoding="utf-8"), time.monotonic()
    pool = ThreadPoolExecutor(PARALLEL)
    jobs = {pool.submit(learn_one, system, name, g): name for name, g in groups.items()}
    done, late = wait(jobs, timeout=TOTAL_LIMIT)
    pool.shutdown(wait=False, cancel_futures=True)
    types, failed, errors = [], [], []
    for f, name in jobs.items():
        if f in done and not f.exception():
            types.append(f.result())
        else:
            failed.append(name)
            errors.append(str(f.exception())[:200] if f in done else f"quá {TOTAL_LIMIT // 60} phút")
    if not types:
        raise ValueError("AI không học được loại hàng nào: " + (errors[0] if errors else "không rõ lỗi"))
    return {"types": types, "failed": failed, "errors": errors, "seconds": round(time.monotonic() - started)}


if __name__ == "__main__":
    main_errors(lambda d: classify(d) if d.get("mode") == "classify" else learn(d))
    sys.stdout.flush()
    os._exit(0)  # không chờ lượt AI còn treo (đã báo là quá giờ)
