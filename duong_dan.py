"""Nơi để file của dự án. Mọi file code khác lấy đường dẫn từ đây.

du_lieu/   dữ liệu: Excel đã cào, dữ liệu gốc Apify, ảnh chụp tuần, nhật ký chạy, lưu trữ
prompt/    prompt và cấu trúc title
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent

DATA = HERE / "du_lieu"
EXCEL = DATA / "excel"  # tiktok_shop_us_*.xlsx: dữ liệu đã cào (Browser Use và Apify)
APIFY = DATA / "apify"  # dữ liệu gốc tải từ Apify (JSON), hashtag_<tuần>.json
TUAN = DATA / "tuan"  # ảnh chụp từng tuần <tuần>.json để so sánh tăng trưởng
RUNS = DATA / "runs"  # nhật ký từng lần chạy Browser Use
ARCHIVE = DATA / "luu_tru"  # dữ liệu cũ tự chuyển vào đây
REPORTS = DATA / "bao_cao_cu"  # báo cáo phân tích title (Excel) bản cũ

PROMPT = HERE / "prompt"
STRUCT = PROMPT / "cau_truc"  # cau_truc_<tuần>.json + prompt_cau_truc_<tuần>.md
PROMPT_TUAN = PROMPT / "tuan"  # prompt_tuan_<tuần>*.md, prompt_viet_lai_title_<tuần>.md
TEMPLATES = PROMPT / "mau"  # prompt mẫu gốc (mau_prompt_viet_lai_title.md)

for _d in (EXCEL, APIFY, TUAN, RUNS, STRUCT, PROMPT_TUAN, TEMPLATES):
    _d.mkdir(parents=True, exist_ok=True)
