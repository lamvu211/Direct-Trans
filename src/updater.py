"""
updater.py - Check for new versions via GitHub Releases API (stable only, auto background download).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timedelta

import requests

from constants import APP_VERSION, GITHUB_REPO, GITHUB_RELEASES_URL
from update_service import (
    UpdateService,
    is_stable_tag,
    validate_https_allowlist_url,
)

GITHUB_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"


def _parse_version(tag: str) -> tuple:
    """Parse version tag like 'v2.0.19' or 'v2.0.19-beta.1' into a comparable tuple.

    Final releases sort higher than pre-releases with the same core version:
    v2.0.18 < v2.0.19-beta.1 < v2.0.19-beta.2 < v2.0.19.
    """
    cleaned = (tag or "").strip().lstrip("vV")
    cleaned = cleaned.split("+", 1)[0]
    core_str, _, pre_str = cleaned.partition("-")

    core_parts = []
    for p in core_str.split("."):
        m = re.match(r"^(\d+)", p.strip())
        core_parts.append(int(m.group(1)) if m else 0)
    core = tuple(core_parts) if core_parts else (0,)

    if not pre_str:
        return (core, 1, ())

    pre_parts = []
    for token in re.split(r"[.\-]", pre_str):
        if not token:
            continue
        if token.isdigit():
            pre_parts.append((0, int(token)))
        else:
            pre_parts.append((1, token.lower()))
    return (core, 0, tuple(pre_parts))


def _fetch_latest_version() -> dict | None:
    """Fetch latest stable release info from GitHub API under HTTPS + allowlist."""
    ok, host, err = validate_https_allowlist_url(GITHUB_API_URL)
    if not ok:
        logging.warning("Blocked update API URL (%s): %s", err, GITHUB_API_URL)
        return None
    try:
        resp = requests.get(
            GITHUB_API_URL,
            timeout=10,
            headers={"Accept": "application/vnd.github.v3+json"},
            allow_redirects=False,
        )
        if resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("Location", "")
            ok_loc, loc_host, loc_err = validate_https_allowlist_url(loc)
            if not ok_loc:
                logging.warning("Blocked redirect host (%s): %s", loc_err, loc)
                return None
            host = loc_host
            resp = requests.get(
                loc,
                timeout=10,
                headers={"Accept": "application/vnd.github.v3+json"},
                allow_redirects=False,
            )
        if resp.status_code == 200:
            data = resp.json()
            if not isinstance(data, dict):
                logging.warning("GitHub API returned non-object JSON")
                return None
            if data.get("draft") or data.get("prerelease"):
                logging.info("Ignoring non-stable release from /releases/latest")
                return None
            tag = data.get("tag_name", "")
            if tag and not is_stable_tag(tag):
                logging.info("Ignoring pre-release tag %s", tag)
                return None
            return {
                "tag": tag,
                "name": data.get("name", ""),
                "body": data.get("body", ""),
                "assets": data.get("assets") if isinstance(data.get("assets"), list) else None,
                "prerelease": bool(data.get("prerelease", False)),
                "draft": bool(data.get("draft", False)),
                "final_host": host,
            }
        logging.warning("GitHub API returned status %d", resp.status_code)
    except requests.RequestException as e:
        logging.warning("Failed to check for updates: %s", e)
    return None


def _should_prompt(config, force: bool = False) -> bool:
    """Snooze applies only to automatic checks (startup / 9:00 AM)."""
    if force:
        return True
    snooze_until = config.get_snooze_until()
    if snooze_until > 0 and time.time() < snooze_until:
        logging.info("Update check snoozed until %s", time.ctime(snooze_until))
        return False
    return True


def ms_until_next_local_time(hour: int, minute: int = 0) -> int:
    """Milliseconds until the next occurrence of hour:minute (local time)."""
    now = datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now >= target:
        target += timedelta(days=1)
    delta = target - now
    return max(0, int(delta.total_seconds() * 1000))


def _show_update_dialog(_root, config, latest_tag: str, release_name: str):
    from ui.qt.updater_dialog import show_update_dialog

    show_update_dialog(config, latest_tag, release_name)


def _show_update_ready_dialog(config, ready_version: str, on_restart=None):
    from ui.qt.updater_dialog import show_update_ready_dialog

    show_update_ready_dialog(config, ready_version, on_restart=on_restart)


def _dispatch_on_finish(on_finish, status: str, value: str) -> None:
    if not on_finish:
        return
    try:
        from ui.qt.dispatch import run_on_main

        run_on_main(lambda: on_finish(status, value))
    except Exception:
        try:
            on_finish(status, value)
        except Exception:
            pass


def _run_update_check(
    _root,
    config,
    force: bool = False,
    on_finish=None,
    update_service: UpdateService | None = None,
    on_restart_to_update=None,
):
    finish_status = "error"
    finish_value = "unknown"
    try:
        if not _should_prompt(config, force=force):
            finish_status, finish_value = "snoozed", ""
            return

        release = _fetch_latest_version()
        if not release:
            finish_status, finish_value = "error", "network"
            return

        latest_tag = release.get("tag", "")
        if not latest_tag:
            finish_status, finish_value = "error", "invalid_tag"
            return

        # Full v3 flow when release contains assets
        if isinstance(release.get("assets"), list):
            svc = update_service or UpdateService(config)
            res = svc.process_release_payload(
                release,
                force=force,
                auto_download=True,
                api_host=str(release.get("final_host", "api.github.com")),
            )
            finish_status = res.get("status", "error")
            finish_value = res.get("value", "")
            if finish_status == "ready" and update_service is None:
                def _show_ready():
                    _show_update_ready_dialog(config, finish_value, on_restart=on_restart_to_update)

                try:
                    from ui.qt.dispatch import run_on_main

                    run_on_main(_show_ready)
                except Exception:
                    pass
            return

        # Legacy mock payload path (tests without release assets)
        current = _parse_version(APP_VERSION)
        latest = _parse_version(latest_tag)

        if latest <= current:
            logging.info("App is up to date (current=%s, latest=%s)", APP_VERSION, latest_tag)
            finish_status, finish_value = "up_to_date", APP_VERSION
            return

        if config.is_version_skipped(latest_tag) and not force:
            logging.info("Version %s is skipped until reminder expires", latest_tag)
            finish_status, finish_value = "skipped", latest_tag
            return

        logging.info("New version available: %s (current: %s)", latest_tag, APP_VERSION)
        finish_status, finish_value = "update_available", latest_tag

        def _show():
            _show_update_dialog(_root, config, latest_tag, release.get("name", ""))

        try:
            from ui.qt.dispatch import run_on_main

            run_on_main(_show)
        except Exception:
            if _root and hasattr(_root, "after"):
                _root.after(0, _show)
    except Exception as e:
        logging.warning("Unexpected error during update check: %s", e)
        finish_status, finish_value = "error", str(e)
    finally:
        if on_finish is not None:
            _dispatch_on_finish(on_finish, finish_status, finish_value)


def check_for_updates_in_background(
    _root,
    config,
    force: bool = False,
    on_finish=None,
    update_service: UpdateService | None = None,
    on_restart_to_update=None,
):
    """Run update check (and auto background download) on a background thread."""

    def _check():
        _run_update_check(
            _root,
            config,
            force=force,
            on_finish=on_finish,
            update_service=update_service,
            on_restart_to_update=on_restart_to_update,
        )

    thread = threading.Thread(target=_check, daemon=True)
    thread.start()


def schedule_daily_update_check(
    schedule_ms,
    config,
    hour: int = 9,
    minute: int = 0,
    update_service: UpdateService | None = None,
    on_restart_to_update=None,
):
    """Schedule the next automatic update check at local hour:minute (default 9:00 AM)."""

    def _tick():
        check_for_updates_in_background(
            None,
            config,
            force=False,
            update_service=update_service,
            on_restart_to_update=on_restart_to_update,
        )
        schedule_daily_update_check(
            schedule_ms,
            config,
            hour=hour,
            minute=minute,
            update_service=update_service,
            on_restart_to_update=on_restart_to_update,
        )

    delay = ms_until_next_local_time(hour, minute)
    logging.info("Next scheduled update check in %d ms (at %02d:%02d local)", delay, hour, minute)
    schedule_ms(delay, _tick)
