# Lấy title + mô tả sản phẩm bán chạy trên TikTok Shop US

## Các thư mục

- `du_lieu/excel/`: file Excel dữ liệu đã cào (Browser Use và Apify). Tab 2 đọc từ đây.
- `du_lieu/apify/`: dữ liệu gốc tải từ Apify (JSON), hashtag xu hướng.
- `du_lieu/tuan/`: ảnh chụp từng tuần để so sánh tăng trưởng.
- `du_lieu/runs/`: nhật ký các lần chạy Browser Use.
- `du_lieu/luu_tru/`: dữ liệu cũ tự chuyển vào đây.
- `du_lieu/bao_cao_cu/`: báo cáo phân tích title (Excel) bản cũ.
- `prompt/cau_truc/`: cấu trúc tuần và prompt cấu trúc (bước 2).
- `prompt/tuan/`: prompt tuần và prompt viết lại title.
- `prompt/mau/`: prompt mẫu gốc.
- `prompt/cu/`: prompt listing bản cũ, không còn dùng.
- Thư mục gốc: code, `.env`, các file `.bat` và hướng dẫn này.

## Cách nhanh nhất: dùng giao diện

**Máy mới, chưa có file `.env`** (ví dụ nhận code từ người khác): không cần tạo tay. Mở giao diện, vào **Cài đặt kết nối**, điền proxy, chọn nhà cung cấp AI, dán API key, chọn model, bấm **Lưu cài đặt**; dán token Apify ở ô bên dưới nếu dùng Apify. App tự tạo `.env` và nhớ cho các lần sau. Các ô khác (danh mục, số lượng, bộ lọc Apify, bộ lọc tab 2, title đang sửa và các phương án ở tab 3) được trình duyệt tự nhớ. Key và mật khẩu chỉ nằm trong `.env`, không bao giờ gửi file này cho người khác.

Đã lưu rồi thì mỗi mục (Proxy, Model AI, Token Apify) hiện thành thẻ trạng thái với nút **Kiểm tra** và **Thay đổi**. Kiểm tra proxy và Apify không tốn tiền; kiểm tra AI gọi thử model một câu rất ngắn (1 lượt AI nhỏ).


1. Bấm đúp `Mo_giao_dien.bat`. Lần đầu sẽ tự cài các gói cần thiết, mất vài phút.
2. Trình duyệt mở trang `http://127.0.0.1:8765`. Giữ cửa sổ đen luôn mở khi đang dùng.
3. Điền proxy và API key ở **Cài đặt kết nối**, bấm **Kiểm tra proxy**.
4. Chọn danh mục, số lượng, thông tin cần lấy rồi bấm **Giao việc**. Nhiều việc sẽ chạy lần lượt.
5. Xong thì bấm **Tải Excel**.
   Có dữ liệu rồi thì ở cuối bước 1, khối **Chia loại hàng (AI)** bấm **AI chia loại hàng**: AI xếp từng title vào một loại hàng. **Phải chia xong mới sang được bước 2.** Bấm sang bước 2 khi còn title chưa chia thì app tự cho AI chia trước (màn chờ có đếm giây); AI lỗi thì ở lại bước 1 và báo lỗi.

   Mọi việc AI (chia loại, học cấu trúc, viết/sửa title, kiểm tra AI) đều có vòng quay + đếm giây trên nút, xong thì hiện thông báo ở góc phải dưới. Đang ở tab khác thì tiêu đề tab trình duyệt đổi thành "✓ Xong" hoặc "⚠ Lỗi". Cào xong (Browser Use hoặc Apify) cũng có thông báo.
6. Tab **2. Cấu trúc & từ khóa hot**: chọn tuần, bấm **AI học cấu trúc**. App gửi title bán chạy của từng loại hàng cho AI, AI rút ra cấu trúc title (tốn 1 lượt AI). App cũng hiện từ khóa hot của tuần. Xem chi tiết ở mục bên dưới.
7. Tab **3. Cải tạo title**: dán title, xem title đang có cấu trúc thế nào, bấm **Cải tạo title** để AI viết lại theo cấu trúc tuần và tự kiểm tra.

Phần dưới đây dành cho ai muốn chạy bằng dòng lệnh.

## Lấy dữ liệu bằng Apify ngay trên giao diện

