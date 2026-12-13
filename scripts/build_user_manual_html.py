"""Generate src/assets/user_manual.<lang>.html for vi, en, zh, ja, ko."""

from __future__ import annotations

import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ASSETS = os.path.join(ROOT, "src", "assets")
SHELL_PATH = os.path.join(ASSETS, "user_manual.html")

LANGS = ("vi", "en", "zh", "ja", "ko")

# End-user copy per language (short sentences, non-technical).
COPY = {
    "vi": {
        "html_lang": "vi",
        "title": "DirectTrans — Hướng dẫn sử dụng",
        "brand_sub": "Hướng dẫn người dùng",
        "lead": "Tài liệu ngoại tuyến — mở bằng nút <strong>Hướng dẫn</strong> trong Cài đặt. Bấm ảnh để xem phóng to (<kbd>Esc</kbd> để đóng).",
        "nav": [
            ("#cai-dat", "1. Cài đặt"),
            ("#lan-dau", "2. Lần đầu mở app"),
            ("#hang-ngay", "3. Dùng hằng ngày"),
            ("#lock-replace", "4. Khóa popup & Replace"),
            ("#cap-nhat", "5. Cập nhật & gỡ"),
            ("#loi", "6. Gặp lỗi"),
        ],
        "h1": "Hướng dẫn sử dụng DirectTrans",
        "install_h2": "1. Cài đặt",
        "install_body": """
        <ol class="steps">
            <li>Tải file <strong>DirectTrans Setup</strong> từ trang phát hành.</li>
            <li>Chạy file Setup, bấm <strong>Next</strong> theo từng bước.</li>
            <li>Ở bước cuối, giữ tick <strong>Launch DirectTrans</strong> rồi bấm <strong>Finish</strong>.</li>
        </ol>
        <p>App chạy nền trên <strong>khay hệ thống</strong> (góc dưới bên phải màn hình). Muốn mở lại Cài đặt: bấm đúp chuột vào biểu tượng DirectTrans trên khay.</p>
        """,
        "first_h2": "2. Lần đầu mở app",
        "first_body": """
        <p>Cửa sổ <strong>Cài đặt</strong> thường mở ngay sau khi cài xong. Làm lần lượt:</p>
        <ol class="steps">
            <li>Chọn <strong>nguồn dịch</strong> (Provider). <strong>Google Free</strong> không cần khóa — dùng thử nhanh.</li>
            <li>Nếu chọn Gemini, Groq hoặc NVIDIA NIM: bấm <strong>🔗 Lấy API key</strong> để mở trang đăng ký, tạo key, copy và <strong>dán</strong> vào ô API key (không gửi key cho ai).</li>
            <li>Bấm <strong>Kiểm tra</strong> (Test). Thấy <span class="pass">Thành công</span> là ổn.</li>
            <li>Bấm <strong>Lưu Key</strong> nếu bạn vừa dán key mới.</li>
        </ol>
        """,
        "api_table_caption": "Lấy API key ở đâu",
        "daily_h2": "3. Dùng hằng ngày",
        "daily_body": """
        <ol class="steps">
            <li>Bôi đen đoạn chữ cần dịch (trình duyệt, Word, email…).</li>
            <li>Bấm phím tắt. Mặc định thường là <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd> (dịch sang tiếng Việt) và <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>E</kbd> (dịch sang tiếng Anh). Bạn có thể đổi trong mục <strong>Phím tắt</strong>.</li>
            <li>Cửa sổ <strong>popup</strong> hiện bản dịch. Bấm <strong>Copy</strong> để sao chép, hoặc <strong>Replace</strong> để thay trực tiếp (xem mục 4).</li>
        </ol>
        <p class="note">Icon trên khay phải đang bật. Nếu bạn chọn <strong>Tắt</strong> trong menu khay, phím tắt tạm không hoạt động.</p>
        """,
        "lock_h2": "4. Khóa popup & Replace",
        "lock_body": """
        <h3>Lock Popup (khóa popup)</h3>
        <p>Trong <strong>Tùy chọn</strong> của Cài đặt, bật <strong>Lock Popup</strong> khi bạn muốn cửa sổ dịch <strong>không tự biến mất</strong> lúc bấm chỗ khác — ví dụ đọc song song với Word.</p>
        <p>Tắt Lock Popup thì bấm ra ngoài popup sẽ ẩn nó, giống khi bạn chỉ cần xem nhanh một lần.</p>
        <h3>Replace</h3>
        <p>Nút <strong>Replace</strong> trên popup (hoặc phím tắt chế độ Replace) <strong>ghi đè</strong> đoạn bạn đã bôi đen bằng bản dịch. Hãy chắc chắn trước khi bấm — thao tác khó hoàn tác trong một số app.</p>
        """,
        "update_h2": "5. Cập nhật & gỡ cài",
        "update_body": """
        <p>DirectTrans <strong>tự kiểm tra</strong> bản mới. Khi có bản mới, app <strong>tải về</strong> nền; lần mở app sau sẽ <strong>áp dụng</strong> bản đó. Bạn cũng có thể bấm <strong>Cập nhật</strong> trên thanh Cài đặt để kiểm tra tay.</p>
        <p><strong>Gỡ cài:</strong> Mở <em>Cài đặt Windows → Ứng dụng → Ứng dụng đã cài</em>, tìm <strong>DirectTrans</strong>, chọn Gỡ. Hoặc chạy <strong>Uninstall</strong> trong menu Start nếu có.</p>
        """,
        "trouble_h2": "6. Gặp lỗi",
        "trouble_body": """
        <div class="grid2">
            <div class="card"><strong>App không dịch</strong> Kiểm tra đã bôi đen chưa; icon khay đang bật; API key đã Test thành công hoặc dùng Google Free.</div>
            <div class="card"><strong>Popup không hiện</strong> Thử bấm lại phím tắt; đóng app trùng phím tắt khác; mở Cài đặt xem phím tắt còn đúng không.</div>
            <div class="card"><strong>App tự tắt</strong> Gửi file log cho người hỗ trợ (mục dưới). Ghi nhớ thao tác vừa làm trước khi tắt.</div>
        </div>
        <h3>Gửi file log</h3>
        <p>Mở File Explorer, dán đường dẫn sau vào thanh địa chỉ rồi Enter:</p>
        <p><kbd>%LOCALAPPDATA%\\DirectTrans\\logs</kbd></p>
        <p>Ví dụ đầy đủ: <code>C:\\Users\\TenBan\\AppData\\Local\\DirectTrans\\logs</code> — gửi file <code>.log</code> mới nhất kèm mô tả ngắn.</p>
        """,
        "img_settings_cap": "Cửa sổ Cài đặt — chọn nguồn dịch và API key.",
        "img_popup_cap": "Popup bản dịch sau khi bấm phím tắt.",
        "img_hk_cap": "Thêm hoặc sửa phím tắt.",
        "img_hk_manage_cap": "Danh sách phím tắt (Xem thêm).",
        "footer": "© DirectTrans — Hướng dẫn người dùng (offline).",
        "lightbox_hint": "Esc đóng · click nền để thoát",
        "zoom_caption_settings": "Cài đặt DirectTrans — Nord Snow.",
        "zoom_caption_popup": "Popup dịch.",
        "zoom_caption_hk": "Hộp thoại phím tắt.",
        "zoom_caption_hk_m": "Quản lý phím tắt.",
    },
    "en": {
        "html_lang": "en",
        "title": "DirectTrans — User Guide",
        "brand_sub": "User guide",
        "lead": "Offline guide — open with <strong>User manual</strong> in Settings. Click a picture to zoom (<kbd>Esc</kbd> to close).",
        "nav": [
            ("#install", "1. Install"),
            ("#first-run", "2. First time"),
            ("#daily", "3. Daily use"),
            ("#lock-replace", "4. Lock popup & Replace"),
            ("#updates", "5. Updates & uninstall"),
            ("#help", "6. Problems"),
        ],
        "h1": "DirectTrans User Guide",
        "install_h2": "1. Install",
        "install_body": """
        <ol class="steps">
            <li>Download <strong>DirectTrans Setup</strong> from the release page.</li>
            <li>Run Setup and click <strong>Next</strong> through the steps.</li>
            <li>On the last step, leave <strong>Launch DirectTrans</strong> checked and click <strong>Finish</strong>.</li>
        </ol>
        <p>The app runs in the <strong>system tray</strong>. To open Settings again, double-click the DirectTrans tray icon.</p>
        """,
        "first_h2": "2. First time you open the app",
        "first_body": """
        <p>The <strong>Settings</strong> window usually opens right after install:</p>
        <ol class="steps">
            <li>Pick a <strong>translation source</strong> (Provider). <strong>Google Free</strong> needs no key — good for a quick try.</li>
            <li>For Gemini, Groq, or NVIDIA NIM: click <strong>🔗 Get API key</strong>, create a key on that site, copy it, and <strong>paste</strong> it here (never share your key).</li>
            <li>Click <strong>Test</strong>. <span class="pass">Pass</span> means the connection works.</li>
            <li>Click <strong>Save Key</strong> after pasting a new key.</li>
        </ol>
        """,
        "api_table_caption": "Where to get an API key",
        "daily_h2": "3. Daily use",
        "daily_body": """
        <ol class="steps">
            <li>Highlight the text you want translated.</li>
            <li>Press your hotkey. Defaults are usually <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd> (translate to Vietnamese) and <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>E</kbd> (translate to English). You can change these under <strong>Hotkeys</strong>.</li>
            <li>A <strong>popup</strong> shows the translation. Use <strong>Copy</strong> or <strong>Replace</strong> (see section 4).</li>
        </ol>
        <p class="note">The tray icon must be active. If you choose <strong>Off</strong> in the tray menu, hotkeys pause until you turn it back on.</p>
        """,
        "lock_h2": "4. Lock popup & Replace",
        "lock_body": """
        <h3>Lock Popup</h3>
        <p>In Settings <strong>Options</strong>, turn on <strong>Lock Popup</strong> when you want the translation window to <strong>stay open</strong> after you click elsewhere — for example while reading beside a document.</p>
        <p>Turn it off if you prefer the popup to hide when you click outside (quick peek).</p>
        <h3>Replace</h3>
        <p><strong>Replace</strong> on the popup (or a Replace-mode hotkey) <strong>overwrites</strong> your highlighted text with the translation. Confirm before you use it — some apps cannot undo easily.</p>
        """,
        "update_h2": "5. Updates & uninstall",
        "update_body": """
        <p>DirectTrans <strong>checks for updates</strong> automatically. When a new version is found, the app <strong>downloads</strong> it in the background; the <strong>next time</strong> you start DirectTrans, the new version is applied. You can also click <strong>Update</strong> in Settings to check manually.</p>
        <p><strong>Uninstall:</strong> Windows <em>Settings → Apps → Installed apps</em>, find <strong>DirectTrans</strong>, uninstall. Or use <strong>Uninstall</strong> from the Start menu if available.</p>
        """,
        "trouble_h2": "6. When something goes wrong",
        "trouble_body": """
        <div class="grid2">
            <div class="card"><strong>App does not translate</strong> Check text is highlighted; tray icon is on; Test passed or use Google Free.</div>
            <div class="card"><strong>Popup does not show</strong> Try the hotkey again; another app may use the same shortcut; review Hotkeys in Settings.</div>
            <div class="card"><strong>App closes by itself</strong> Send log files (below) with a short note about what you did.</div>
        </div>
        <h3>Send log files</h3>
        <p>In File Explorer, paste this into the address bar and press Enter:</p>
        <p><kbd>%LOCALAPPDATA%\\DirectTrans\\logs</kbd></p>
        <p>Example: <code>C:\\Users\\YourName\\AppData\\Local\\DirectTrans\\logs</code> — attach the newest <code>.log</code> file.</p>
        """,
        "img_settings_cap": "Settings — pick provider and API key.",
        "img_popup_cap": "Translation popup after your hotkey.",
        "img_hk_cap": "Add or edit a hotkey.",
        "img_hk_manage_cap": "Hotkey list (Show more).",
        "footer": "© DirectTrans — User guide (offline).",
        "lightbox_hint": "Esc closes · click backdrop to exit",
        "zoom_caption_settings": "DirectTrans Settings — Nord Snow.",
        "zoom_caption_popup": "Translation popup.",
        "zoom_caption_hk": "Hotkey dialog.",
        "zoom_caption_hk_m": "Manage hotkeys.",
    },
    "zh": {
        "html_lang": "zh",
        "title": "DirectTrans — 使用说明",
        "brand_sub": "用户指南",
        "lead": "离线说明 — 在设置中点击 <strong>用户手册</strong> 打开。点击图片可放大（<kbd>Esc</kbd> 关闭）。",
        "nav": [
            ("#install", "1. 安装"),
            ("#first-run", "2. 首次打开"),
            ("#daily", "3. 日常使用"),
            ("#lock-replace", "4. 锁定弹窗与替换"),
            ("#updates", "5. 更新与卸载"),
            ("#help", "6. 遇到问题"),
        ],
        "h1": "DirectTrans 使用说明",
        "install_h2": "1. 安装",
        "install_body": """
        <ol class="steps">
            <li>从发布页下载 <strong>DirectTrans 安装程序</strong>。</li>
            <li>运行安装程序，逐步点击 <strong>下一步 (Next)</strong>。</li>
            <li>最后一步保持勾选 <strong>Launch DirectTrans</strong>，点击 <strong>完成 (Finish)</strong>。</li>
        </ol>
        <p>程序在 <strong>系统托盘</strong> 后台运行。再次打开设置：双击托盘图标。</p>
        """,
        "first_h2": "2. 首次打开应用",
        "first_body": """
        <p>安装后通常会打开 <strong>设置</strong> 窗口：</p>
        <ol class="steps">
            <li>选择 <strong>翻译源</strong>（Provider）。<strong>Google Free</strong> 无需密钥，可先试用。</li>
            <li>若选 Gemini、Groq 或 NVIDIA NIM：点击 <strong>🔗 获取 API 密钥</strong>，在网站创建密钥后复制并 <strong>粘贴</strong> 到输入框（请勿泄露密钥）。</li>
            <li>点击 <strong>测试 (Test)</strong>，显示 <span class="pass">成功</span> 即可。</li>
            <li>粘贴新密钥后点击 <strong>保存密钥</strong>。</li>
        </ol>
        """,
        "api_table_caption": "在哪里获取 API 密钥",
        "daily_h2": "3. 日常使用",
        "daily_body": """
        <ol class="steps">
            <li>选中要翻译的文字。</li>
            <li>按下快捷键。默认多为 <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd>（译为越南语）和 <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>E</kbd>（译为英语）。可在 <strong>快捷键</strong> 中修改。</li>
            <li><strong>弹窗</strong>显示译文，可 <strong>复制</strong> 或 <strong>替换</strong>（见第 4 节）。</li>
        </ol>
        <p class="note">托盘图标需处于开启状态。若在托盘菜单选择 <strong>关闭</strong>，快捷键会暂停。</p>
        """,
        "lock_h2": "4. 锁定弹窗与替换",
        "lock_body": """
        <h3>Lock Popup（锁定弹窗）</h3>
        <p>在设置 <strong>选项</strong> 中开启 <strong>Lock Popup</strong>，点击窗口外时翻译弹窗 <strong>不会自动关闭</strong> — 例如边对照文档边阅读。</p>
        <p>关闭该选项则点击外部会隐藏弹窗，适合快速查看。</p>
        <h3>替换 (Replace)</h3>
        <p>弹窗上的 <strong>替换</strong>（或“替换”模式快捷键）会用译文 <strong>覆盖</strong> 所选文字，操作前请确认 — 部分软件难以撤销。</p>
        """,
        "update_h2": "5. 更新与卸载",
        "update_body": """
        <p>DirectTrans 会 <strong>自动检查</strong> 新版本；发现后会 <strong>后台下载</strong>，<strong>下次启动</strong> 时应用新版本。也可在设置中点击 <strong>更新</strong> 手动检查。</p>
        <p><strong>卸载：</strong> Windows <em>设置 → 应用 → 已安装的应用</em>，找到 <strong>DirectTrans</strong> 卸载；或从开始菜单运行卸载程序。</p>
        """,
        "trouble_h2": "6. 遇到问题",
        "trouble_body": """
        <div class="grid2">
            <div class="card"><strong>无法翻译</strong> 确认已选中文字；托盘已开启；测试通过或使用 Google Free。</div>
            <div class="card"><strong>弹窗不出现</strong> 再按快捷键；可能与其他软件冲突；检查设置中的快捷键。</div>
            <div class="card"><strong>程序自己退出</strong> 请发送日志文件（见下）并简述操作步骤。</div>
        </div>
        <h3>发送日志</h3>
        <p>在资源管理器地址栏粘贴并回车：</p>
        <p><kbd>%LOCALAPPDATA%\\DirectTrans\\logs</kbd></p>
        <p>示例：<code>C:\\Users\\你的用户名\\AppData\\Local\\DirectTrans\\logs</code> — 附上最新的 <code>.log</code> 文件。</p>
        """,
        "img_settings_cap": "设置窗口 — 选择翻译源与 API 密钥。",
        "img_popup_cap": "按快捷键后的翻译弹窗。",
        "img_hk_cap": "添加或编辑快捷键。",
        "img_hk_manage_cap": "快捷键列表。",
        "footer": "© DirectTrans — 用户指南（离线）。",
        "lightbox_hint": "Esc 关闭 · 点击背景退出",
        "zoom_caption_settings": "DirectTrans 设置 — Nord Snow。",
        "zoom_caption_popup": "翻译弹窗。",
        "zoom_caption_hk": "快捷键对话框。",
        "zoom_caption_hk_m": "管理快捷键。",
    },
    "ja": {
        "html_lang": "ja",
        "title": "DirectTrans — ユーザーガイド",
        "brand_sub": "利用ガイド",
        "lead": "オフラインガイド — 設定の <strong>ユーザーマニュアル</strong> から開きます。画像をクリックで拡大（<kbd>Esc</kbd> で閉じる）。",
        "nav": [
            ("#install", "1. インストール"),
            ("#first-run", "2. 初回起動"),
            ("#daily", "3. 日常の使い方"),
            ("#lock-replace", "4. ポップアップ固定と置換"),
            ("#updates", "5. 更新とアンインストール"),
            ("#help", "6. トラブル"),
        ],
        "h1": "DirectTrans ユーザーガイド",
        "install_h2": "1. インストール",
        "install_body": """
        <ol class="steps">
            <li>リリースページから <strong>DirectTrans Setup</strong> をダウンロードします。</li>
            <li>Setup を実行し、<strong>Next</strong> で進みます。</li>
            <li>最後の画面で <strong>Launch DirectTrans</strong> にチェックを入れたまま <strong>Finish</strong> を押します。</li>
        </ol>
        <p>アプリは <strong>タスクトレイ</strong> で動作します。設定を再度開くには、トレイのアイコンをダブルクリックします。</p>
        """,
        "first_h2": "2. 初回起動",
        "first_body": """
        <p>インストール後、<strong>設定</strong> ウィンドウが開くことが多いです：</p>
        <ol class="steps">
            <li><strong>翻訳ソース</strong>（Provider）を選びます。<strong>Google Free</strong> はキー不要で試せます。</li>
            <li>Gemini・Groq・NVIDIA NIM の場合：<strong>🔗 API キーを取得</strong> からサイトでキーを作成し、<strong>貼り付け</strong>ます（キーは他人に渡さないでください）。</li>
            <li><strong>テスト (Test)</strong> を押し、<span class="pass">成功</span> なら OK です。</li>
            <li>新しいキーを貼ったら <strong>キーを保存</strong> を押します。</li>
        </ol>
        """,
        "api_table_caption": "API キーの取得先",
        "daily_h2": "3. 日常の使い方",
        "daily_body": """
        <ol class="steps">
            <li>翻訳したい文字を選択します。</li>
            <li>ホットキーを押します。初期設定は <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd>（ベトナム語へ）と <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>E</kbd>（英語へ）が多いです。<strong>ホットキー</strong> で変更できます。</li>
            <li><strong>ポップアップ</strong>に訳が表示されます。<strong>コピー</strong> または <strong>置換</strong>（次章）が使えます。</li>
        </ol>
        <p class="note">トレイアイコンがオンである必要があります。トレイメニューで <strong>オフ</strong> にするとホットキーは一時停止します。</p>
        """,
        "lock_h2": "4. ポップアップ固定と置換",
        "lock_body": """
        <h3>Lock Popup</h3>
        <p>設定の <strong>オプション</strong> で <strong>Lock Popup</strong> をオンにすると、外をクリックしても翻訳ウィンドウが <strong>閉じません</strong> — 資料を見比べるときに便利です。</p>
        <p>オフにすると外側クリックで隠れ、ちょっと見る用途向けです。</p>
        <h3>置換 (Replace)</h3>
        <p>ポップアップの <strong>置換</strong>（または置換モードのホットキー）は、選択した文字を訳文で <strong>上書き</strong>します。元に戻せないアプリもあるので注意してください。</p>
        """,
        "update_h2": "5. 更新とアンインストール",
        "update_body": """
        <p>DirectTrans は新しい版を <strong>自動で確認</strong> し、見つかると <strong>バックグラウンドで取得</strong> します。<strong>次回起動</strong> 時に新しい版が適用されます。設定の <strong>更新</strong> から手動確認もできます。</p>
        <p><strong>アンインストール：</strong> Windows の <em>設定 → アプリ → インストール済みのアプリ</em> で <strong>DirectTrans</strong> を削除。スタートメニューのアンインストールがあればそれでも可。</p>
        """,
        "trouble_h2": "6. トラブル",
        "trouble_body": """
        <div class="grid2">
            <div class="card"><strong>翻訳しない</strong> 文字を選択したか、トレイがオンか、テスト成功または Google Free を確認。</div>
            <div class="card"><strong>ポップアップが出ない</strong> ホットキーを再試行。他アプリと競合していないか、設定のホットキーを確認。</div>
            <div class="card"><strong>勝手に終了する</strong> 下記のログを送付し、直前の操作を書いてください。</div>
        </div>
        <h3>ログの送り方</h3>
        <p>エクスプローラーのアドレスバーに貼り付けて Enter：</p>
        <p><kbd>%LOCALAPPDATA%\\DirectTrans\\logs</kbd></p>
        <p>例：<code>C:\\Users\\ユーザー名\\AppData\\Local\\DirectTrans\\logs</code> — 最新の <code>.log</code> を添付。</p>
        """,
        "img_settings_cap": "設定 — ソースと API キー。",
        "img_popup_cap": "ホットキー後の翻訳ポップアップ。",
        "img_hk_cap": "ホットキーの追加・編集。",
        "img_hk_manage_cap": "ホットキー一覧。",
        "footer": "© DirectTrans — ユーザーガイド（オフライン）。",
        "lightbox_hint": "Esc で閉じる · 背景クリックで終了",
        "zoom_caption_settings": "DirectTrans 設定 — Nord Snow。",
        "zoom_caption_popup": "翻訳ポップアップ。",
        "zoom_caption_hk": "ホットキーダイアログ。",
        "zoom_caption_hk_m": "ホットキー管理。",
    },
    "ko": {
        "html_lang": "ko",
        "title": "DirectTrans — 사용 설명서",
        "brand_sub": "사용자 안내",
        "lead": "오프라인 안내 — 설정의 <strong>사용 설명서</strong> 버튼으로 엽니다. 이미지를 클릭하면 확대됩니다 (<kbd>Esc</kbd>로 닫기).",
        "nav": [
            ("#install", "1. 설치"),
            ("#first-run", "2. 첫 실행"),
            ("#daily", "3. 매일 쓰기"),
            ("#lock-replace", "4. 팝업 고정 & 바꾸기"),
            ("#updates", "5. 업데이트 & 제거"),
            ("#help", "6. 문제 해결"),
        ],
        "h1": "DirectTrans 사용 설명서",
        "install_h2": "1. 설치",
        "install_body": """
        <ol class="steps">
            <li>배포 페이지에서 <strong>DirectTrans Setup</strong> 파일을 받습니다.</li>
            <li>Setup을 실행하고 <strong>Next</strong>로 진행합니다.</li>
            <li>마지막 단계에서 <strong>Launch DirectTrans</strong>를 켠 채 <strong>Finish</strong>를 누릅니다.</li>
        </ol>
        <p>앱은 <strong>시스템 트레이</strong>에서 실행됩니다. 설정을 다시 열려면 트레이 아이콘을 더블 클릭하세요.</p>
        """,
        "first_h2": "2. 첫 실행",
        "first_body": """
        <p>설치 직후 <strong>설정</strong> 창이 열리는 경우가 많습니다:</p>
        <ol class="steps">
            <li><strong>번역 소스</strong>(Provider)를 고릅니다. <strong>Google Free</strong>는 키가 필요 없어 빠르게 써 볼 수 있습니다.</li>
            <li>Gemini, Groq, NVIDIA NIM: <strong>🔗 API 키 받기</strong>로 사이트에서 키를 만든 뒤 <strong>붙여넣기</strong> 하세요(키를 공유하지 마세요).</li>
            <li><strong>테스트</strong>를 눌러 <span class="pass">성공</span>이면 됩니다.</li>
            <li>새 키를 붙였으면 <strong>키 저장</strong>을 누르세요.</li>
        </ol>
        """,
        "api_table_caption": "API 키 받는 곳",
        "daily_h2": "3. 매일 쓰기",
        "daily_body": """
        <ol class="steps">
            <li>번역할 글자를 드래그해 선택합니다.</li>
            <li>단축키를 누릅니다. 기본값은 보통 <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd>(베트남어로)와 <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>E</kbd>(영어로)입니다. <strong>단축키</strong>에서 바꿀 수 있습니다.</li>
            <li><strong>팝업</strong>에 번역이 보입니다. <strong>복사</strong> 또는 <strong>바꾸기</strong>(4절)를 사용하세요.</li>
        </ol>
        <p class="note">트레이 아이콘이 켜져 있어야 합니다. 트레이 메뉴에서 <strong>끄기</strong>를 선택하면 단축키가 잠시 멈춥니다.</p>
        """,
        "lock_h2": "4. 팝업 고정 & 바꾸기",
        "lock_body": """
        <h3>Lock Popup</h3>
        <p>설정 <strong>옵션</strong>에서 <strong>Lock Popup</strong>을 켜면 바깥을 클릭해도 번역 창이 <strong>사라지지 않습니다</strong> — 문서와 나란히 읽을 때 유용합니다.</p>
        <p>끄면 바깥 클릭 시 팝업이 숨겨져 잠깐만 볼 때 좋습니다.</p>
        <h3>바꾸기 (Replace)</h3>
        <p>팝업의 <strong>바꾸기</strong>(또는 바꾸기 모드 단축키)는 선택한 글을 번역문으로 <strong>덮어씁니다</strong>. 실행 전에 확인하세요 — 되돌리기 어려운 앱이 있습니다.</p>
        """,
        "update_h2": "5. 업데이트 & 제거",
        "update_body": """
        <p>DirectTrans는 새 버전을 <strong>자동으로 확인</strong>하고, 있으면 <strong>백그라운드에서 받습니다</strong>. <strong>다음 실행</strong> 때 새 버전이 적용됩니다. 설정의 <strong>업데이트</strong>로 수동 확인도 가능합니다.</p>
        <p><strong>제거:</strong> Windows <em>설정 → 앱 → 설치된 앱</em>에서 <strong>DirectTrans</strong> 제거. 시작 메뉴의 제거 항목이 있으면 그것도 됩니다.</p>
        """,
        "trouble_h2": "6. 문제 해결",
        "trouble_body": """
        <div class="grid2">
            <div class="card"><strong>번역이 안 됨</strong> 글자를 선택했는지, 트레이가 켜졌는지, 테스트 통과 또는 Google Free를 확인하세요.</div>
            <div class="card"><strong>팝업이 안 뜸</strong> 단축키를 다시 누르고, 다른 프로그램과 충돌 여부·설정의 단축키를 확인하세요.</div>
            <div class="card"><strong>앱이 혼자 꺼짐</strong> 아래 로그를 보내고 직전에 한 일을 짧게 적어 주세요.</div>
        </div>
        <h3>로그 보내기</h3>
        <p>파일 탐색기 주소창에 붙여 넣고 Enter:</p>
        <p><kbd>%LOCALAPPDATA%\\DirectTrans\\logs</kbd></p>
        <p>예: <code>C:\\Users\\사용자이름\\AppData\\Local\\DirectTrans\\logs</code> — 가장 최근 <code>.log</code> 파일을 첨부하세요.</p>
        """,
        "img_settings_cap": "설정 — 소스와 API 키.",
        "img_popup_cap": "단축키 후 번역 팝업.",
        "img_hk_cap": "단축키 추가·편집.",
        "img_hk_manage_cap": "단축키 목록.",
        "footer": "© DirectTrans — 사용자 안내(오프라인).",
        "lightbox_hint": "Esc 닫기 · 배경 클릭",
        "zoom_caption_settings": "DirectTrans 설정 — Nord Snow.",
        "zoom_caption_popup": "번역 팝업.",
        "zoom_caption_hk": "단축키 대화상자.",
        "zoom_caption_hk_m": "단축키 관리.",
    },
}

