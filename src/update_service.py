"""update_service.py — DirectTrans v3 background update check, verify, staging, and apply API.

Implements v3.0.0-app-update-spec.md & v3.0.0-update-contract.md (B0–B1, §2, §5, §6):
- GitHub Releases (/releases/latest), stable-only, HTTPS + strict host allowlist.
- Pre-download protocol/schema/quarantine gate using release-manifest.json + SHA256SUMS.txt.
- Automatic background download to .part with Range resume, 3 retries (5s/30s/120s), <300 MB cap.
- Persist `ready` + `apply_on_next_start=true` in updates/state.json (bulletin only; active.json is authority).
- Re-verify staged artifacts (containment, manifest, SHA256SUMS.txt, size, protocol gate) before execute.
- Restart / next-launch apply spawns temp coordinator copy; Quit never applies or relaunches.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import logging
import os
import re
import shutil
import sys
import threading
import time
from typing import Callable
from urllib.parse import urlparse

import requests

from constants import (
    APP_PROTOCOL,
    APP_VERSION,
    CONFIG_SCHEMA,
    GITHUB_REPO,
    LAUNCHER_PROTOCOL,
)
from launch_health import (
    close_win32_handle,
    compute_sha256_from_handle,
    get_final_path,
    get_final_path_from_handle,
    is_quarantined,
    open_read_locked_file,
    read_json_object,
    resolve_data_dir,
    resolve_updates_dir,
    update_state_bulletin,
    utc_now_iso,
    write_json_atomic,
)

ALLOWED_UPDATE_HOSTS = frozenset(
    {
        "github.com",
        "api.github.com",
        "release-assets.githubusercontent.com",
    }
)
MAX_SETUP_BYTES = 300 * 1024 * 1024  # Spec §5.2: < 300 MB
MAX_META_BYTES = 2 * 1024 * 1024
RETRY_BACKOFFS = (5.0, 30.0, 120.0)
DISK_SAFETY_MARGIN_BYTES = 32 * 1024 * 1024
DEFAULT_GITHUB_LATEST_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_CHECKSUM_LINE_RE = re.compile(r"^\s*([0-9a-fA-F]{64})\s+[* ]?(.+?)\s*$")


def normalize_version(tag: str | None) -> str:
    cleaned = (tag or "").strip().lstrip("vV")
    return cleaned.split("+", 1)[0]


def is_stable_tag(tag: str | None) -> bool:
    norm = normalize_version(tag)
    if not norm:
        return False
    return "-" not in norm


def parse_version_tuple(tag: str) -> tuple:
    cleaned = normalize_version(tag)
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


def resolve_install_root_for_app() -> str | None:
    env_root = os.environ.get("DIRECTTRANS_INSTALL_ROOT", "").strip()
    if env_root:
        return os.path.abspath(env_root)
    if getattr(sys, "frozen", False):
        exe = os.path.abspath(sys.executable)
        gen_dir = os.path.dirname(exe)
        gens_parent = os.path.dirname(gen_dir)
        if os.path.basename(gens_parent).lower() == "generations":
            return os.path.dirname(gens_parent)
        return gen_dir
    return None


def validate_https_allowlist_url(url: str) -> tuple[bool, str, str]:
    """Validate URL is HTTPS and its host is in ALLOWED_UPDATE_HOSTS.

    Returns (ok, host_lower, error_reason).
    """
    if not url or not isinstance(url, str):
        return False, "", "host_invalid"
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() != "https":
        return False, (parsed.hostname or "").lower(), "insecure_scheme"
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_UPDATE_HOSTS:
        return False, host, "host_not_allowed"
    return True, host, ""


def parse_sha256sums(text: str) -> dict[str, str]:
    """Parse SHA256SUMS.txt lines `<64-hex>  <exact-filename>` into {filename: sha256_lower}."""
    mapping: dict[str, str] = {}
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        m = _CHECKSUM_LINE_RE.match(stripped)
        if not m:
            continue
        digest = m.group(1).lower()
        filename = m.group(2).strip()
        if "/" in filename or "\\" in filename or ".." in filename:
            continue
        mapping[filename] = digest
    return mapping


def _safe_version_component(ver: str) -> bool:
    return bool(ver) and not any(c in ver for c in ("/", "\\", "..", ":")) and is_stable_tag(ver)


def _safe_filename(name: str, expected_name: str) -> bool:
    if not name or name != expected_name:
        return False
    return not any(c in name for c in ("/", "\\", "..", ":"))


def verify_manifest_and_checksums_data(
    manifest_bytes: bytes,
    checksums_text: str,
    *,
    target_version: str,
    installed_current: dict | None = None,
) -> tuple[bool, str, dict | None]:
    """Validate release-manifest.json against SHA256SUMS.txt and protocol/schema gate."""
    checksums = parse_sha256sums(checksums_text)
    if not checksums:
        return False, "hash_missing", None

    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest().lower()
    expected_manifest_sha = checksums.get("release-manifest.json")
    if not expected_manifest_sha:
        return False, "hash_missing", None
    if manifest_sha != expected_manifest_sha:
        return False, "hash_mismatch", None

    try:
        import json

        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except Exception:
        return False, "manifest_invalid", None

    if not isinstance(manifest, dict) or manifest.get("schema") != 1:
        return False, "manifest_invalid", None

    norm_ver = normalize_version(target_version)
    if normalize_version(str(manifest.get("version", ""))) != norm_ver or not _safe_version_component(norm_ver):
        return False, "manifest_invalid", None

    app_proto = manifest.get("app_protocol")
    launcher_proto = manifest.get("launcher_protocol")
    cfg_schema = manifest.get("config_schema")
    if (
        app_proto != APP_PROTOCOL
        or launcher_proto != LAUNCHER_PROTOCOL
        or cfg_schema != CONFIG_SCHEMA
    ):
        return False, "unsupported", None

    if installed_current is not None:
        if (
            installed_current.get("app_protocol") != app_proto
            or installed_current.get("launcher_protocol") != launcher_proto
            or installed_current.get("config_schema") != cfg_schema
        ):
            return False, "unsupported", None

    files = manifest.get("files")
    if not isinstance(files, dict):
        return False, "manifest_invalid", None

    expected_names = {
        "setup": f"DirectTrans-Setup_v{norm_ver}.exe",
        "app": f"DirectTrans_v{norm_ver}.exe",
        "launcher": f"dtlauncher_v{norm_ver}.exe",
    }
    for key, exp_name in expected_names.items():
        entry = files.get(key)
        if not isinstance(entry, dict):
            return False, "hash_missing", None
        name = str(entry.get("name", ""))
        sha = str(entry.get("sha256", "")).lower()
        size = entry.get("size")
        if not _safe_filename(name, exp_name):
            return False, "path_invalid", None
        if not _HEX64_RE.match(sha):
            return False, "hash_missing", None
        if not isinstance(size, int) or size <= 0:
            return False, "size_mismatch", None
        if key == "setup" and size >= MAX_SETUP_BYTES:
            return False, "size_mismatch", None
        sum_entry = checksums.get(exp_name)
        if sum_entry is None:
            if key == "setup":
                return False, "hash_missing", None
        elif sum_entry != sha:
            return False, "hash_mismatch", None

    return True, "ok", manifest


@dataclass
class UpdateStatus:
    state: str = "idle"
    current_version: str = APP_VERSION
    latest_version: str = ""
    progress_bytes: int = 0
    total_bytes: int = 0
    reason: str = ""
    ready_version: str = ""
    apply_pending: bool = False
    apply_attempts: int = 0
    epoch: int = 0
    final_host: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class UpdateService:
    """Backend service managing update check, allowlist download, staging, verify, and apply."""

    def __init__(
        self,
        config,
        *,
        data_dir: str | None = None,
        install_root: str | None = None,
        current_version: str = APP_VERSION,
        session_factory: Callable[[], requests.Session] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        api_url: str = DEFAULT_GITHUB_LATEST_API,
    ) -> None:
        self.config = config
        self.data_dir = data_dir or resolve_data_dir()
        self.updates_dir = resolve_updates_dir(self.data_dir)
        self.install_root = install_root if install_root is not None else resolve_install_root_for_app()
        self.current_version = normalize_version(current_version)
        self._session_factory = session_factory or requests.Session
        self._sleep = sleep_fn
        self.api_url = api_url

        self._lock = threading.RLock()
        self._cancel_event = threading.Event()
        self._download_thread: threading.Thread | None = None
        self._check_in_flight = False
        self._subscribers: list[Callable[[str, dict], None]] = []
        self._status = UpdateStatus(current_version=self.current_version)
        self._load_persisted_status()

    def subscribe(self, callback: Callable[[str, dict], None]) -> None:
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def _emit(self, event_name: str, payload: dict | None = None) -> None:
        with self._lock:
            subs = list(self._subscribers)
            snapshot = self._status.to_dict()
        data = dict(payload or {})
        data.setdefault("status", snapshot)
        for cb in subs:
            try:
                cb(event_name, data)
            except Exception:
                logging.exception("UpdateService subscriber error for %s", event_name)

    def _load_persisted_status(self) -> None:
        state_obj = read_json_object(os.path.join(self.updates_dir, "state.json")) or {}
        active_obj = read_json_object(os.path.join(self.updates_dir, "active.json")) or {}

        epoch = active_obj.get("epoch", state_obj.get("epoch", 0))
        if not isinstance(epoch, int):
            epoch = 0

        ready_ver = normalize_version(str(state_obj.get("ready_version", "") or ""))
        apply_pending = bool(state_obj.get("apply_on_next_start", False))
        persisted_state = str(state_obj.get("state", "idle") or "idle")
        reason = str(state_obj.get("last_error", "") or "")

        if ready_ver and parse_version_tuple(ready_ver) <= parse_version_tuple(self.current_version):
            apply_pending = False
            ready_ver = ""
            if persisted_state == "ready":
                persisted_state = "idle"
            update_state_bulletin(
                self.updates_dir,
                {"state": persisted_state, "ready_version": "", "apply_on_next_start": False},
            )

        if persisted_state == "downloading":
            persisted_state = "idle"

        self._status = UpdateStatus(
            state=persisted_state,
            current_version=self.current_version,
            latest_version=str(state_obj.get("latest_version", ready_ver) or ""),
            progress_bytes=int(state_obj.get("progress_bytes", 0) or 0),
            total_bytes=int(state_obj.get("total_bytes", 0) or 0),
            reason=reason,
            ready_version=ready_ver,
            apply_pending=apply_pending,
            apply_attempts=int(state_obj.get("apply_attempts", 0) or 0),
            epoch=epoch,
            final_host=str(state_obj.get("final_host", "") or ""),
        )

    def get_status(self) -> UpdateStatus:
        with self._lock:
            return UpdateStatus(**self._status.to_dict())

    def _set_status(self, *, persist: bool = True, **updates) -> UpdateStatus:
        with self._lock:
            for k, v in updates.items():
                if hasattr(self._status, k):
                    setattr(self._status, k, v)
            snap = UpdateStatus(**self._status.to_dict())
            if persist:
                patch = {
                    "state": snap.state,
                    "current_version": snap.current_version,
                    "latest_version": snap.latest_version,
                    "progress_bytes": snap.progress_bytes,
                    "total_bytes": snap.total_bytes,
                    "last_error": snap.reason,
                    "ready_version": snap.ready_version,
                    "apply_on_next_start": snap.apply_pending,
                    "apply_attempts": snap.apply_attempts,
                    "epoch": snap.epoch,
                    "final_host": snap.final_host,
                }
                update_state_bulletin(self.updates_dir, patch)
        return snap

    def _fail(self, reason: str, *, latest_version: str = "", clear_pending: bool = False) -> UpdateStatus:
        kw: dict = {
            "state": "failed",
            "reason": reason,
        }
        if latest_version:
            kw["latest_version"] = latest_version
        if clear_pending:
            kw["apply_pending"] = False
            kw["ready_version"] = ""
        snap = self._set_status(**kw)
        self._emit("update_failed", {"reason": reason, "version": latest_version})
        return snap

    def _http_get_allowlist(
        self,
        session: requests.Session,
        url: str,
        *,
        stream: bool = False,
        headers: dict | None = None,
        timeout: float = 15.0,
        max_redirects: int = 5,
    ) -> tuple[requests.Response | None, str, str]:
        """Follow redirects manually, enforcing HTTPS + ALLOWED_UPDATE_HOSTS at every hop."""
        cur_url = url
        req_headers = dict(headers or {})
        for hop in range(max_redirects + 1):
            ok, host, err_reason = validate_https_allowlist_url(cur_url)
            if not ok:
                logging.warning("Blocked update URL (%s): %s", err_reason, cur_url)
                return None, host, err_reason
            try:
                resp = session.get(
                    cur_url,
                    headers=req_headers if hop == 0 or "Range" not in req_headers else {"Range": req_headers["Range"]},
                    timeout=timeout,
                    stream=stream,
                    allow_redirects=False,
                )
            except requests.RequestException as exc:
                logging.warning("Update HTTP request failed (%s): %s", cur_url, exc)
                return None, host, "network"

            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("Location", "")
                try:
                    resp.close()
                except Exception:
                    pass
                if not loc:
                    return None, host, "http_status"
                cur_url = loc
                continue

            return resp, host, ""

        return None, "", "http_status"

    def _read_installed_current(self) -> dict | None:
        if not self.install_root:
            return None
        return read_json_object(os.path.join(self.install_root, "current.json"))

    def _fetch_release_json(self) -> tuple[dict | None, str, str]:
        with self._session_factory() as session:
            resp, final_host, err = self._http_get_allowlist(
                session,
                self.api_url,
                headers={"Accept": "application/vnd.github.v3+json"},
                timeout=10.0,
            )
            if resp is None:
                return None, final_host, err
            try:
                if resp.status_code != 200:
                    logging.warning("GitHub API returned status %s", resp.status_code)
                    return None, final_host, "http_status"
                data = resp.json()
                if not isinstance(data, dict):
                    return None, final_host, "http_status"
                return data, final_host, ""
            except Exception:
                return None, final_host, "network"
            finally:
                try:
                    resp.close()
                except Exception:
                    pass

    def _download_small_bytes(self, session: requests.Session, url: str) -> tuple[bytes | None, str, str]:
        resp, final_host, err = self._http_get_allowlist(session, url, stream=False, timeout=15.0)
        if resp is None:
            return None, final_host, err
        try:
            if resp.status_code != 200:
                return None, final_host, "http_status"
            content = resp.content
            if len(content) > MAX_META_BYTES:
                return None, final_host, "size_mismatch"
            return content, final_host, ""
        finally:
            try:
                resp.close()
            except Exception:
                pass

    def check(self, force: bool = False, *, auto_download: bool = True) -> dict:
        """Check GitHub Releases /releases/latest (stable only) and start background download."""
        if not force and self.config is not None:
            snooze_until = self.config.get_snooze_until()
            if snooze_until > 0 and time.time() < snooze_until:
                return {"status": "snoozed", "value": ""}

        with self._lock:
            if self._check_in_flight:
                return {"status": "busy", "value": "check_in_progress"}
            if self._status.state == "downloading":
                return {"status": "busy", "value": "download_in_progress"}
            self._check_in_flight = True
        try:
            return self._check_impl(force=force, auto_download=auto_download)
        finally:
            with self._lock:
                self._check_in_flight = False

    def _check_impl(self, force: bool = False, *, auto_download: bool = True) -> dict:
        self._set_status(state="checking", reason="", persist=False)
        release, api_host, err = self._fetch_release_json()
        if release is None:
            self._fail(err or "network")
            return {"status": "error", "value": err or "network"}

        return self.process_release_payload(
            release,
            force=force,
            auto_download=auto_download,
            api_host=api_host,
        )

    def process_release_payload(
        self,
        release: dict,
        *,
        force: bool = False,
        auto_download: bool = True,
        api_host: str = "api.github.com",
    ) -> dict:
        """Validate a release JSON payload (stable, newer, gate, manifest+checksums) and download."""
        if release.get("draft") or release.get("prerelease"):
            self._set_status(state="idle", reason="", persist=False)
            return {"status": "up_to_date", "value": self.current_version}

        tag = str(release.get("tag_name") or release.get("tag") or "").strip()
        if not tag or not is_stable_tag(tag):
            self._set_status(state="idle", reason="", persist=False)
            return {"status": "up_to_date", "value": self.current_version}

        norm_ver = normalize_version(tag)
        if parse_version_tuple(norm_ver) <= parse_version_tuple(self.current_version):
            self._set_status(state="idle", latest_version=norm_ver, reason="", persist=False)
            return {"status": "up_to_date", "value": self.current_version}

        if not force and self.config is not None and self.config.is_version_skipped(tag):
            self._set_status(state="idle", latest_version=norm_ver, reason="", persist=False)
            return {"status": "skipped", "value": tag}

        if is_quarantined(self.updates_dir, version=norm_ver):
            self._fail("quarantined", latest_version=norm_ver)
            return {"status": "error", "value": "quarantined"}

        # If this exact version is already staged & verified as ready, keep ready!
        cur_status = self.get_status()
        if cur_status.state == "ready" and cur_status.ready_version == norm_ver:
            ok_ready, _, _ = self.verify_staged_for_execute()
            if ok_ready:
                return {"status": "ready", "value": tag}

        assets_list = release.get("assets")
        if not isinstance(assets_list, list):
            self._fail("asset_missing", latest_version=norm_ver)
            return {"status": "error", "value": "asset_missing"}

        assets = {
            str(a.get("name", "")): a
            for a in assets_list
            if isinstance(a, dict) and a.get("name")
        }
        setup_name = f"DirectTrans-Setup_v{norm_ver}.exe"
        for req in (setup_name, "release-manifest.json", "SHA256SUMS.txt"):
            if req not in assets or not assets[req].get("browser_download_url"):
                self._fail("asset_missing", latest_version=norm_ver)
                return {"status": "error", "value": "asset_missing"}

        with self._session_factory() as session:
            man_bytes, man_host, man_err = self._download_small_bytes(
                session, str(assets["release-manifest.json"]["browser_download_url"])
            )
            if man_bytes is None:
                self._fail(man_err or "network", latest_version=norm_ver)
                return {"status": "error", "value": man_err or "network"}

            sum_bytes, sum_host, sum_err = self._download_small_bytes(
                session, str(assets["SHA256SUMS.txt"]["browser_download_url"])
            )
            if sum_bytes is None:
                self._fail(sum_err or "network", latest_version=norm_ver)
                return {"status": "error", "value": sum_err or "network"}

        checksums_text = sum_bytes.decode("utf-8", errors="replace")
        ok_gate, gate_reason, manifest = verify_manifest_and_checksums_data(
            man_bytes,
            checksums_text,
            target_version=norm_ver,
            installed_current=self._read_installed_current(),
        )
        if not ok_gate or manifest is None:
            self._fail(gate_reason, latest_version=norm_ver)
            return {"status": "error", "value": gate_reason}

        setup_meta = manifest["files"]["setup"]
        app_meta = manifest["files"]["app"]
        if is_quarantined(
            self.updates_dir,
            version=norm_ver,
            app_sha256=app_meta["sha256"],
            setup_sha256=setup_meta["sha256"],
        ):
            self._fail("quarantined", latest_version=norm_ver)
            return {"status": "error", "value": "quarantined"}

        self._set_status(
            state="available",
            latest_version=norm_ver,
            total_bytes=int(setup_meta["size"]),
            progress_bytes=0,
            reason="",
            final_host=man_host or sum_host or api_host,
        )
        self._emit("update_available", {"version": norm_ver, "tag": tag, "manifest": manifest})

        if auto_download:
            ok_dl = self.start_download(
                {
                    "version": norm_ver,
                    "tag": tag,
                    "setup_url": str(assets[setup_name]["browser_download_url"]),
                    "manifest_bytes": man_bytes,
                    "checksums_text": checksums_text,
                    "manifest": manifest,
                },
                blocking=True,
            )
            if not ok_dl:
                st = self.get_status()
                return {"status": "error" if st.state == "failed" else st.state, "value": st.reason or norm_ver}
            return {"status": "ready", "value": tag}

        return {"status": "update_available", "value": tag}

    def cancel_download(self) -> None:
        self._cancel_event.set()

    def start_download(self, download_spec: dict, *, blocking: bool = False) -> bool:
        """Download staged installer to .part with Range resume + 3x retry + verify."""
        norm_ver = normalize_version(str(download_spec.get("version", "")))
        with self._lock:
            if (
                self._download_thread is not None
                and self._download_thread.is_alive()
                and self._status.state == "downloading"
                and normalize_version(self._status.latest_version) == norm_ver
            ):
                logging.info(
                    "Download already in progress for version %s; ignoring duplicate start.",
                    norm_ver,
                )
                return False
        self._cancel_event.clear()
        if not blocking:
            t = threading.Thread(
                target=self._download_worker_guarded,
                args=(download_spec,),
                daemon=True,
            )
            with self._lock:
                self._download_thread = t
            t.start()
            return True
        return self._download_worker_guarded(download_spec)

    def _download_worker_guarded(self, spec: dict) -> bool:
        norm_ver = normalize_version(str(spec.get("version", "")))
        try:
            return self._download_worker(spec)
        except Exception:
            logging.exception("Update download worker crashed for %s", norm_ver)
            self._fail("internal", latest_version=norm_ver)
            return False
        finally:
            with self._lock:
                if self._download_thread is threading.current_thread():
                    self._download_thread = None

    def _staging_dir_for(self, norm_ver: str) -> str:
        return os.path.join(self.updates_dir, "staging", norm_ver)

    def _check_staging_containment(self, staging_dir: str, file_path: str) -> tuple[bool, str]:
        os.makedirs(staging_dir, exist_ok=True)
        final_dir = get_final_path(staging_dir)
        h_file = open_read_locked_file(file_path)
        if not final_dir or not h_file:
            close_win32_handle(h_file)
            return False, ""
        try:
            final_file = get_final_path_from_handle(h_file)
            if not final_file:
                return False, ""
            prefix = os.path.normcase(final_dir.rstrip("\\/") + os.sep)
            if not os.path.normcase(final_file).startswith(prefix):
                return False, ""
            return True, final_file
        finally:
            close_win32_handle(h_file)

    def _download_worker(self, spec: dict) -> bool:
        norm_ver = normalize_version(str(spec["version"]))
        manifest = spec["manifest"]
        manifest_bytes = spec["manifest_bytes"]
        checksums_text = spec["checksums_text"]
        setup_url = str(spec["setup_url"])

        setup_meta = manifest["files"]["setup"]
        setup_name = setup_meta["name"]
        expected_size = int(setup_meta["size"])
        expected_sha = str(setup_meta["sha256"]).lower()

        if expected_size >= MAX_SETUP_BYTES:
            self._fail("size_mismatch", latest_version=norm_ver)
            return False

        staging_dir = self._staging_dir_for(norm_ver)
        part_path = os.path.join(staging_dir, f"{setup_name}.part")
        final_setup_path = os.path.join(staging_dir, setup_name)

        try:
            os.makedirs(staging_dir, exist_ok=True)
        except OSError:
            self._fail("disk", latest_version=norm_ver)
            return False

        try:
            usage = shutil.disk_usage(staging_dir)
            if usage.free < expected_size + DISK_SAFETY_MARGIN_BYTES:
                self._fail("disk", latest_version=norm_ver)
                return False
        except OSError:
            pass

        self._set_status(
            state="downloading",
            latest_version=norm_ver,
            total_bytes=expected_size,
            progress_bytes=os.path.getsize(part_path) if os.path.isfile(part_path) else 0,
            reason="",
        )
        self._emit("download_started", {"version": norm_ver, "total_bytes": expected_size})

        last_err = "network"
        final_host = ""
        for attempt in range(len(RETRY_BACKOFFS) + 1):
            if self._cancel_event.is_set():
                self._set_status(state="idle", reason="cancelled")
                self._emit("download_cancelled", {"version": norm_ver})
                return False

            existing_bytes = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
            if existing_bytes > expected_size:
                try:
                    os.remove(part_path)
                except OSError:
                    pass
                existing_bytes = 0

            headers = {}
            if 0 < existing_bytes < expected_size:
                headers["Range"] = f"bytes={existing_bytes}-"

            with self._session_factory() as session:
                resp, host, err = self._http_get_allowlist(
                    session, setup_url, stream=True, headers=headers, timeout=30.0
                )
                if host:
                    final_host = host
                if resp is None:
                    last_err = err or "network"
                    if err in ("insecure_scheme", "host_not_allowed", "host_invalid"):
                        self._fail(err, latest_version=norm_ver)
                        return False
                else:
                    try:
                        status_code = resp.status_code
                        if status_code == 416:
                            try:
                                os.remove(part_path)
                            except OSError:
                                pass
                            last_err = "size_mismatch"
                        elif status_code not in (200, 206):
                            last_err = "http_status"
                        else:
                            mode = "wb"
                            written = 0
                            if status_code == 206 and existing_bytes > 0:
                                cr = resp.headers.get("Content-Range", "")
                                if cr.startswith(f"bytes {existing_bytes}-"):
                                    mode = "ab"
                                    written = existing_bytes
                                else:
                                    written = 0
                            too_large = False
                            with open(part_path, mode) as out_f:
                                for chunk in resp.iter_content(chunk_size=65536):
                                    if self._cancel_event.is_set():
                                        out_f.flush()
                                        self._set_status(state="idle", progress_bytes=written, reason="cancelled")
                                        self._emit("download_cancelled", {"version": norm_ver})
                                        return False
                                    if not chunk:
                                        continue
                                    written += len(chunk)
                                    if written > expected_size or written >= MAX_SETUP_BYTES:
                                        too_large = True
                                        break
                                    out_f.write(chunk)
                                    self._set_status(progress_bytes=written, final_host=final_host, persist=False)
                                    self._emit(
                                        "download_progress",
                                        {"version": norm_ver, "progress_bytes": written, "total_bytes": expected_size},
                                    )
                            if too_large:
                                try:
                                    os.remove(part_path)
                                except OSError:
                                    pass
                                self._fail("size_mismatch", latest_version=norm_ver)
                                return False
                            if os.path.getsize(part_path) == expected_size:
                                last_err = ""
                                break
                            last_err = "size_mismatch"
                    except requests.RequestException:
                        last_err = "network"
                    except OSError:
                        last_err = "disk"
                    finally:
                        try:
                            resp.close()
                        except Exception:
                            pass

            if attempt < len(RETRY_BACKOFFS):
                backoff = RETRY_BACKOFFS[attempt]
                if self._cancel_event.wait(backoff) if backoff > 0 and self._sleep is time.sleep else False:
                    self._set_status(state="idle", reason="cancelled")
                    self._emit("download_cancelled", {"version": norm_ver})
                    return False
                if self._sleep is not time.sleep:
                    self._sleep(backoff)

        if last_err:
            self._fail(last_err, latest_version=norm_ver)
            return False

        # Verify downloaded .part via locked handle (size, containment, SHA256)
        ok_contain, _ = self._check_staging_containment(staging_dir, part_path)
        if not ok_contain:
            self._fail("path_invalid", latest_version=norm_ver)
            return False

        h_part = open_read_locked_file(part_path)
        if not h_part:
            self._fail("path_invalid", latest_version=norm_ver)
            return False
        try:
            actual_sha = compute_sha256_from_handle(h_part)
        finally:
            close_win32_handle(h_part)

        checksums = parse_sha256sums(checksums_text)
        if actual_sha != expected_sha or checksums.get(setup_name) != actual_sha:
            try:
                os.remove(part_path)
            except OSError:
                pass
            self._fail("hash_mismatch", latest_version=norm_ver)
            return False

        try:
            os.replace(part_path, final_setup_path)
        except OSError:
            self._fail("disk", latest_version=norm_ver)
            return False

        # Persist verified manifest, SHA256SUMS.txt, and staged metadata atomically
        man_path = os.path.join(staging_dir, "release-manifest.json")
        sum_path = os.path.join(staging_dir, "SHA256SUMS.txt")
        try:
            with open(man_path + ".new", "wb") as f:
                f.write(manifest_bytes)
                f.flush()
                os.fsync(f.fileno())
            os.replace(man_path + ".new", man_path)
            with open(sum_path + ".new", "w", encoding="utf-8") as f:
                f.write(checksums_text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(sum_path + ".new", sum_path)
        except OSError:
            self._fail("disk", latest_version=norm_ver)
            return False

        staged_meta = {
            "schema": 1,
            "version": norm_ver,
            "staging_dir": staging_dir,
            "setup_path": final_setup_path,
            "manifest_path": man_path,
            "checksums_path": sum_path,
            "setup_sha256": actual_sha,
            "setup_size": expected_size,
            "app_sha256": str(manifest["files"]["app"]["sha256"]).lower(),
            "launcher_sha256": str(manifest["files"]["launcher"]["sha256"]).lower(),
            "final_host": final_host,
            "verified_at": utc_now_iso(),
        }
        write_json_atomic(os.path.join(staging_dir, "staged.json"), staged_meta)

        self._set_status(
            state="ready",
            latest_version=norm_ver,
            ready_version=norm_ver,
            progress_bytes=expected_size,
            total_bytes=expected_size,
            reason="",
            apply_pending=True,
            final_host=final_host,
        )
        update_state_bulletin(self.updates_dir, {"staged": staged_meta})
        self._emit("update_ready", {"version": norm_ver, "staged": staged_meta})
        return True

    def verify_staged_for_execute(self) -> tuple[bool, str, dict | None]:
        """Re-verify staged setup + manifest + SHA256SUMS + containment before execute (Spec §5.8)."""
        state_obj = read_json_object(os.path.join(self.updates_dir, "state.json")) or {}
        ready_ver = normalize_version(str(state_obj.get("ready_version", "") or self._status.ready_version))
        if not ready_ver or not _safe_version_component(ready_ver):
            return False, "asset_missing", None

        if parse_version_tuple(ready_ver) <= parse_version_tuple(self.current_version):
            self._set_status(state="idle", ready_version="", apply_pending=False, reason="")
            return False, "already_current", None

        if is_quarantined(self.updates_dir, version=ready_ver):
            self._set_status(state="failed", apply_pending=False, reason="quarantined")
            return False, "quarantined", None

        staging_dir = self._staging_dir_for(ready_ver)
        setup_name = f"DirectTrans-Setup_v{ready_ver}.exe"
        setup_path = os.path.join(staging_dir, setup_name)
        man_path = os.path.join(staging_dir, "release-manifest.json")
        sum_path = os.path.join(staging_dir, "SHA256SUMS.txt")

        if not os.path.isfile(setup_path) or not os.path.isfile(man_path) or not os.path.isfile(sum_path):
            return False, "asset_missing", None

        ok_contain, final_setup = self._check_staging_containment(staging_dir, setup_path)
        if not ok_contain:
            return False, "path_invalid", None

        try:
            with open(man_path, "rb") as f:
                man_bytes = f.read()
            with open(sum_path, "r", encoding="utf-8") as f:
                sum_text = f.read()
        except OSError:
            return False, "asset_missing", None

        ok_gate, reason, manifest = verify_manifest_and_checksums_data(
            man_bytes,
            sum_text,
            target_version=ready_ver,
            installed_current=self._read_installed_current(),
        )
        if not ok_gate or manifest is None:
            return False, reason, None

        setup_meta = manifest["files"]["setup"]
        app_meta = manifest["files"]["app"]
        if is_quarantined(
            self.updates_dir,
            version=ready_ver,
            app_sha256=app_meta["sha256"],
            setup_sha256=setup_meta["sha256"],
        ):
            return False, "quarantined", None

        if os.path.getsize(final_setup) != int(setup_meta["size"]):
            return False, "size_mismatch", None

        h_setup = open_read_locked_file(final_setup)
        if not h_setup:
            return False, "path_invalid", None
        try:
            real_setup_sha = compute_sha256_from_handle(h_setup)
        finally:
            close_win32_handle(h_setup)

        checksums = parse_sha256sums(sum_text)
        if real_setup_sha != str(setup_meta["sha256"]).lower() or checksums.get(setup_name) != real_setup_sha:
            return False, "hash_mismatch", None

        return True, "ok", {
            "version": ready_ver,
            "staging_dir": staging_dir,
            "setup_path": final_setup,
            "manifest_path": man_path,
            "checksums_path": sum_path,
            "manifest": manifest,
        }

    def request_apply_on_restart(
        self,
        *,
        autostart: bool = False,
        spawn_fn=None,
    ) -> bool:
        """Verify staged update, spawn temp coordinator, and return True if app should exit to apply."""
        return self._trigger_apply(autostart=autostart, spawn_fn=spawn_fn)

    def apply_pending_at_startup(
        self,
        *,
        autostart: bool = False,
        spawn_fn=None,
    ) -> bool:
        """Check persisted apply_on_next_start before UI; spawn coordinator if pending & verified."""
        state_obj = read_json_object(os.path.join(self.updates_dir, "state.json")) or {}
        if not state_obj.get("apply_on_next_start"):
            return False

        ready_ver = normalize_version(str(state_obj.get("ready_version", "") or ""))
        if not ready_ver or parse_version_tuple(ready_ver) <= parse_version_tuple(self.current_version):
            self._set_status(state="idle", ready_version="", apply_pending=False, reason="")
            return False

        active_obj = read_json_object(os.path.join(self.updates_dir, "active.json")) or {}
        if (
            active_obj.get("status") == "terminal"
            and active_obj.get("target_version") == ready_ver
            and isinstance(active_obj.get("terminal"), dict)
            and active_obj["terminal"].get("decision") == "success"
        ):
            self._set_status(state="idle", ready_version="", apply_pending=False, reason="")
            return False

        return self._trigger_apply(autostart=autostart, spawn_fn=spawn_fn)

    def _trigger_apply(self, *, autostart: bool = False, spawn_fn=None) -> bool:
        ok, reason, verified = self.verify_staged_for_execute()
        if not ok or verified is None:
            if reason != "already_current":
                self._fail(reason, clear_pending=True)
            return False

        if not self.install_root:
            self._fail("path_invalid", clear_pending=False)
            return False

        from update_coordinator import spawn_coordinator_for_apply

        spawner = spawn_fn or spawn_coordinator_for_apply
        attempts = self.get_status().apply_attempts + 1
        self._set_status(apply_attempts=attempts)
        self._emit("apply_started", {"version": verified["version"]})

        ok_spawn, spawn_err = spawner(
            staged_manifest_path=verified["manifest_path"],
            staged_setup_path=verified["setup_path"],
            install_root=self.install_root,
            data_dir=self.data_dir,
            target_version=verified["version"],
            autostart=autostart,
        )
        if not ok_spawn:
            self._fail(spawn_err or "apply_failed", latest_version=verified["version"], clear_pending=False)
            return False
        return True

    def rollback(self) -> bool:
        """Manual rollback request under A->M to verified compatible previous_generation (Contract B11)."""
        if not self.install_root:
            self._fail("rollback_failed")
            return False

        from launcher import _restore_previous_generation
        from launch_health import (
            DEFAULT_APPLY_MUTEX,
            DEFAULT_MUTATION_MUTEX,
            acquire_named_mutex,
            release_and_close_mutex,
        )

        a_name = os.environ.get("DT_APPLY_MUTEX", DEFAULT_APPLY_MUTEX)
        m_name = os.environ.get("DT_MUTATION_MUTEX", DEFAULT_MUTATION_MUTEX)
        h_a, _ = acquire_named_mutex(a_name, 5000)
        if not h_a:
            self._fail("lock")
            return False
        h_m = None
        try:
            h_m, _ = acquire_named_mutex(m_name, 5000)
            if not h_m:
                self._fail("lock")
                return False
            current_data = self._read_installed_current()
            logger = logging.getLogger("DirectTrans.update")
            restored, prev_info = _restore_previous_generation(
                self.install_root,
                current_data,
                logger,
                updates_dir=self.updates_dir,
                reason="manual_service_rollback",
            )
            if not restored or prev_info is None:
                self._fail("rollback_failed")
                return False
            self._set_status(
                state="rolled_back",
                reason="manual_service_rollback",
                ready_version="",
                apply_pending=False,
            )
            self._emit("rolled_back", {"generation": prev_info["generation"], "version": prev_info["version"]})
            return True
        finally:
            if h_m:
                release_and_close_mutex(h_m)
            if h_a:
                release_and_close_mutex(h_a)
