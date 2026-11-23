"""
updater.py - Check for new versions via GitHub Releases API.
If a newer version is found, prompts the user and opens the browser to download.
"""

import logging
import re
import time
import threading
from datetime import datetime, timedelta

import requests

from constants import APP_VERSION, GITHUB_REPO, GITHUB_RELEASES_URL

GITHUB_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"


def _parse_version(tag: str) -> tuple:
    """Parse version tag like 'v2.0.19' or 'v2.0.19-beta.1' into a comparable tuple.

    Final releases sort higher than pre-releases with the same core version:
    v2.0.18 < v2.0.19-beta.1 < v2.0.19-beta.2 < v2.0.19.
    """
    cleaned = (tag or "").strip().lstrip("vV")
    # Strip build metadata (+...)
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
    """Fetch latest release info from GitHub API. Returns dict with 'tag' and 'name', or None."""
    try:
        resp = requests.get(GITHUB_API_URL, timeout=10, headers={
            'Accept': 'application/vnd.github.v3+json'
        })
        if resp.status_code == 200:
            data = resp.json()
            if not isinstance(data, dict):
                logging.warning("GitHub API returned non-object JSON")
                return None
            return {
                'tag': data.get('tag_name', ''),
                'name': data.get('name', ''),
                'body': data.get('body', ''),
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


def _run_update_check(_root, config, force: bool = False, on_finish=None):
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

        latest_tag = release['tag']
        if not latest_tag:
            finish_status, finish_value = "error", "invalid_tag"
            return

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
            _show_update_dialog(_root, config, latest_tag, release.get('name', ''))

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


def check_for_updates_in_background(_root, config, force: bool = False, on_finish=None):
    """Run update check on a background thread. Shows dialog on main thread if update found."""

    def _check():
        _run_update_check(_root, config, force=force, on_finish=on_finish)

    thread = threading.Thread(target=_check, daemon=True)
    thread.start()


def schedule_daily_update_check(schedule_ms, config, hour: int = 9, minute: int = 0):
    """Schedule the next automatic update check at local hour:minute (default 9:00 AM)."""

    def _tick():
        check_for_updates_in_background(None, config, force=False)
        schedule_daily_update_check(schedule_ms, config, hour=hour, minute=minute)

    delay = ms_until_next_local_time(hour, minute)
    logging.info("Next scheduled update check in %d ms (at %02d:%02d local)", delay, hour, minute)
    schedule_ms(delay, _tick)
