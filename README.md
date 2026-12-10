# DirectTrans

Windows background app (system tray): select text in any application, press a global hotkey to translate via AI or Google Translate, then show a popup or replace the selection in place (RTF-aware).

---

## Install

### Recommended: Windows Installer (`DirectTrans-Setup_v3.0.0.exe`)

1. Run **`dist\DirectTrans-Setup_v3.0.0.exe`** (or download `DirectTrans-Setup_v<version>.exe` from [Releases](https://github.com/lamvu211/Direct-Trans/releases)). This is the **only executable you need to run** for normal installation.
2. Per-user Inno Setup 6 installer (no admin/UAC required). Installs into `%LOCALAPPDATA%\Programs\DirectTrans` using a launcher + versioned generation layout (`dtlauncher.exe`, `current.json`, and `generations\<gen>\DirectTrans.exe`).
3. Creates Start Menu shortcuts (`DirectTrans`, `Uninstall DirectTrans`) and optionally a Desktop icon. Launching via `dtlauncher.exe` enables Windows autostart (`HKCU\...\Run` pointing to `dtlauncher.exe`) and background auto-update (checks GitHub Releases, verifies `release-manifest.json` + `SHA256SUMS.txt`, and applies staged updates on **Restart to update** or next launch with automatic rollback recovery).
4. On first run, a **LOADING…** progress screen appears, then **Settings** opens automatically — configure your API key and hotkeys (see **User manual** in the app).
5. The app minimizes to the **system tray**. Double-click the tray icon or right-click → **Settings** to open Settings again.
6. Configuration is stored in `%LOCALAPPDATA%\DirectTrans\config.json` and logs in `%LOCALAPPDATA%\DirectTrans\` (do not share these files — they may contain personal metadata). Any existing v2 `config.json` (beside an older exe or in `%APPDATA%\DirectTrans\`) is automatically migrated with backups and DPAPI API keys preserved.

### Installer vs Portable (`DirectTrans_v*.exe`)

| Feature | Installer (`DirectTrans-Setup_v3.0.0.exe`) — **Recommended** | Portable (`DirectTrans_v*.exe`) |
| --- | --- | --- |
| **Where to find** | `dist\DirectTrans-Setup_v3.0.0.exe` | `dist\archive\` (after build/cleanup) or built via `.\build.bat` |
| **Install location** | `%LOCALAPPDATA%\Programs\DirectTrans` (`dtlauncher.exe` + `generations\`) | Any fixed folder you choose (e.g. `C:\Apps\DirectTrans\`) |
| **Start Menu / Uninstall** | Start Menu shortcuts + Windows **Installed apps** uninstaller (preserves user data by default) | None (manual shortcut / delete exe) |
| **Windows autostart** | `HKCU\...\Run` launches `dtlauncher.exe --windows-autostart` | `HKCU\...\Run` launches the portable exe directly |
| **Background auto-update** | Full background download, SHA-256 verification, restart/next-launch apply via `dtlauncher.exe`, and rollback pair | Not managed by `dtlauncher.exe` generation rollback |
| **Config & logs** | `%LOCALAPPDATA%\DirectTrans\` (auto-migrated from v2 portable/Roaming) | `%LOCALAPPDATA%\DirectTrans\` (v3 migrates legacy beside-exe `config.json` on startup) |

> If you launch a new build while an old instance is running, the old process is stopped so the new one takes over (single instance).

---

## UI overview

### Settings

Single screen: **UI language** (Vietnamese, English, Korean, Chinese, Japanese), **theme** picker, translation provider (10 providers: Gemini / GroqCloud / NVIDIA NIM / Google Free / OpenAI / Anthropic / DeepSeek / OpenRouter / Mistral / Together AI), API key and model, hotkeys, Windows startup, background update status/restart, User manual, and Feedback.

**Themes (four options):** Midnight Gold (dark gold), Aurora Glass (dark glass), Rose Champagne (light rose), and **Nord Snow** (light frost / Nord-inspired palette with blue accent). Theme applies to Settings and the translation popup.

Click thumbnails below for full-size shots, or expand each theme. Screenshots in this repo are generic UI review assets — see [docs/PUBLIC_REPO.md](docs/PUBLIC_REPO.md).

<table>
  <tr>
    <td align="center" width="25%">
      <a href="docs/ui-review/screenshots/settings_midnight_gold.png"><img src="docs/ui-review/screenshots/settings_midnight_gold.png" width="200" alt="Midnight Gold" /></a><br>Midnight Gold
    </td>
    <td align="center" width="25%">
      <a href="docs/ui-review/screenshots/settings_aurora_glass.png"><img src="docs/ui-review/screenshots/settings_aurora_glass.png" width="200" alt="Aurora Glass" /></a><br>Aurora Glass
    </td>
    <td align="center" width="25%">
      <a href="docs/ui-review/screenshots/settings_rose_champagne.png"><img src="docs/ui-review/screenshots/settings_rose_champagne.png" width="200" alt="Rose Champagne" /></a><br>Rose Champagne
    </td>
    <td align="center" width="25%">
      <a href="docs/ui-review/screenshots/settings_nord_snow.png"><img src="docs/ui-review/screenshots/settings_nord_snow.png" width="200" alt="Nord Snow" /></a><br>Nord Snow
    </td>
  </tr>
</table>

<details>
<summary>🔍 Midnight Gold</summary>
<img src="docs/ui-review/screenshots/settings_midnight_gold.png" alt="Midnight Gold — Settings" />
</details>
<details>
<summary>🔍 Aurora Glass</summary>
<img src="docs/ui-review/screenshots/settings_aurora_glass.png" alt="Aurora Glass — Settings" />
</details>
<details>
<summary>🔍 Rose Champagne</summary>
<img src="docs/ui-review/screenshots/settings_rose_champagne.png" alt="Rose Champagne — Settings" />
</details>
<details>
<summary>🔍 Nord Snow</summary>
<img src="docs/ui-review/screenshots/settings_nord_snow.png" alt="Nord Snow — Settings" />
</details>

### Translation popup

Shown after a **Popup** hotkey: translated text, theme, font color/size, **🔒 Lock** toggle (keeps the popup open across outside clicks, Esc, and Replace, reusing the same window for the next translation), **Copy** / **Replace**.

![Translation popup](src/assets/screenshot_popup.png)

### System tray

Menu: pause/resume translation, open Settings, Quit.

---

## Quick start

1. **Select** text in Word, a browser, chat, etc.
2. Press your assigned **hotkey** (defaults often include Popup → Vietnamese / English).
3. **Popup:** read the result, Copy or Replace. **Replace hotkey:** replaces text without opening the popup.

For API keys, Test/Save key, hotkey management, and popup options, open **User manual** in Settings or see `src/assets/user_manual.html`.

---

## Project layout (development)

```text
direct-trans/
├── src/
│   ├── bootstrap.py         # PyInstaller entry (exe): Win32 loading → import app
│   ├── main.py              # App logic; use `python src/main.py` in dev
│   ├── win32_startup_splash.py
│   ├── config.py            # config.json, API keys (DPAPI)
│   ├── translator.py        # Gemini, Groq, NVIDIA NIM, Google Free
│   ├── hotkey_manager.py    # RegisterHotKey (Windows)
│   ├── clipboard_util.py    # Copy / replace RTF
│   ├── process_util.py      # Kill stale DirectTrans processes
│   ├── assets/              # icon, user_manual.html, screenshots
│   └── ui/qt/               # Settings, popup, themes, startup_splash
├── tests/
├── scripts/                 # capture_* (review assets — see PUBLIC_REPO.md)
├── DirectTrans.spec         # PyInstaller (name follows APP_VERSION in constants.py)
├── build.bat
├── CHANGELOG.md
└── requirements.txt
```

### Run from source

```bash
pip install -r requirements.txt
python src/main.py
```

### Build installer & executable

Build the recommended per-user Windows installer (`Inno Setup 6` + `PyInstaller`):

```powershell
.\scripts\build_installer.ps1
```

Outputs in `dist\`:
- **`DirectTrans-Setup_v<version>.exe`** — primary installer for users
- `release-manifest.json` and `SHA256SUMS.txt` — release metadata and checksums
- `DirectTrans_v<version>.exe` (portable/app payload) and `dtlauncher_v<version>.exe` (installer launcher gate)

To build only the standalone portable executable:

```cmd
.\build.bat
```

Output: `dist\DirectTrans_v<version>.exe` (version from `src/constants.py` and `DirectTrans.spec`).

### Tests

```bash
python -m pytest tests/ -q
```

Documentation screenshots:

```bash
python scripts/capture_ui_screenshots.py    # docs/ui-review — review before committing images
python scripts/capture_manual_assets.py     # src/assets — do not commit if captured with your real config
python scripts/capture_readme_settings.py   # local only → src/assets/readme/ (gitignored)
```

Public repo policy: [docs/PUBLIC_REPO.md](docs/PUBLIC_REPO.md).

---

## License

[MIT License](LICENSE)