API_ROWS = """
<tr><td><strong>Google Gemini</strong></td><td><a href="https://aistudio.google.com/app/apikey" target="_blank" rel="noopener">aistudio.google.com/app/apikey</a></td></tr>
<tr><td><strong>GroqCloud</strong></td><td><a href="https://console.groq.com/keys" target="_blank" rel="noopener">console.groq.com/keys</a></td></tr>
<tr><td><strong>NVIDIA NIM</strong></td><td><a href="https://build.nvidia.com/settings/api-keys" target="_blank" rel="noopener">build.nvidia.com/settings/api-keys</a></td></tr>
"""

SECTION_IDS = {
    "vi": {
        "install": "cai-dat",
        "first": "lan-dau",
        "daily": "hang-ngay",
        "lock": "lock-replace",
        "update": "cap-nhat",
        "trouble": "loi",
    },
}


def _load_shell() -> tuple[str, str, str]:
    with open(SHELL_PATH, encoding="utf-8") as f:
        raw = f.read()
    m = re.search(r"(<style>.*?</style>)", raw, re.DOTALL)
    if not m:
        raise RuntimeError("Could not find <style> in user_manual.html")
    style = m.group(1)
    m2 = re.search(r"(<script>.*?</script>)\s*</body>", raw, re.DOTALL)
    if not m2:
        raise RuntimeError("Could not find <script> in user_manual.html")
    script = m2.group(1)
    return style, script, raw