Tab **1. Cào dữ liệu** có 2 cách: **Browser Use** (mở Chrome, lấy cả mô tả) và **Apify** (nhanh, không CAPTCHA, không có mô tả, tính phí Apify khoảng $0.002/sản phẩm).

1. Lần đầu: vào **Cài đặt kết nối > Token Apify**, dán token (Apify Console > Settings > API & Integrations), bấm **Lưu token Apify**.
2. Tab 1, chọn **Apify**:
   - **Theo danh mục**: dán link danh mục (ví dụ `https://shop.tiktok.com/us/c/womenswear-underwear/601152`).
   - **Theo từ khóa**: mỗi dòng một từ khóa, chọn sắp xếp (Bán chạy nhất…). Tối đa 199 sản phẩm mỗi từ khóa.
   - Số sản phẩm, chợ, **trần chi phí** (Apify dừng khi chạm trần và vẫn giữ dữ liệu đã lấy).
   - **Lọc sau khi tải về** (không tốn thêm tiền): đã bán tối thiểu, khoảng giá, bỏ shop lớn.
   - Tick **Tạo luôn prompt tuần** nếu muốn (nên dùng với danh mục, mỗi tuần một lần).
3. Bấm **Lấy dữ liệu Apify**. Khung Trạng thái hiện từng bước: gửi yêu cầu → Apify đang lấy (số sản phẩm, chi phí ước tính) → tải về → lọc và xuất Excel → **Hoàn tất**. Có nút **Hủy** khi đang chạy.
4. Xong: **Tải Excel** (`tiktok_shop_us_apify_<ngày giờ>.xlsx`), dữ liệu gốc lưu ở `du_lieu/apify/<mã lần chạy>.json`, tab 2 tự hiện sản phẩm mới.

## Chọn tuần dữ liệu và tự dọn dữ liệu cũ

- Tab 2 có ô **Tuần dữ liệu**: mặc định "Tuần mới nhất", prompt chỉ học từ dữ liệu của tuần đó. Có thể chọn tuần khác hoặc "Tất cả các tuần".
- Dữ liệu cũ hơn N tuần (mặc định 4) được **tự chuyển vào thư mục `du_lieu/luu_tru/<tuần>/`** khi mở giao diện và khi tải lại dữ liệu: file Excel đã cào, file JSON trong `du_lieu/apify/`, ảnh chụp tuần trong `du_lieu/tuan/` (luôn giữ 2 ảnh chụp mới nhất để so sánh tuần).
- Đổi số tuần ở dòng "Tự chuyển dữ liệu cũ… chỉ giữ … tuần" trong tab 2 (lưu vào `.env`, dòng `DATA_KEEP_WEEKS`). Chọn "Không tự dọn" để tắt.
- Tool không xóa hẳn file nào. Muốn lấy lại thì chép file từ `du_lieu/luu_tru/` về lại thư mục cũ của nó (`du_lieu/excel`, `du_lieu/apify`…); muốn giải phóng ổ đĩa thì tự xóa thư mục `du_lieu/luu_tru/`.

## Cấu trúc title và từ khóa hot (tab 2)

