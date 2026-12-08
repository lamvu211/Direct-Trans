# Spec: `popup-lock` (DirectTrans v3.0.0)

Capability ID: **popup-lock** · Depends on: _(none — independent)_ · Parent: [capability-map.md](./capability-map.md)  
Consumes: output từ **translation-layout** (L7 present, `ParsedTranslation`, truncated UX).  
**Baseline app:** v2.0.19 (`main` green suite). **Docs-only** — không implementation plan.

## Goal

Đặc tả hành vi popup dịch Qt trên Windows: tuỳ chọn **Lock popup** (giữ cửa sổ khi click ngoài / đổi app), **topmost** tách khỏi vị trí/kích thước, đồng bộ dịch nền vào **cùng** instance popup, hủy phản hồi async cũ; UX Settings/provider theo contract **provider-registry** (không viết lại registry).

## Scope

| Trong phạm vi | Ngoài phạm vi |
|---------------|---------------|
| Lock ON/OFF + persist; title-bar ✕; outside click & foreground; topmost vs position; generation/`_retranslate_token`; truncated banner từ layout; provider combo + notice API key trên popup; Settings provider flow v3 (10 row, registry-driven) | Sửa adapter HTTP; installer/update; Replace RTF algorithm; implementation plan / task breakdown |

## Owner decisions (Ada29)

| # | Decision |
|---|----------|
| 1 | **Lock mặc định OFF**; **nhớ lựa chọn** trong `config.json`. |
| 2 | **Lock ON:** popup **không** ẩn khi click ngoài hoặc chuyển foreground sang app khác (kể cả X/Twitter). **Lock OFF:** giữ hành vi v2.0.19 (ẩn khi click ngoài / rời cửa sổ nguồn theo rule hiện tại). |
| 3 | Dịch mới (hotkey lặp, đổi provider trên popup) **cập nhật cùng popup** khi Lock ON và instance còn sống; không spawn popup thứ hai. |
| 4 | Nút **✕ title bar** (và Esc sau khi user đã click vào popup): **đóng popup**, **không** quit app / tray. |
| 5 | **Topmost** là trục riêng **vị trí/kích thước** (`popup_window_size`); show **không** cướp focus selection; bỏ topmost khi popup **mất keyboard focus** (user làm việc app khác). |
| 6 | **Truncated** (từ layout): banner + partial text; **Replace disabled**; không auto-paste partial — theo [translation-layout.md](./translation-layout.md). |

---

## v2.0.19 behavior audit (code thực tế)

Tham chiếu `src/ui/qt/popup_window.py`, `src/main.py`.

### Window flags & focus

- Popup tạo với `Qt.Window \| Qt.WindowStaysOnTopHint` và `WA_ShowWithoutActivating` → **luôn topmost** khi visible; **không** activate lúc mở (giữ selection app nguồn).
- Click bất kỳ trong popup → `engage_popup_focus()`: tắt `WA_ShowWithoutActivating`, `activateWindow()`, `raise_()` — khi đó Esc đóng popup.

### Ẩn popup (Lock OFF tương đương hiện tại)

- **Click ngoài:** hook `WH_MOUSE_LL` + timer 50ms; hit-test Win32 `WM_NCHITTEST` + `frameGeometry` (DPR physical/logical); bỏ qua khi `_in_size_move` (kéo/resize); grace 250ms sau show.
- **Đổi foreground:** `SetWinEventHook(EVENT_SYSTEM_FOREGROUND)` + timer 400ms → `_should_keep_visible_for_foreground`:
  - Giữ nếu `STATE_LOADING`.
  - Giữ nếu FG thuộc process DirectTrans.
  - Giữ nếu FG cùng `original_hwnd` / `source_root` với selection.
  - Ngược lại → `dismiss()` (**hide**, không destroy).

### Đóng vs ẩn

- `dismiss()`: hide window, dừng foreground watch nếu không còn popup visible; **không** tăng `cancel_in_flight_work` / **không** invalidate `main._current_generation`.
- `close()` / title ✕: remove khỏi `open_popups`, destroy widget.
- Hotkey popup mới: `show()` **đóng tất cả** popup cũ (`p.close()`) rồi tạo instance mới.

### Async / stale

- Hotkey pipeline: `DirectTransApp._current_generation` — callback UI bỏ qua nếu generation lệch; stale đóng popup qua `_close_stale_popup`.
- Đổi provider trên popup: `_retranslate_token` + `begin_retranslate` / `finish_retranslate` — bỏ kết quả nếu token lệch.
- `cancel_ongoing_translations()` (vd. trước API Test): bump generation + `popup.cancel_in_flight_work()`.