def _img_prefix(lang: str) -> str:
    return f"manual/{lang}"


def build_lang(lang: str, style: str, script: str) -> str:
    c = COPY[lang]
    ids = SECTION_IDS.get(lang, {})
    install_id = ids.get("install", "install")
    first_id = ids.get("first", "first-run")
    daily_id = ids.get("daily", "daily")
    lock_id = ids.get("lock", "lock-replace")
    update_id = ids.get("update", "updates")
    trouble_id = ids.get("trouble", "help")

    pref = _img_prefix(lang)
    nav_html = "\n".join(f'        <a href="{href}">{label}</a>' for href, label in c["nav"])

    return f"""<!DOCTYPE html>
<html lang="{c["html_lang"]}">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{c["title"]}</title>
    {style}
</head>
<body>
<div class="shell">
    <nav class="toc" aria-label="TOC">
        <div class="toc-brand">DirectTrans<small>{c["brand_sub"]}</small></div>
{nav_html}
    </nav>

    <main>
        <h1>{c["h1"]}</h1>
        <p class="lead">{c["lead"]}</p>

        <h2 id="{install_id}">{c["install_h2"]}</h2>
        {c["install_body"].strip()}

        <h2 id="{first_id}">{c["first_h2"]}</h2>
        <div class="media-row">
            <div class="media-body">
                {c["first_body"].strip()}
                <table class="compact">
                    <caption style="caption-side:top;text-align:left;font-weight:600;margin-bottom:6px">{c["api_table_caption"]}</caption>
                    <thead><tr><th>Provider</th><th>Link</th></tr></thead>
                    <tbody>
                        {API_ROWS.strip()}
                    </tbody>
                </table>
            </div>
            <aside class="media-side">
                <figure class="media-figure">
                    <button type="button" class="thumb-btn js-lightbox" data-caption="{c["zoom_caption_settings"]}">
                        <img src="{pref}/screenshot_settings.png" alt="{c["img_settings_cap"]}" />
                        <span class="zoom-badge" aria-hidden="true">🔍</span>
                    </button>
                    <figcaption>{c["img_settings_cap"]}</figcaption>
                </figure>
            </aside>
        </div>

        <h2 id="{daily_id}">{c["daily_h2"]}</h2>
        <div class="media-row">
            <div class="media-body">
                {c["daily_body"].strip()}
            </div>
            <aside class="media-side media-stack">
                <figure class="media-figure">
                    <button type="button" class="thumb-btn js-lightbox" data-caption="{c["zoom_caption_popup"]}">
                        <img src="{pref}/screenshot_popup.png" alt="{c["img_popup_cap"]}" />
                        <span class="zoom-badge" aria-hidden="true">🔍</span>
                    </button>
                    <figcaption>{c["img_popup_cap"]}</figcaption>
                </figure>
                <figure class="media-figure">
                    <button type="button" class="thumb-btn js-lightbox" data-caption="{c["zoom_caption_hk"]}">
                        <img src="{pref}/screenshot_hotkey_dialog.png" alt="{c["img_hk_cap"]}" />
                        <span class="zoom-badge" aria-hidden="true">🔍</span>
                    </button>
                    <figcaption>{c["img_hk_cap"]}</figcaption>
                </figure>
            </aside>
        </div>

        <h2 id="{lock_id}">{c["lock_h2"]}</h2>
        {c["lock_body"].strip()}

        <h2 id="{update_id}">{c["update_h2"]}</h2>
        {c["update_body"].strip()}

        <h2 id="{trouble_id}">{c["trouble_h2"]}</h2>
        {c["trouble_body"].strip()}

        <footer>{c["footer"]}</footer>
    </main>
</div>

<div id="lightbox" class="lightbox" role="dialog" aria-modal="true" aria-label="Zoom" hidden>
    <div class="lightbox-backdrop js-lightbox-close" tabindex="-1"></div>
    <p class="lightbox-hint"><kbd>Esc</kbd> {c["lightbox_hint"]}</p>
    <div class="lightbox-panel">
        <img id="lightbox-img" src="" alt="" />
        <p id="lightbox-cap" class="lightbox-cap"></p>
    </div>
</div>

{script}
</body>
</html>
"""


def main() -> int:
    style, script, _ = _load_shell()
    for lang in LANGS:
        html = build_lang(lang, style, script)
        out = os.path.join(ASSETS, f"user_manual.{lang}.html")
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write(html)
        print("Wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())