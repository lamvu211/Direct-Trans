# DirectTrans

Windows background app (system tray): select text in any application, press a global hotkey to translate via AI or Google Translate, then show a popup or replace the selection in place (RTF-aware).

**User guide (v3.x):** [docs/USER_MANUAL.md](docs/USER_MANUAL.md)

---

## Install

### Recommended: Windows Installer (`DirectTrans-Setup_v3.1.16.exe`)

1. Run **`DirectTrans-Setup_v<version>.exe`** from [Releases](https://github.com/lamvu211/Direct-Trans/releases) (example build: `DirectTrans-Setup_v3.1.16.exe`). This is the **only executable you need** for normal installation.
2. **Per-user install (no Administrator / UAC):** Inno Setup installs to `%LOCALAPPDATA%\Programs\DirectTrans` with `PrivilegesRequired=lowest`. Layout uses `dtlauncher.exe`, `current.json`, and versioned `generations\<gen>\DirectTrans.exe`.
3. **Finish wizard:** the **Launch DirectTrans** checkbox is **on by default**; leave it checked to start the app after install (or launch later from Start Menu → **DirectTrans**).
4. Start Menu: **DirectTrans** and **Uninstall DirectTrans**; Desktop shortcut checked by default on fresh installs and upgrades (`desktopicon`).
5. On first run, a **LOADING…** screen appears, then **Settings** opens — set your provider/API key (if needed) and hotkeys. See [docs/USER_MANUAL.md](docs/USER_MANUAL.md).
6. The app stays in the **system tray**. Double-click the tray icon or right-click → **Settings**.
7. **Config:** `%LOCALAPPDATA%\DirectTrans\config.json`. API keys are stored with **Windows DPAPI** (`dpapi:` prefix). **Logs:** `%LOCALAPPDATA%\DirectTrans\logs\directtrans.log` (and related files in `logs\`). Do not share config or logs publicly.
8. Upgrading from v2: legacy `config.json` beside an old portable exe or under `%APPDATA%\DirectTrans\` is **migrated automatically** to LocalAppData with backups and encrypted keys preserved.

### Installer vs portable (`DirectTrans_v*.exe`)

| Feature | Installer (`DirectTrans-Setup_v*.exe`) — **recommended** | Portable (`DirectTrans_v*.exe`) |
| --- | --- | --- |
| **Install location** | `%LOCALAPPDATA%\Programs\DirectTrans` | Any folder you choose |
| **Start Menu / uninstall** | Yes (Windows **Installed apps**; user data kept unless you opt in on uninstall) | Manual shortcut / delete files |
| **Windows autostart** | `HKCU\...\Run` → `dtlauncher.exe --windows-autostart` when enabled in Settings | `HKCU\...\Run` → portable exe path when enabled |
| **Background auto-update** | Download in background; verify `release-manifest.json` + `SHA256SUMS.txt`; apply on **Restart to update** or **next launch** (not when you **Quit** only) | No `dtlauncher` generation rollback path |
| **Config & logs** | `%LOCALAPPDATA%\DirectTrans\` | Same (v3 migrates old beside-exe `config.json` on startup) |

> Starting a new build while DirectTrans is running stops the old process (single instance).

---

## Translation providers (v3.x)

Five providers. **Default provider: Gemini** (`translation_provider` default in config).

| Provider | API key required | Get a key (do not paste real keys into docs or chat) |
| --- | --- | --- |
| **Gemini** | Yes | [Google AI Studio](https://aistudio.google.com/app/apikey) |
| **GroqCloud** | Yes | [Groq Console](https://console.groq.com/keys) |
| **Cohere** | Yes | [Cohere dashboard](https://dashboard.cohere.com/api-keys) |
| **Deepseek (paid)** | Yes | [DeepSeek platform](https://platform.deepseek.com/api_keys) |
| **Google Free** | No | Uses Google Translate–style endpoint (no key) |

In Settings, **Get API key** opens the URL for the selected provider. Use **Load Models**, **Test**, and **Save Key** as described in the user manual.

---

## Default hotkeys

Out-of-the-box shortcuts (editable in Settings → Hotkeys):

| Shortcut | Target language | Mode |
| --- | --- | --- |
| `Ctrl+Shift+V` | Vietnamese (`vi`) | **Popup** |
| `Ctrl+Shift+E` | English (`en`) | **Popup** |

**Popup** shows the result window; **Replace** (hotkey mode) replaces the selection without opening the popup.

---

## UI overview

### Settings

Single screen: UI language (Vietnamese, English, Korean, Chinese, Japanese), theme, translation provider, API key and model, hotkeys, Windows startup, update status, **User manual**, Feedback.

**Themes:** Midnight Gold, Aurora Glass, Rose Champagne, Nord Snow.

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

### Translation popup

After a **Popup** hotkey: translated text, theme, font color/size, **Lock Popup** toggle (keep the same window open for the next translation; popup stays across outside clicks/Esc when locked), **Copy** / **Replace**.

![Translation popup](src/assets/screenshot_popup.png)

### Updates

On startup (and on a daily schedule), the app checks [GitHub Releases](https://github.com/lamvu211/Direct-Trans/releases/latest). New installers download **in the background**. When ready, you get **Restart to update** or **Later** — updates apply on restart or the **next** launch, **not** by choosing **Quit** alone. Snooze affects automatic checks only.

### System tray

Pause/resume translation, Settings, Quit.

---

## Quick start

1. Select text in any app.
2. Press a configured hotkey (defaults above).
3. **Popup:** read, Copy, or Replace. **Replace hotkey:** in-place replace.

Details: [docs/USER_MANUAL.md](docs/USER_MANUAL.md) or **User manual** in Settings (`src/assets/user_manual.html` in the app bundle).

---

## Troubleshooting

If the app does not translate, crashes, or misbehaves, check **`%LOCALAPPDATA%\DirectTrans\logs\directtrans.log`** and send that file (via **Feedback** in Settings when possible). See the user manual **Xử lý sự cố** section.

---

## Project layout (development)

```text
direct-trans/
├── src/
│   ├── bootstrap.py
│   ├── main.py
│   ├── config.py            # %LOCALAPPDATA%\DirectTrans\config.json, DPAPI keys
│   ├── provider_registry.py # five providers (v3.x)
│   ├── translator.py
│   └── ui/qt/
├── installer/directtrans.iss
├── tests/
└── requirements.txt
```

### Run from source

```bash
pip install -r requirements.txt
python src/main.py
```

### Build

Per-user installer (recommended): `scripts\build_installer.ps1` on the main app repo. Portable exe: `build.bat` → `dist\DirectTrans_v<version>.exe`.

### Tests

```bash
python -m pytest tests/ -q
```

Public repo policy: [docs/PUBLIC_REPO.md](docs/PUBLIC_REPO.md).

---

## License

[MIT License](LICENSE)