### Persist vị trí

- Chỉ **width/height** (`config.get_popup_window_size` / `set_popup_window_size`); vị trí center trên work area mỗi lần show.

---

## v3.0.0 — Lock popup

### Config

| Key | Type | Default | Notes |
|-----|------|---------|-------|
| `popup_lock_enabled` | `bool` | `false` | Nhớ lựa chọn user |
| `popup_window_size` | `{width,height}` | _(existing)_ | Không gắn với lock |

UI control: checkbox/toggle trên popup (header) và mirror trong Settings (optional cùng key). Ghi config atomic qua `Config` hiện có khi toggle.

### Lock OFF (default)

Hành vi **giữ nguyên** audit v2.0.19 ở trên (outside click → dismiss; foreground rule → dismiss), trừ các thay đổi **bắt buộc** trong mục Topmost và Truncated bên dưới.

### Lock ON

| Event | Behavior |
|-------|----------|
| Click ngoài popup (mọi monitor, mọi nút chuột) | **Không** `dismiss()` |
| Foreground sang app khác (browser, X, v.v.) | **Không** `dismiss()`; popup vẫn visible |
| Hotkey dịch mới (cùng session) | **Reuse** popup đang mở: cập nhật `original_*`, loading → result trên **cùng** window; **không** `close()` instance trước khi reuse |
| Đổi provider trên popup | Như hiện tại: loading trong cùng popup; token `_retranslate_token` |
| Title ✕ / Esc (focus engaged) | `close()` popup; app tray tiếp tục |
| Replace thành công | `close()` như hiện tại |

**Multi-monitor & DPI:** reuse hit-test hiện tại (`_physical_to_logical_point`, `GetWindowRect`); QA trên primary + secondary, scaling 100% / 125% / 150%.

---

## Topmost (tách khỏi lock và vị trí)

| State | Topmost (`WindowStaysOnTopHint`) |
|-------|----------------------------------|
| Popup vừa show | **ON** (user thấy kết quả trên app nguồn) |
| Popup **không** có keyboard focus (user click/focus app khác) | **OFF** — `raise_()` không ép z-order toàn desktop |
| User click lại popup | **ON** lại (cùng `engage_popup_focus`) |
| Lock ON + focus app khác | Popup **visible** nhưng **không** topmost |

**Không** persist topmost trong config; chỉ runtime. **Không** đổi `popup_window_size` / center logic khi bật/tắt topmost.

---

## Presentation (L7) — truncated & loading

Theo [translation-layout.md](./translation-layout.md):

- `meta.truncated == true`: banner cảnh báo (i18n key TBD); hiển thị `text` partial; **Copy** allowed; **Replace** disabled; hotkey Replace/auto-paste mode tôn cùng rule (ngoài popup nhưng cùng meta).
- `STATE_LOADING`: Copy/Replace disabled; provider combo disabled (giữ v2.0.19); **Lock OFF** vẫn không dismiss khi loading (đã có trong `_should_keep_visible_for_foreground`).

---

## Stale async — bắt buộc khi ✕ hoặc dịch mới

| Trigger | Invalidate |
|---------|------------|
| User ✕ / `close()` popup | Bump `DirectTransApp._current_generation` **hoặc** đăng ký popup id invalid; mọi callback translate/retranslate **không** mutate UI đã destroy; **không** show popup mới từ callback cũ |
| Hotkey mới / reuse popup (Lock ON) | `_next_generation()` như hiện tại; đóng/cancel popup holder cũ nếu instance khác |
| Provider change | `_retranslate_token` (popup) + generation (nếu main cancel) |
| `dismiss()` (Lock OFF) | Không bắt buộc bump generation trong spec (hidden popup có thể bị update nếu giữ holder — implement phải chọn: hoặc cancel in-flight khi dismiss, hoặc drop callback nếu `not _is_alive()`). v2.0.19 đã drop nếu `not popup._is_alive()` trên retranslate; hotkey finish dùng generation |

Acceptance: race manual — spam hotkey, ✕ trong lúc loading, đổi provider 2 lần nhanh — **không** flash text từ request cũ lên popup mới.

---

## Provider UX (Settings — FE contract)

**Nguồn metadata:** `ProviderSpec` / registry trong [provider-registry.md](./provider-registry.md) — **không** duplicate bảng endpoint trong UI; **không** rewrite adapter.

### Flow (mỗi provider `needs_api_key`)