- **AI học cấu trúc**: code chia title theo loại hàng, rồi gửi tối đa 20 title bán chạy nhất mỗi loại (mỗi loại hàng là một lượt AI riêng, tất cả chạy cùng lúc; app yêu cầu AI bớt "suy nghĩ" để nhanh hơn, model nào không nhận thì tự gọi kiểu thường; loại hàng có title bán chạy không đổi so với lần học trước thì dùng lại kết quả cũ, không gọi AI; loại nào AI lỗi hoặc quá 5 phút thì tạm giữ cấu trúc code đếm và app báo để bấm lại) (kèm số đã bán) cho AI cùng prompt `prompt/mau/prompt_hoc_cau_truc.md` (sửa file này để đổi cách AI học). AI trả về cho từng loại hàng: các phần (Đối tượng, Phong cách, Màu/họa tiết, Chất liệu, Kiểu dáng, Loại hàng, Chi tiết, Cảm giác, Dịp/mùa) theo thứ tự, phần chính hay tùy chọn, ví dụ từ, độ dài nên viết, quy luật hàng bán chạy và 1 title mẫu. Ô đậm là phần chính, ô nét đứt là phần tùy chọn. Số % dưới mỗi phần là code đếm, chỉ để tham khảo.
- **Chia loại hàng do AI, làm ở bước 1** (xem trên). Lúc học cấu trúc, nếu còn title mới chưa chia thì app cho AI chia nốt. Cách chia: app gửi các title chưa chia của tuần cho AI cùng prompt `prompt/mau/prompt_phan_loai.md`, AI xếp mỗi title vào một loại (Áo, Váy, Quần, Đồ lót, Đồ ngủ, Set, Khác). Kết quả được nhớ trong `prompt/cau_truc/loai_hang_ai.json` nên lần sau chỉ hỏi AI các title mới. Title chưa qua AI thì bảng ở bước 2 tạm đoán theo từ khóa cho tới lần bấm AI học cấu trúc tiếp theo.
- Loại hàng nào AI bỏ sót thì giữ cấu trúc code đếm và ghi "Học bằng: Code".
- Không tick sản phẩm nào thì học từ cả tuần; tick một nhóm thì chỉ học từ nhóm đó.
- File lưu trong `prompt/cau_truc/`: `cau_truc_<tuần>.json` và `prompt_cau_truc_<tuần>.md`. Prompt này chỉ ở mức cấu trúc, dán được vào ChatGPT/Gemini nếu muốn dùng ngoài app.
- **Từ khóa hot**: từ nào nằm trong các sản phẩm tăng lượng bán nhiều nhất so với tuần trước (cần ít nhất 2 tuần dữ liệu; tuần đầu xếp theo tổng bán). Nhãn MỚI là từ chưa có ở tuần trước.
- **Hashtag xu hướng** (tùy chọn): nút lấy từ TikTok Creative Center qua Apify (Actor `khadinakbar/tiktok-trending-hashtags-scraper`, ngành thời trang, Mỹ, 7 ngày). Khoảng $0.10 mỗi lần, tối đa $0.20, cần token Apify. Hashtag tách được thành từ có trong title bán chạy (ví dụ #widelegpants → wide leg pants) mới được gợi ý cho title; hashtag kiểu #fyp, #ootd chỉ dùng cho video.

## Cải tạo title (tab 3)

1. Dán title cần cải tạo. Khung bên phải hiện ngay cấu trúc tuần của loại hàng đó, title hiện tại tô màu theo từng phần, phần chính còn thiếu (viền cam) và lỗi luật TikTok.
   Ô **Loại hàng** để *AI tự nhận loại hàng* thì AI tự chọn loại hàng ngay trong lượt Cải tạo title (vẫn 1 lượt AI); khung xem trước chỉ là tạm đoán. Chọn loại cụ thể thì AI làm theo loại bạn chọn.
2. Cả 3 nút đều làm theo cùng một cách: **gửi prompt + title cho AI, AI tự lọc và viết title mới (1 lần), app hiện đúng title AI trả về**. Code không sửa chữ nào, không bắt AI viết lại. Code chỉ đếm và hiện cảnh báo ⚠ (thứ tự cấu trúc, lặp từ, từ bịa, độ dài, luật TikTok…) để bạn tự xem; thấy chưa ổn thì sửa tay hoặc bấm lại.
   - **Cải tạo title**: prompt là cấu trúc tuần đã lưu ở bước 2 (`prompt/cau_truc/prompt_cau_truc_<tuần>.md`). AI sắp lại title theo thứ tự cấu trúc của loại hàng.
   - **Sửa theo KBT**: prompt `prompt/mau/prompt_kbt.md`. Giữ từ của title gốc, thêm 2–4 cách gọi khác của đúng món hàng, tối đa 250 ký tự.
   - **Sửa theo luật TikTok**: prompt `prompt/mau/prompt_luat_tiktok.md`. Chỉ sửa chỗ sai luật TikTok Shop US, giữ thứ tự và từ của bạn.
   - Mỗi lần bấm tốn 1 lượt AI. Muốn đổi cách AI làm thì sửa file prompt tương ứng, không cần khởi động lại.
3. Phần nào hàng không có thông tin thì để trống: title ngắn mà đúng tốt hơn title dài vì bịa. Muốn dài hơn, mở "Thêm thông tin thật của sản phẩm" và ghi chi tiết thật.
4. Chưa lưu cấu trúc lần nào thì lần đầu bấm Cải tạo title, app tự cho AI học từ cả tuần mới nhất.

## Prompt tuần: cập nhật title bán chạy mỗi tuần (dữ liệu Apify)

**Tự động hoàn toàn (khuyên dùng):**
1. Điền `APIFY_TOKEN` trong `.env` (Apify Console > Settings > API & Integrations). Đổi danh mục ở `APIFY_CATEGORY_URLS` nếu cần.
2. Chạy thử một lần bằng cách bấm đúp `Chay_prompt_tuan.bat`. Tool sẽ tự chạy Apify (khoảng $0,20, trần $1 đặt ở `APIFY_MAX_USD`), lấy dữ liệu và tạo prompt. Xem kết quả trong `du_lieu/prompt_tuan_log.txt`.
3. Cho Windows chạy file này mỗi thứ Hai 9h sáng (mở PowerShell, dán lệnh):
   ```
   schtasks /Create /TN "TikTok prompt tuan" /TR C:\Users\LOQ\Downloads\tiktok_shop_scraper\tiktok_shop_scraper\Chay_prompt_tuan.bat /SC WEEKLY /D MON /ST 09:00
   ```
   Máy phải bật lúc đó. Xóa lịch: `schtasks /Delete /TN "TikTok prompt tuan" /F`.

**Làm tay (không cần token):** chạy Actor `pro100chok/tiktok-shop-scraper-usage` trên Apify với Input JSON:
   ```json
   {"region": "us", "scrapeType": "category", "maxItems": 100, "includeReviews": false,
    "categoryUrls": ["https://shop.tiktok.com/us/c/womenswear-underwear/601152"]}
   ```
   Tải kết quả (Export → JSON) vào thư mục `du_lieu/apify`, rồi chạy:
   ```
   .venv\Scripts\python prompt_tuan.py du_lieu\apify\ten_file.json
   ```
   Hoặc dán link lần chạy: `.venv\Scripts\python prompt_tuan.py --run "<link>"` (cần `APIFY_TOKEN`).

**Dùng prompt:**
   - `prompt/tuan/prompt_tuan_<tuần>.md`: **prompt chung**. Dán vào ChatGPT/Gemini/Claude một lần, AI trả lời "READY", rồi gửi từng sản phẩm (tiếng Việt được). AI tự nhận loại hàng và áp công thức của loại đó.
   - `prompt_tuan_<tuần>_<loại>.md`: prompt riêng cho một loại hàng (váy, áo, quần, set, đồ lót, đồ ngủ).
   - `du_lieu/excel/tiktok_shop_us_apify_<tuần>.xlsx`: tab 2 của giao diện tự đọc, dùng để tự chọn mẫu.
   - `prompt_viet_lai_title_<tuần>.md`: prompt **viết lại title có sẵn** (title nhà cung cấp) thành title tối ưu tìm kiếm. Lấy từ file mẫu `mau_prompt_viet_lai_title.md` (bạn sửa luật trong file này) rồi chèn dữ liệu bán chạy của tuần. Dán làm system prompt, gửi `<original_title>...</original_title>`; AI chỉ trả về 1 dòng title. Luôn kiểm tra lại: AI có thể lặp từ hoặc thêm từ không có trong title gốc.

Từ tuần thứ 2, tool so với tuần trước (lưu trong thư mục `tuan`): xếp mẫu theo **lượng bán thêm trong tuần**, và prompt chung có thêm phần **sản phẩm bán chạy nhất tuần, từ khóa đang lên, sản phẩm mới vào top**.

- Tool học cả shop lớn lẫn shop vừa/nhỏ. Mẫu của shop lớn (thương hiệu có tiếng, hoặc shop có từ 2 sản phẩm trong danh sách) được gắn nhãn `big shop`; mỗi mẫu kèm giá để AI ưu tiên mẫu giống sản phẩm của bạn nhất. Muốn chỉ học shop vừa/nhỏ: thêm `--chi-shop-nho` vào lệnh. Thêm tên shop lớn vào file `shop_lon.txt`, mỗi dòng một tên.
- Luôn đọc lại kết quả AI: AI có thể tự thêm thông tin không có (ví dụ hướng dẫn giặt), cần sửa cho đúng sản phẩm thật.

## 1. Cài đặt (một lần)

Cần Python 3.11 trở lên và Google Chrome. Mở PowerShell trong thư mục này:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy env.example .env
notepad .env
```

Trong `.env`, điền:
- `PROXY_URL`: proxy US loại HTTP (`http://user:pass@host:port`) hoặc SOCKS5 (`socks5://user:pass@host:port`). Nếu mật khẩu có ký tự đặc biệt thì mã hóa: `@` thành `%40`, `:` thành `%3A`, `/` thành `%2F`, `#` thành `%23`.
- `LLM_MODEL` và API key của model đó. browser-use cần một model AI để điều khiển trình duyệt, chi phí tính vào key của bạn.
  Dùng được: OpenAI, Google Gemini, Anthropic Claude, Browser Use, và các nhà cung cấp theo chuẩn API của OpenAI (OpenRouter, Groq, Cerebras, Mistral, DeepSeek, xAI, Ollama chạy trên máy, hoặc `custom:` với địa chỉ riêng). Xem mẫu trong `env.example`. Model yếu hoặc nhỏ dễ làm sai và tốn thêm bước.

## 2. Chạy

```powershell
# Kiểm tra proxy trước (không tốn tiền AI)
.venv\Scripts\python scrape_tiktok_shop.py --check-proxy

# Chạy thử 3 sản phẩm
.venv\Scripts\python scrape_tiktok_shop.py --category "Women's Dresses" --limit 3

# Chạy thật, nhiều danh mục
.venv\Scripts\python scrape_tiktok_shop.py --category "Women's Dresses" --category "Women's Tops" --limit 20
```

File `tiktok_shop_us_<ngày giờ>.xlsx` nằm trong thư mục `du_lieu/excel/`.

### Chỉnh số lượng và thông tin cần lấy

Đặt sẵn trong `.env` (`CATEGORIES`, `LIMIT`, `FIELDS`) hoặc ghi khi chạy. Giá trị ghi khi chạy được ưu tiên.

```powershell
.venv\Scripts\python scrape_tiktok_shop.py --limit 10 --fields "title,description,rating,shop"
```

| Tên | Nội dung | Tên | Nội dung |
|---|---|---|---|
| `title` | Title | `shop` | Tên shop |
| `description` | Mô tả | `variants` | Màu, size |
| `sold` | Số đã bán | `specs` | Bảng thông số |
| `price` | Giá bán | `images` | Link ảnh |
| `original_price` | Giá gốc | `category` | Danh mục |
| `rating` | Điểm đánh giá | `url` | Link sản phẩm |
| `reviews` | Số đánh giá | `all` | Lấy tất cả |

## 3. Script hoạt động thế nào

1. **Proxy:** Chrome không nhận user/pass trong tham số proxy (kể cả SOCKS5), và browser-use 1.0 chưa hỗ trợ proxy cho Chrome trên máy. Script mở một cổng trung gian ở `127.0.0.1`, tự đăng nhập vào proxy HTTP hoặc SOCKS5 của bạn, rồi cho Chrome đi qua cổng đó. Với SOCKS5, tên miền được phân giải ở phía proxy (IP Mỹ).
2. **Tìm sản phẩm:** agent mở danh mục, tải thêm thẻ sản phẩm, đọc số "sold" và giữ các sản phẩm bán nhiều nhất.
3. **Đọc chi tiết:** agent mở từng sản phẩm, lấy title và mô tả bằng code nên chữ được giữ nguyên văn. Mỗi sản phẩm được lưu ngay vào `runs/<ngày giờ>/products.json`.
4. **Xuất Excel:** bỏ dòng trùng hoặc thiếu title, xếp theo lượng bán giảm dần.

## 4. Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `407` | Sai user/pass proxy, hoặc mật khẩu có ký tự đặc biệt chưa mã hóa |
| `502` ... `không phải SOCKS5` | Cổng này là HTTP: đổi `socks5://` thành `http://` (hoặc ngược lại) |
| Báo proxy không ra IP Mỹ | Đổi sang IP US khác |
| Hiện CAPTCHA | Windows hiện thông báo. Bấm [X] hoặc tự giải trong cửa sổ Chrome rồi nhấn Enter ở PowerShell, hoặc gõ `q` để dừng. Sau đó script nghỉ 20 giây (`--cooldown`). Tắt thông báo: `CAPTCHA_ALERT=off` trong `.env` |
| Cột Mô tả trống | Người bán chỉ đăng ảnh trong phần mô tả |
| Dừng giữa chừng | Phần đã lấy vẫn được xuất ra Excel |
