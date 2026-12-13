# DirectTrans — Hướng dẫn người dùng (v3.x)

Tài liệu ngắn gọn cho người dùng cuối trên Windows 10/11. Phiên bản app tham chiếu: **3.1.x** (5 nguồn dịch, cài đặt per-user, cập nhật qua `dtlauncher`).

Trong app: nút **User manual** trên màn hình Cài đặt mở bản HTML offline. Repo này giữ bản Markdown để đọc trên GitHub.

---

## Mục lục

1. [DirectTrans là gì?](#1-directtrans-là-gì)
2. [Cài đặt](#2-cài-đặt)
3. [Lần chạy đầu & cấu hình API](#3-lần-chạy-đầu--cấu-hình-api)
4. [Phím tắt (Popup và Replace)](#4-phím-tắt-popup-và-replace)
5. [Popup dịch & Lock Popup](#5-popup-dịch--lock-popup)
6. [Cập nhật phần mềm](#6-cập-nhật-phần-mềm)
7. [Gỡ cài đặt](#7-gỡ-cài-đặt)
8. [Xử lý sự cố (Troubleshooting)](#8-xử-lý-sự-cố-troubleshooting)

---

## 1. DirectTrans là gì?

DirectTrans chạy nền trên **khay hệ thống**. Bạn **bôi chọn** văn bản trong bất kỳ ứng dụng nào, nhấn **phím tắt toàn cục**, rồi:

- **Popup** — xem bản dịch trong cửa sổ, **Copy** hoặc **Replace**;
- **Replace** (chế độ phím tắt) — thay đoạn đã chọn ngay, không mở popup (hỗ trợ RTF khi app nguồn cho phép).

---

## 2. Cài đặt

### Cách khuyến nghị: trình cài Windows

1. Tải `DirectTrans-Setup_v*.exe` từ [Releases](https://github.com/lamvu211/Direct-Trans/releases).
2. Chạy trình cài — **không cần quyền Administrator** (cài theo tài khoản Windows hiện tại).
3. Thư mục mặc định: `%LOCALAPPDATA%\Programs\DirectTrans` (ví dụ `C:\Users\<Tên>\AppData\Local\Programs\DirectTrans`).
4. Ở bước kết thúc, ô **Launch DirectTrans** thường **đã được tick sẵn** — giữ tick để mở app ngay, hoặc bỏ tick và mở sau từ Start Menu → **DirectTrans**.
5. Shortcut Start Menu: **DirectTrans**, **Uninstall DirectTrans**. Icon Desktop là tùy chọn (mặc định không bật).

**Cấu hình và log (v3):** không nằm cạnh file exe. App dùng:

- Cấu hình: `%LOCALAPPDATA%\DirectTrans\config.json`
- Log: `%LOCALAPPDATA%\DirectTrans\logs\directtrans.log`

Nếu bạn nâng cấp từ bản v2 (config cạnh exe hoặc `%APPDATA%\DirectTrans\`), app **tự chuyển** sang thư mục LocalAppData và giữ key đã mã hóa (có file backup).

### Bản portable (`DirectTrans_v*.exe`)

Dùng khi bạn cố ý chạy một file exe trong thư mục tự chọn (không qua trình cài). **Cấu hình và log vẫn ở** `%LOCALAPPDATA%\DirectTrans\`. Bản portable **không** có luồng cập nhật/rollback đầy đủ qua `dtlauncher` như bản cài đặt.

| | Trình cài (khuyến nghị) | Portable |
| --- | --- | --- |
| Cập nhật nền + áp dụng khi Restart/lần mở sau | Có | Hạn chế |
| Gỡ trong Installed apps | Có | Không (xóa thủ công) |

---

## 3. Lần chạy đầu & cấu hình API

1. Màn hình **LOADING…**, sau đó **Cài đặt (Settings)** mở tự động nếu chưa có key (trừ khi chọn **Google Free**).
2. Chọn **Provider** — mặc định **Gemini**. Năm lựa chọn:
   - **Gemini**, **GroqCloud**, **Cohere**, **Deepseek (paid)** — cần API key;
   - **Google Free** — không cần key.
3. Lấy key tại trang tương ứng (nút **Get API key** trong Settings):

| Provider | Đăng ký / tạo key |
| --- | --- |
| Gemini | https://aistudio.google.com/app/apikey |
| GroqCloud | https://console.groq.com/keys |
| Cohere | https://dashboard.cohere.com/api-keys |
| Deepseek (paid) | https://platform.deepseek.com/api_keys |
| Google Free | *(không cần)* |

4. Dán key vào ô **API key** → **Load Models** → chọn **Model** → **Test** (Pass/Fail) → **Save Key**.
5. Key được lưu trong `config.json` và **mã hóa DPAPI** trên Windows (gắn với tài khoản đăng nhập hiện tại). Không chia sẻ file config hoặc key công khai.

**Ngôn ngữ giao diện:** Tiếng Việt, English, 한국어, 中文, 日本語 — đổi ở header Settings.

---

## 4. Phím tắt (Popup và Replace)

Mặc định (có thể sửa trong khung **Phím tắt**):

| Phím | Ngôn ngữ đích | Chế độ |
| --- | --- | --- |
| `Ctrl+Shift+V` | Tiếng Việt | Popup |
| `Ctrl+Shift+E` | Tiếng Anh | Popup |

- **Popup:** hiện cửa sổ kết quả.
- **Replace:** thay văn bản đã chọn trực tiếp.

Thêm/sửa/xóa: **Thêm phím tắt** hoặc **Xem thêm** khi danh sách dài. Tránh combo trùng phần mềm khác; nên dùng `Ctrl`/`Shift`/`Alt` kèm chữ hoặc số.

**Khay hệ thống:** menu **Bật/Tắt** tạm dừng phím tắt (app vẫn chạy); **Thoát** đóng hẳn.

---

## 5. Popup dịch & Lock Popup

Sau phím tắt chế độ **Popup**:

- Đổi provider/model trên popup (nếu cần), theme, màu và cỡ chữ kết quả.
- **Copy** — sao chép bản dịch.
- **Replace** — quay lại app nguồn và thay đoạn đã chọn.
- **Lock (khóa popup)** — bật/tắt trên popup:
  - **Bật:** cửa sổ **giữ nguyên** qua click bên ngoài/Esc; bản dịch tiếp theo **dùng lại cùng cửa sổ** (tiện dịch nhiều đoạn liên tiếp).
  - **Tắt:** hành vi đóng popup như thường (`Esc` đóng).

Trạng thái Lock được lưu trong config (`popup_lock_enabled`).

---

## 6. Cập nhật phần mềm

(Với bản cài qua **DirectTrans-Setup**.)

1. App kiểm tra bản mới trên GitHub (khi khởi động và theo lịch tự động).
2. Gói cài tải **chạy nền**, kiểm tra `release-manifest.json` và `SHA256SUMS.txt`.
3. Khi sẵn sàng, hộp thoại: **Restart để cập nhật** hoặc **Để sau**.
4. Bản mới **áp dụng** khi bạn **Restart** hoặc **mở app lần sau** — **không** áp dụng chỉ bằng cách chọn **Thoát (Quit)** mà không restart/lần mở kế tiếp.
5. Có thể hoãn nhắc tự động (snooze) từ dialog cập nhật.

Nút **Update** trên Settings: kiểm tra thủ công / mở trang phát hành.

---

## 7. Gỡ cài đặt

1. **Settings → Apps → Installed apps** (hoặc Start Menu → **Uninstall DirectTrans**).
2. Mặc định **giữ** dữ liệu người dùng (`config.json`, log, bản tải update). Trình gỡ có thể hỏi **Delete user data** — chỉ chọn nếu bạn muốn xóa hết cấu hình, key và log trong `%LOCALAPPDATA%\DirectTrans\`.

Bản portable: xóa thư mục exe; dữ liệu vẫn có thể còn trong `%LOCALAPPDATA%\DirectTrans\` cho đến khi bạn xóa thư mục đó.

---

## 8. Xử lý sự cố (Troubleshooting)

### App không dịch

- Kiểm tra icon trên **khay** — không ở trạng thái **Tắt**.
- **Bôi chọn** văn bản trước khi nhấn phím tắt; click lại cửa sổ app đích.
- Provider cần key: đã **Save Key** và **Test** Pass; thử **Google Free** để loại trừ lỗi key/mạng.
- Firewall/proxy chặn HTTPS ra internet.

### Phím tắt không hoạt động

- Đổi combo (trùng với app khác).
- Thoát và mở lại DirectTrans; kiểm tra không có instance kẹt (một instance duy nhất).

### Clipboard / Replace sai định dạng

- Một số app không đưa RTF qua clipboard — chỉ thay plain text.
- Nếu clipboard bị app khác **khóa**, đợi vài giây hoặc đóng app đang giữ clipboard rồi thử lại.

### Crash hoặc lỗi không rõ

1. Mở thư mục log:

   `%LOCALAPPDATA%\DirectTrans\logs\`

2. Gửi file **`directtrans.log`** khi báo lỗi (nút **Feedback** trong Settings ưu tiên đính kèm log).
3. Không gửi `config.json` công khai (có metadata nhạy cảm; key đã mã hóa nhưng vẫn nên giữ riêng).

### Test API Fail

- Key sai/hết hạn; chưa **Load Models**; chọn đúng provider; thử provider khác.

---

© DirectTrans — tài liệu người dùng Markdown (repo docs). Item tracker: **#65**.