```text
Chọn provider (combo Settings) → panel registry row
  → ô API key (Password echo, clear action)
  → "Get API key" mở `get_api_key_url` chính thức (webbrowser)
  → Load models (nếu `models_list_strategy=remote_catalog`) — disable nút, status "Fetching..."
  → Test — HTTP test credential (timeout 20s), status success/fail
  → Save — DPAPI persist (unchanged v2)
```

### `google_free`

- Stack hiển thị note (không key, không Get API key); toolbar ẩn.

### v3 mở rộng từ v2.0.19 (hiện 3 panel hardcoded gemini/groq/nvidia)

- Settings `ApiSection` (hoặc successor) **render 10 row** từ registry list: display_name i18n, `default_model`, link, test/fetch qua **adapter family** BE — UI chỉ gọi API contract (`test_credential`, `list_models`, `translate`), không hardcode URL ngoài registry injection.
- **Masked key:** `QLineEdit.Password` (đã có); không log key; không show endpoint trong error string (BE strip).
- **Loading/error:** status label `statusKind` success/fail; disable fetch/test/save khi đang chạy (pattern hiện tại `_fetch_models` / `_test_key`).
- **Model defaults:** từ registry table; combo khởi tạo `default_model` cho row; sau Load models giữ pick hợp lệ.

### Popup provider strip (giữ + mở rộng)

- Combo providers (i18n labels) sync `config.translation_provider`; đổi provider → callback main retranslate (đã có).
- Notice khi thiếu key (`PROVIDERS_NEED_API_KEY` → mở rộng theo registry 10 row).
- **Không** nhập key trên popup — redirect Settings message (giữ v2).

---

## Acceptance criteria

1. **Lock default OFF**; toggle persist `popup_lock_enabled`; restart app giữ giá trị.
2. **Lock OFF:** click ngoài và chuyển sang app khác ẩn popup như v2.0.19 (± topmost rule mới).
3. **Lock ON:** click ngoài / Alt-Tab sang X **không** ẩn; ✕ chỉ đóng popup, tray sống.
4. **Lock ON + hotkey:** một popup, text chuyển loading → result; không chồng nhiều popup.
5. **Topmost:** mất keyboard focus → không còn always-on-top; click lại popup → topmost lại; lock không bắt buộc topmost khi unfocused.
6. **Focus:** mở popup không activate; selection app nguồn giữ được (smoke giống v2.0.10+).
7. **Truncated:** banner + Replace disabled trên popup; Copy ok.
8. **Stale:** ✕ trong loading không ghi result cũ lên popup/recreate; generation/token tests pass (xem Verification).
9. **Settings provider:** 10 row visible; google_free không link key; Get API key mở đúng URL registry; Test/Save/Load models cho từng key provider; không chuỗi user-visible chứa `endpoint_base` host.
10. **Regression:** `python -m pytest -q` và `python -m unittest discover -s tests -q` **no regression** vs v2.0.19 baseline trước merge v3.

---

## Verification

### Commands (repo root, Python env hiện tại)

```bash
python -m pytest -q
python -m unittest discover -s tests -q
```

### Automated (khi implement — additive)

| Test area | Gợi ý file |
|-----------|------------|
| Lock flag persist | `tests/test_popup_lock_config.py` |
| dismiss vs lock | Qt headless hoặc stub `QtPopupWindow` — mock `_handle_outside_click` / `popup_lock_enabled` |
| generation drop | extend pattern `test_ui_qa_fixes` / main generation |
| truncated Replace | golden `popup_truncated_partial` (translation-layout) |
| registry UI | `tests/test_provider_registry.py` (provider-registry spec) |

### Manual test strategy

1. Lock OFF: hotkey → click desktop → popup ẩn; mở Notepad dịch → chuyển Chrome → popup ẩn.
2. Lock ON: cùng kịch bản → popup còn; làm việc Chrome; popup không che (topmost off); click popup → topmost on.
3. Lock ON: hotkey lần 2 → cùng cửa sổ, loading → text mới.
4. Loading: ✕ nhanh → không popup ma / không toast lỗi sai thứ tự.
5. Truncated fixture/mock: banner, Replace greyed.
6. Settings: mỗi provider có key — Test pass/fail; google_free không nút key.
7. Multi-monitor: popup trên màn hình phụ, click ngoài (lock off/on).

---

## Unknowns (chỉ escalate owner nếu cần)

- Chuỗi i18n chính thức cho toggle Lock và truncated banner (FE/i18n).
- **Reuse popup Lock ON:** có reset vị trí center hay giữ vị trí user kéo — đề xuất **giữ** frame hiện tại khi reuse (consistent với lock intent).

---

## Non-goals

Implementation plan; thay đổi Inno/update/adapter code trong spec này; đóng Groq layout investigation; Authenticode.