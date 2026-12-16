"""
config.py - Configuration management for DirectTrans.
Handles load/save of config.json, hotkey management, and Windows auto-start registry.
"""

import base64
import copy
import json
import logging
import os
import shutil
import stat
import sys
import tempfile
import threading
import uuid
from datetime import datetime

from constants import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_PROVIDER,
    MODE_POPUP,
    RETIRED_PROVIDER_IDS,
    WINDOWS_AUTOSTART_ARG,
    POPUP_WINDOW_MIN_HEIGHT,
    POPUP_WINDOW_MIN_WIDTH,
    PROVIDER_GEMINI,
    PROVIDER_GROQ,
    PROVIDER_GOOGLE_FREE,
    PROVIDERS_NEED_API_KEY,
)
from provider_registry import all_provider_specs, get_provider_spec, provider_ids

CONFIG_VERSION_V3 = 1
MAX_CONFIG_BACKUPS = 5


class ConfigEncryptionError(RuntimeError):
    """DPAPI unavailable — refuse to persist API key material (fail-closed)."""


def _default_api_keys() -> dict:
    return {spec.id: "" for spec in all_provider_specs() if spec.needs_api_key}


def _default_models() -> dict:
    return {
        spec.id: spec.default_model
        for spec in all_provider_specs()
        if spec.default_model
    }


def local_config_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "DirectTrans")


def local_config_path() -> str:
    return os.path.join(local_config_dir(), "config.json")


def load_migration_meta() -> dict | None:
    meta_path = os.path.join(local_config_dir(), "migration.json")
    if not os.path.isfile(meta_path):
        return None
    data, err = _read_config_json(meta_path)
    if err is not None or data is None:
        return None
    return data


def roaming_keys_retired_marker_exists() -> bool:
    roaming_dir = os.path.dirname(roaming_config_path())
    return os.path.isfile(os.path.join(roaming_dir, "roaming_keys_retired.json"))


def roaming_config_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "DirectTrans", "config.json")


def _legacy_beside_exe_config_path() -> str | None:
    if getattr(sys, "frozen", False):
        legacy = os.path.join(os.path.dirname(sys.executable), "config.json")
        if os.path.isfile(legacy):
            return legacy
    return None


def _timestamp_suffix() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _unique_backup_path(base_path: str, suffix: str) -> str:
    candidate = f"{base_path}.{suffix}"
    counter = 1
    while os.path.exists(candidate):
        candidate = f"{base_path}.{suffix}_{counter}"
        counter += 1
    return candidate


def _read_config_json(path: str) -> tuple[dict | None, Exception | None]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None, ValueError(f"Expected JSON object, got {type(data).__name__}")
        return data, None
    except (json.JSONDecodeError, ValueError, OSError, IOError) as exc:
        return None, exc


def _write_json_atomic(path: str, payload: dict) -> None:
    parent_dir = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent_dir, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent_dir,
            prefix=".json.",
            suffix=".tmp",
            delete=False,
        ) as tmp_f:
            tmp_path = tmp_f.name
            json.dump(payload, tmp_f, indent=2, ensure_ascii=False)
            tmp_f.flush()
            os.fsync(tmp_f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def _prune_config_backups(directory: str, *, stem: str = "config.json") -> None:
    """Keep at most MAX_CONFIG_BACKUPS config.json.*.bak files in directory."""
    prefix = f"{stem}."
    backups: list[tuple[float, str]] = []
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        if not name.startswith(prefix) or not name.endswith(".bak"):
            continue
        full = os.path.join(directory, name)
        if not os.path.isfile(full):
            continue
        try:
            backups.append((os.path.getmtime(full), full))
        except OSError:
            continue
    backups.sort(key=lambda item: item[0], reverse=True)
    for _, old_path in backups[MAX_CONFIG_BACKUPS:]:
        try:
            os.remove(old_path)
            logging.info("Pruned old config backup: %s", old_path)
        except OSError as e:
            logging.warning("Failed to prune config backup %s: %s", old_path, e)


def _backup_file(path: str, tag: str) -> str | None:
    if not os.path.isfile(path):
        return None
    backup_path = _unique_backup_path(path, tag)
    try:
        shutil.copy2(path, backup_path)
        parent = os.path.dirname(os.path.abspath(path))
        _prune_config_backups(parent, stem=os.path.basename(path))
        return backup_path
    except OSError as e:
        logging.warning("Failed to back up %s to %s: %s", path, backup_path, e)
        return None


def _stored_api_key_nonempty(stored: object) -> bool:
    return isinstance(stored, str) and bool(stored.strip())


def _merge_roaming_api_keys_into_local(local_data: dict, roaming_data: dict) -> bool:
    """Copy non-empty Roaming api_keys into Local when Local slot is empty."""
    local_keys = local_data.get("api_keys")
    if not isinstance(local_keys, dict):
        local_keys = {}
        local_data["api_keys"] = local_keys
    roaming_keys = roaming_data.get("api_keys")
    if not isinstance(roaming_keys, dict):
        return False
    changed = False
    for provider_id, roaming_val in roaming_keys.items():
        if not _stored_api_key_nonempty(roaming_val):
            continue
        local_val = local_keys.get(provider_id, "")
        if _stored_api_key_nonempty(local_val):
            continue
        local_keys[provider_id] = roaming_val
        changed = True
    return changed


def _ensure_file_writable(path: str) -> None:
    try:
        mode = os.stat(path).st_mode
        os.chmod(path, mode | stat.S_IWRITE)
    except OSError:
        pass


def _retire_roaming_secrets_if_needed() -> None:
    """
    After Local schema-1 config exists, strip API key material from Roaming copy.
    Idempotent; keeps Roaming config shell + pre-retire .bak for rollback.
    """
    local_path = local_config_path()
    local_data, local_err = _read_config_json(local_path) if os.path.isfile(local_path) else (None, None)
    if local_err is not None or not local_data:
        return
    try:
        version = int(local_data.get("config_version", 0))
    except (TypeError, ValueError):
        return
    if version < CONFIG_VERSION_V3:
        return

    roaming_path = roaming_config_path()
    roaming_dir = os.path.dirname(roaming_path)
    marker_path = os.path.join(roaming_dir, "roaming_keys_retired.json")
    if os.path.isfile(marker_path):
        return
    if not os.path.isfile(roaming_path):
        return

    roaming_data, roaming_err = _read_config_json(roaming_path)
    if roaming_err is not None or not roaming_data:
        return

    keys = roaming_data.get("api_keys")
    if not isinstance(keys, dict) or not any(_stored_api_key_nonempty(v) for v in keys.values()):
        return

    if _merge_roaming_api_keys_into_local(local_data, roaming_data):
        _write_json_atomic(local_path, local_data)
        logging.info("Merged missing API keys from Roaming into Local config at %s", local_path)

    _backup_file(roaming_path, f"pre-retire-{_timestamp_suffix()}.bak")
    for key_id in list(keys.keys()):
        keys[key_id] = ""
    roaming_data["api_keys"] = keys
    roaming_data["_roaming_secrets_retired"] = True
    roaming_data["config_migrated_to_local"] = local_path
    _write_json_atomic(roaming_path, roaming_data)
    os.makedirs(roaming_dir, exist_ok=True)
    _write_json_atomic(
        marker_path,
        {
            "event": "roaming_secrets_retired",
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "local_config": local_path,
            "roaming_config": roaming_path,
            "rollback_note": (
                "Restore Roaming config.json from config.json.pre-retire-*.bak if needed."
            ),
        },
    )
    _prune_config_backups(roaming_dir)
    logging.info("Retired API key material from Roaming config at %s", roaming_path)


def delete_user_data_directories() -> dict[str, bool]:
    """
    Delete LocalAppData and Roaming DirectTrans folders (installer /DELETEUSERDATA=1).
    Returns {local: ok, roaming: ok} for each path that existed.
    """
    result: dict[str, bool] = {"local": False, "roaming": False}

    def _remove_tree(path: str, key: str) -> None:
        if not os.path.isdir(path):
            return
        try:
            shutil.rmtree(path)
            result[key] = True
            logging.info("Deleted user data directory: %s", path)
        except OSError as e:
            logging.warning("Failed to delete user data directory %s: %s", path, e)

    _remove_tree(local_config_dir(), "local")
    roaming_dir = os.path.dirname(roaming_config_path())
    _remove_tree(roaming_dir, "roaming")
    return result


def _record_migration_meta(
    local_dir: str,
    *,
    source_kind: str,
    source_path: str,
    backup_path: str | None,
    from_schema: int,
    to_schema: int,
) -> None:
    """Persist migration audit fields for cross-major rollback (update contract §8)."""
    meta_path = os.path.join(local_dir, "migration.json")
    payload = {
        "event": "config_migrated_to_local",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "source_kind": source_kind,
        "source_path": source_path,
        "dest_path": local_config_path(),
        "source_preserved": True,
        "backup_path": backup_path,
        "from_schema": from_schema,
        "to_schema": to_schema,
        "config_version": to_schema,
    }
    _write_json_atomic(meta_path, payload)


def _record_recovery_meta(local_dir: str, *, backup_path: str | None, reason: str) -> None:
    meta_path = os.path.join(local_dir, "recovery.json")
    payload = {
        "event": "corrupt_local_config",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "backup_path": backup_path,
        "reason": reason,
        "action": "attempt_source_migration_or_defaults",
    }
    _write_json_atomic(meta_path, payload)


def _copy_migrate_source_to_local(source_path: str, *, source_kind: str) -> None:
    """Copy v2/unversioned config to LocalAppData; preserve source file and DPAPI blobs."""
    local_path = local_config_path()
    local_dir = local_config_dir()
    os.makedirs(local_dir, exist_ok=True)
    ts = _timestamp_suffix()

    if os.path.isfile(local_path):
        _backup_file(local_path, f"pre-v3-{ts}.bak")

    shutil.copy2(source_path, local_path)
    _ensure_file_writable(local_path)

    data, err = _read_config_json(local_path)
    if err is not None or data is None:
        raise OSError(f"Copied config is unreadable after migration from {source_path}: {err}")

    try:
        from_schema = int(data.get("config_version", 0))
    except (TypeError, ValueError):
        from_schema = 0

    schema_backup_path = _backup_file(local_path, f"pre-v3-schema1-{ts}.bak")
    data["config_version"] = CONFIG_VERSION_V3
    _write_json_atomic(local_path, data)
    _record_migration_meta(
        local_dir,
        source_kind=source_kind,
        source_path=source_path,
        backup_path=schema_backup_path,
        from_schema=from_schema,
        to_schema=CONFIG_VERSION_V3,
    )
    if source_kind == "roaming":
        _retire_roaming_secrets_if_needed()
    logging.info(
        "Migrated config from %s (%s) to %s (config_version=%s); source preserved.",
        source_path,
        source_kind,
        local_path,
        CONFIG_VERSION_V3,
    )


def run_config_migration_hook() -> str:
    """
    Idempotent v3 config migration (installer / first-launch hook).
    Priority: valid Local -> Roaming copy -> beside-EXE copy -> defaults on load.
    """
    local_path = local_config_path()
    local_dir = local_config_dir()
    os.makedirs(local_dir, exist_ok=True)

    local_data, local_err = _read_config_json(local_path) if os.path.isfile(local_path) else (None, None)
    if local_data is not None:
        try:
            ver = int(local_data.get("config_version", 0))
        except (TypeError, ValueError):
            ver = 0
        if ver < CONFIG_VERSION_V3:
            _backup_file(local_path, f"pre-v3-schema1-{_timestamp_suffix()}.bak")
            local_data["config_version"] = CONFIG_VERSION_V3
            _write_json_atomic(local_path, local_data)
            logging.info("Bumped Local config_version %s -> %s at %s.", ver, CONFIG_VERSION_V3, local_path)
        return local_path

    if local_err is not None:
        backup = _backup_file(local_path, f"corrupt-{_timestamp_suffix()}.bak")
        _record_recovery_meta(local_dir, backup_path=backup, reason=str(local_err))
        logging.warning(
            "Local config corrupt at %s (%s); backed up before migration attempt.",
            local_path,
            local_err,
        )

    sources: list[tuple[str, str]] = []
    roaming = roaming_config_path()
    if os.path.isfile(roaming):
        sources.append((roaming, "roaming"))
    beside = _legacy_beside_exe_config_path()
    if beside:
        sources.append((beside, "beside_exe"))

    for source_path, kind in sources:
        _, src_err = _read_config_json(source_path)
        if src_err is not None:
            logging.warning("Skipping corrupt migration source %s: %s", source_path, src_err)
            continue
        _copy_migrate_source_to_local(source_path, source_kind=kind)
        return local_path

    return local_path


class Config:
    UPGRADE_NOTICE_SHOWN_KEY = "upgrade_notice_shown_for"

    DEFAULT_CONFIG = {
        "config_version": CONFIG_VERSION_V3,
        "translation_provider": DEFAULT_PROVIDER,
        "api_keys": _default_api_keys(),
        "models": _default_models(),
        "gemini_model": DEFAULT_GEMINI_MODEL,
        "groq_model": "openai/gpt-oss-120b",
        "auto_start": False,
        "ui_theme": "midnight_gold",
        "ui_language": "vi",
        "popup_lock_enabled": False,
        "skipped_versions": [],
        "version_skip_until": {},
        "snooze_update_until": 0,
        "hotkeys": [
            {
                "id": str(uuid.uuid4()),
                "key_combo": "ctrl+shift+v",
                "target_language_code": "vi",
                "target_language_name": "Tiếng Việt",
                "mode": MODE_POPUP
            },
            {
                "id": str(uuid.uuid4()),
                "key_combo": "ctrl+shift+e",
                "target_language_code": "en",
                "target_language_name": "Tiếng Anh",
                "mode": MODE_POPUP
            }
        ]
    }

    def __init__(self):
        self._lock = threading.RLock()
        self.config_path = self._resolve_config_path()
        self._was_created = False
        self._theme_listener = None
        self.data = self._load()
        self._migrate_legacy_b64_api_keys()
        self._apply_first_run_autostart()
        self._migrate_legacy_providers()
        _retire_roaming_secrets_if_needed()

    @staticmethod
    def _new_user_config_data() -> dict:
        """Defaults for a brand-new config.json (autostart ON)."""
        data = copy.deepcopy(Config.DEFAULT_CONFIG)
        data["auto_start"] = True
        return data

    def reset_provider_models_to_defaults(self):
        """Reset AI model names to defaults (manual packaged exe launch only)."""
        with self._lock:
            defaults = _default_models()
            self.data["models"] = copy.deepcopy(defaults)
            self.data["gemini_model"] = defaults.get(PROVIDER_GEMINI, DEFAULT_GEMINI_MODEL)
            self.data["groq_model"] = defaults.get(PROVIDER_GROQ, "openai/gpt-oss-120b")
            self.save()

    def _migrate_legacy_providers(self) -> None:
        """Migrate legacy v2 fields (pre config_version=1)."""
        changed = False
        version = self.data.get("config_version", 0)
        try:
            version = int(version)
        except (TypeError, ValueError):
            version = 0

        keys = self.data.setdefault("api_keys", {})
        legacy_v2 = getattr(self, "_pre_bump_config_version", version) < CONFIG_VERSION_V3
        if legacy_v2:
            prov = self.data.get("translation_provider")
            if prov in RETIRED_PROVIDER_IDS or prov in ("mistral", "openrouter"):
                self.data["translation_provider"] = DEFAULT_PROVIDER
                changed = True

        active_ids = set(provider_ids())
        current_prov = self.data.get("translation_provider")
        if current_prov not in active_ids:
            self.data["translation_provider"] = DEFAULT_PROVIDER
            changed = True

        if version < CONFIG_VERSION_V3:
            models = self.data.setdefault("models", copy.deepcopy(_default_models()))

        if self.data.pop("fallback_enabled", None) is not None:
            changed = True
        if self.data.pop("fallback_order", None) is not None:
            changed = True
        if self.data.pop("fast_mode", None) is not None:
            changed = True

        keys = self.data.setdefault("api_keys", {})
        for retired in list(keys):
            if retired in RETIRED_PROVIDER_IDS or retired in ("mistral", "openrouter"):
                keys.pop(retired, None)
                changed = True
        for spec in all_provider_specs():
            if spec.needs_api_key:
                keys.setdefault(spec.id, "")
        models = self.data.setdefault("models", copy.deepcopy(_default_models()))
        for retired_model in list(models):
            if retired_model in RETIRED_PROVIDER_IDS:
                models.pop(retired_model, None)
                changed = True
        for spec in all_provider_specs():
            if spec.default_model:
                legacy = f"{spec.id}_model"
                if legacy in self.data and self.data[legacy]:
                    if not models.get(spec.id):
                        models[spec.id] = self.data[legacy]
                elif spec.id not in models:
                    models[spec.id] = spec.default_model
        self.data["models"] = models

        if changed:
            self.save()

    def _resolve_config_path(self) -> str:
        return run_config_migration_hook()

    def _backup_corrupt_config(self, exc: Exception) -> str | None:
        """Back up a corrupt config.json before resetting to defaults."""
        if not os.path.exists(self.config_path):
            return None
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = f"{self.config_path}.corrupt.{ts}.bak"
        counter = 1
        while os.path.exists(backup_path):
            backup_path = f"{self.config_path}.corrupt.{ts}_{counter}.bak"
            counter += 1
        try:
            shutil.copy2(self.config_path, backup_path)
            logging.warning(
                "Corrupt config.json (%s); backed up to %s before resetting to defaults.",
                exc,
                backup_path,
            )
            return backup_path
        except OSError as backup_err:
            logging.warning(
                "Corrupt config.json (%s); failed to create backup %s: %s",
                exc,
                backup_path,
                backup_err,
            )
            return None

    def _load(self) -> dict:
        with self._lock:
            if not os.path.exists(self.config_path):
                data = self._new_user_config_data()
                self._write(data)
                self._was_created = True
                self._pre_bump_config_version = CONFIG_VERSION_V3
                return data

            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                if not isinstance(data, dict):
                    raise ValueError(f"Expected JSON object, got {type(data).__name__}")
            except (json.JSONDecodeError, ValueError, IOError, OSError) as exc:
                # Corrupt config file - preserve backup before resetting to defaults
                self._backup_corrupt_config(exc)
                data = self._new_user_config_data()
                self._write(data)
                self._pre_bump_config_version = CONFIG_VERSION_V3
                return data

            auto_start_in_file = "auto_start" in data
            # Merge with defaults to fill in any missing keys
            merged = copy.deepcopy(self.DEFAULT_CONFIG)
            self._deep_merge(merged, data)
            if not auto_start_in_file:
                merged["auto_start"] = True
            if "config_version" not in data:
                merged["config_version"] = 0
            try:
                self._pre_bump_config_version = int(merged.get("config_version", 0))
            except (TypeError, ValueError):
                self._pre_bump_config_version = 0
            if not isinstance(merged.get("version_skip_until"), dict):
                merged["version_skip_until"] = {}
            merged["hotkeys"] = self._sanitize_hotkeys_list(merged.get("hotkeys"))
            merged = self._ensure_config_version(merged)
            return merged

    def _ensure_config_version(self, data: dict) -> dict:
        version = data.get("config_version", 0)
        try:
            version = int(version)
        except (TypeError, ValueError):
            version = 0
        if version >= CONFIG_VERSION_V3:
            data["config_version"] = CONFIG_VERSION_V3
            return data
        ts = _timestamp_suffix()
        if os.path.isfile(self.config_path):
            _backup_file(self.config_path, f"pre-v3-{ts}.bak")
        data["config_version"] = CONFIG_VERSION_V3
        self._write(data)
        logging.info("Bumped config_version to %s at %s", CONFIG_VERSION_V3, self.config_path)
        return data

    @staticmethod
    def _sanitize_hotkeys_list(raw_hotkeys) -> list:
        """Drop malformed hotkey dicts; restore defaults if nothing valid remains."""
        if not isinstance(raw_hotkeys, list):
            logging.warning("Invalid hotkeys field (expected list); resetting to defaults")
            return copy.deepcopy(Config.DEFAULT_CONFIG["hotkeys"])

        valid = []
        for idx, hk in enumerate(raw_hotkeys):
            if not isinstance(hk, dict):
                logging.warning("Skipping hotkey[%s]: not an object", idx)
                continue
            key_combo = hk.get("key_combo") or hk.get("key")
            lang = hk.get("target_language_code") or hk.get("target_lang")
            mode = hk.get("mode")
            if not isinstance(key_combo, str) or not key_combo.strip():
                logging.warning("Skipping hotkey[%s]: invalid key_combo", hk.get("id", idx))
                continue
            if not isinstance(lang, str) or not lang.strip():
                logging.warning(
                    "Skipping hotkey[%s]: invalid target_language_code", hk.get("id", idx)
                )
                continue
            if mode not in (MODE_POPUP, "replace"):
                logging.warning("Skipping hotkey[%s]: invalid mode %r", hk.get("id", idx), mode)
                continue
            valid.append(
                {
                    "id": hk.get("id") or str(uuid.uuid4()),
                    "key_combo": key_combo.strip(),
                    "target_language_code": lang.strip(),
                    "target_language_name": hk.get("target_language_name")
                    or hk.get("target_lang")
                    or lang.strip(),
                    "mode": mode,
                }
            )

        if not valid:
            logging.warning("No valid hotkeys in config; restoring defaults")
            return copy.deepcopy(Config.DEFAULT_CONFIG["hotkeys"])
        return valid

    def _deep_merge(self, base: dict, override: dict):
        """Recursively merge override into base, keeping base defaults for missing keys."""
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._deep_merge(base[key], value)
            else:
                base[key] = value

    def _write(self, data: dict):
        with self._lock:
            parent_dir = os.path.dirname(os.path.abspath(self.config_path))
            os.makedirs(parent_dir, exist_ok=True)
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode='w',
                    encoding='utf-8',
                    dir=parent_dir,
                    prefix='.config.',
                    suffix='.tmp',
                    delete=False,
                ) as tmp_f:
                    tmp_path = tmp_f.name
                    json.dump(data, tmp_f, indent=2, ensure_ascii=False)
                    tmp_f.flush()
                    os.fsync(tmp_f.fileno())
                os.replace(tmp_path, self.config_path)
            except Exception:
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                raise

    def save(self):
        with self._lock:
            self._write(self.data)

    _DPAPI_PREFIX = "dpapi:"
    _FALLBACK_B64_PREFIX = "b64:"

    def _encrypt_key(self, plain_text: str) -> str:
        if not plain_text:
            return ""
        try:
            import win32crypt
            encrypted_bytes = win32crypt.CryptProtectData(
                plain_text.encode('utf-8'), None, None, None, None, 0
            )
            return f"{self._DPAPI_PREFIX}{encrypted_bytes.hex()}"
        except Exception as e:
            logging.error(
                "DPAPI encryption unavailable (%s); refusing to store API key.",
                e,
            )
            raise ConfigEncryptionError(
                "Could not encrypt the API key securely (DPAPI unavailable). "
                "Sign in to Windows with the same user account or contact support."
            ) from e

    def _decrypt_key(self, stored: str) -> str:
        if not stored:
            return ""
        if stored.startswith(self._FALLBACK_B64_PREFIX):
            try:
                raw = stored[len(self._FALLBACK_B64_PREFIX) :]
                return base64.b64decode(raw.encode("ascii")).decode("utf-8")
            except Exception as e:
                from secrets_util import format_exception_for_log

                logging.warning(
                    "Decode fallback API key failed: %s",
                    format_exception_for_log(e),
                )
                return ""
        cipher_hex = (
            stored[len(self._DPAPI_PREFIX):]
            if stored.startswith(self._DPAPI_PREFIX)
            else stored
        )
        try:
            import win32crypt
            cipher_bytes = bytes.fromhex(cipher_hex)
            _, decrypted_bytes = win32crypt.CryptUnprotectData(
                cipher_bytes, None, None, None, 0
            )
            return decrypted_bytes.decode('utf-8')
        except Exception as e:
            from secrets_util import format_exception_for_log

            logging.warning(
                "Decrypt API key failed: %s. Key might be corrupted or from a different user context.",
                format_exception_for_log(e),
            )
            return ""

    def _migrate_legacy_b64_api_keys(self) -> None:
        """On load, re-encrypt legacy b64: stored keys with DPAPI when available."""
        keys = self.data.get("api_keys")
        if not isinstance(keys, dict):
            return
        pending: list[tuple[str, str, str]] = []
        for provider_id, stored in list(keys.items()):
            if not isinstance(stored, str) or not stored.startswith(self._FALLBACK_B64_PREFIX):
                continue
            plain = self._decrypt_key(stored)
            if not plain:
                continue
            try:
                upgraded = self._encrypt_key(plain)
            except ConfigEncryptionError as exc:
                logging.warning(
                    "DPAPI unavailable; keeping legacy b64 API key for provider %s (%s).",
                    provider_id,
                    exc,
                )
                continue
            pending.append((provider_id, stored, upgraded))
        if not pending:
            return
        for provider_id, _old, upgraded in pending:
            keys[provider_id] = upgraded
            logging.info(
                "Migrated legacy b64 API key to DPAPI for provider %s.",
                provider_id,
            )
        try:
            self.save()
        except Exception as exc:
            logging.warning(
                "Failed to persist DPAPI migration for legacy b64 keys: %s",
                exc,
            )
            for provider_id, original, _upgraded in pending:
                keys[provider_id] = original

    # --- UI ---
    def set_ui_language(self, code: str) -> None:
        if not isinstance(code, str) or not code.strip():
            return
        with self._lock:
            self.data["ui_language"] = code.strip()
            self.save()

    def get_ui_theme(self) -> str:
        from ui.qt.theme import DEFAULT_THEME_ID, THEME_IDS

        tid = self.data.get("ui_theme", DEFAULT_THEME_ID)
        return tid if tid in THEME_IDS else DEFAULT_THEME_ID

    def set_ui_theme(self, theme_id: str) -> None:
        from ui.qt.theme import THEME_IDS

        if theme_id not in THEME_IDS:
            return
        if self.data.get("ui_theme") == theme_id:
            return
        with self._lock:
            self.data["ui_theme"] = theme_id
            self.save()
        listener = getattr(self, "_theme_listener", None)
        if listener:
            try:
                listener(theme_id)
            except Exception:
                pass

    DEFAULT_POPUP_STYLE = {
        "midnight_gold": {"color": "#B1B9E5", "size": 12},
        "aurora_glass": {"color": "#B1B9E5", "size": 12},
        "rose_champagne": {"color": "#4C4F69", "size": 12},
        "nord_snow": {"color": "#2E3440", "size": 12},
    }

    def get_popup_style(self, theme_id: str | None = None) -> dict:
        if not theme_id:
            theme_id = self.get_ui_theme()
        styles = self.data.get("popup_styles", {})
        default = self.DEFAULT_POPUP_STYLE.get(theme_id, {"color": "#B1B9E5", "size": 12})
        res = dict(default)
        if isinstance(styles.get(theme_id), dict):
            res.update(styles[theme_id])
        return res

    def set_popup_style(self, theme_id: str | None = None, color: str | None = None, size: int | None = None):
        with self._lock:
            if not theme_id:
                theme_id = self.get_ui_theme()
            if "popup_styles" not in self.data:
                self.data["popup_styles"] = {}
            cur = self.get_popup_style(theme_id)
            if color is not None:
                cur["color"] = color.upper()
            if size is not None:
                cur["size"] = max(8, min(48, int(size)))
            self.data["popup_styles"][theme_id] = cur
            self.save()

    def get_popup_window_size(self) -> dict | None:
        raw = self.data.get("popup_window_size")
        if not isinstance(raw, dict):
            return None
        try:
            w = int(raw.get("width"))
            h = int(raw.get("height"))
        except (TypeError, ValueError):
            return None
        if w < POPUP_WINDOW_MIN_WIDTH or h < POPUP_WINDOW_MIN_HEIGHT:
            return None
        return {"width": w, "height": h}

    def get_popup_lock_enabled(self) -> bool:
        return bool(self.data.get("popup_lock_enabled", False))

    def set_popup_lock_enabled(self, enabled: bool) -> None:
        with self._lock:
            self.data["popup_lock_enabled"] = bool(enabled)
            self.save()

    def came_from_v2_migration(self) -> bool:
        """True when config or sidecar files indicate an upgrade from pre-v3 schema."""
        try:
            pre = int(getattr(self, "_pre_bump_config_version", CONFIG_VERSION_V3))
        except (TypeError, ValueError):
            pre = CONFIG_VERSION_V3
        if pre < CONFIG_VERSION_V3:
            return True

        meta = load_migration_meta()
        if meta:
            try:
                from_schema = int(meta.get("from_schema", CONFIG_VERSION_V3))
            except (TypeError, ValueError):
                from_schema = CONFIG_VERSION_V3
            if from_schema < CONFIG_VERSION_V3:
                return True

        if roaming_keys_retired_marker_exists():
            return True

        roaming_path = roaming_config_path()
        if os.path.isfile(roaming_path):
            roaming_data, roaming_err = _read_config_json(roaming_path)
            if roaming_err is None and isinstance(roaming_data, dict):
                if roaming_data.get("_roaming_secrets_retired") or roaming_data.get(
                    "config_migrated_to_local"
                ):
                    return True
        return False

    def should_show_v2_upgrade_notice(self) -> bool:
        with self._lock:
            if self._was_created:
                return False
            if self.data.get(self.UPGRADE_NOTICE_SHOWN_KEY):
                return False
            return self.came_from_v2_migration()

    def mark_v2_upgrade_notice_shown(self, app_version: str) -> None:
        with self._lock:
            self.data[self.UPGRADE_NOTICE_SHOWN_KEY] = str(app_version)
            self.save()

    def set_popup_window_size(self, width: int, height: int) -> None:
        w = max(POPUP_WINDOW_MIN_WIDTH, int(width))
        h = max(POPUP_WINDOW_MIN_HEIGHT, int(height))
        with self._lock:
            self.data["popup_window_size"] = {"width": w, "height": h}
            self.save()

    # --- Provider ---
    def get_provider(self) -> str:
        return self.data.get('translation_provider', DEFAULT_PROVIDER)

    def set_provider(self, provider: str):
        with self._lock:
            self.data['translation_provider'] = provider
            self.save()

    # --- API Keys ---
    def get_api_key(self, provider: str) -> str:
        with self._lock:
            val = self.data.get("api_keys", {}).get(provider, "")
            return self._decrypt_key(val)

    def set_api_key(self, provider: str, key: str):
        with self._lock:
            if 'api_keys' not in self.data:
                self.data['api_keys'] = {}
            self.data['api_keys'][provider] = self._encrypt_key(key)
            self.save()

    def get_provider_model(self, provider: str) -> str:
        spec = get_provider_spec(provider)
        fallback = spec.default_model if spec else ""
        models = self.data.get("models")
        if isinstance(models, dict):
            val = models.get(provider)
            if isinstance(val, str) and val.strip():
                return val.strip()
        legacy_key = f"{provider}_model"
        legacy = self.data.get(legacy_key)
        if isinstance(legacy, str) and legacy.strip():
            return legacy.strip()
        if provider == PROVIDER_GEMINI:
            return self.data.get("gemini_model", fallback or DEFAULT_GEMINI_MODEL)
        if provider == PROVIDER_GROQ:
            return self.data.get("groq_model", fallback or "openai/gpt-oss-120b")
        return fallback

    def set_provider_model(self, provider: str, model: str):
        with self._lock:
            if "models" not in self.data or not isinstance(self.data["models"], dict):
                self.data["models"] = copy.deepcopy(_default_models())
            self.data["models"][provider] = model
            legacy_key = f"{provider}_model"
            if legacy_key in self.data or provider in (PROVIDER_GEMINI, PROVIDER_GROQ):
                self.data[legacy_key] = model
            self.save()

    def get_gemini_model(self) -> str:
        return self.get_provider_model(PROVIDER_GEMINI)

    def set_gemini_model(self, model: str):
        self.set_provider_model(PROVIDER_GEMINI, model)

    def get_groq_model(self) -> str:
        return self.get_provider_model(PROVIDER_GROQ)

    def set_groq_model(self, model: str):
        self.set_provider_model(PROVIDER_GROQ, model)

    def __getattr__(self, name: str):
        if name.startswith("get_") and name.endswith("_model"):
            provider = name[4:-6]
            if get_provider_spec(provider):
                return lambda: self.get_provider_model(provider)
        if name.startswith("set_") and name.endswith("_model"):
            provider = name[4:-6]
            if get_provider_spec(provider):

                def _setter(model: str, p=provider):
                    self.set_provider_model(p, model)

                return _setter
        raise AttributeError(name)

    def is_first_run(self) -> bool:
        """True when config.json was created on this launch."""
        return self._was_created

    def needs_setup(self) -> bool:
        """True when Settings should open on startup (first run or missing API key)."""
        if self.is_first_run():
            return True
        provider = self.get_provider()
        if provider == PROVIDER_GOOGLE_FREE:
            return False
        if provider in PROVIDERS_NEED_API_KEY and not self.get_api_key(provider):
            return True
        return False

    # --- Hotkeys ---
    def get_hotkeys(self) -> list:
        return self.data.get('hotkeys', [])

    def add_hotkey(self, key_combo: str, lang_code: str, lang_name: str, mode: str) -> str:
        hotkey_id = str(uuid.uuid4())
        entry = {
            "id": hotkey_id,
            "key_combo": key_combo,
            "target_language_code": lang_code,
            "target_language_name": lang_name,
            "mode": mode
        }
        with self._lock:
            self.data.setdefault('hotkeys', []).append(entry)
            self.save()
        return hotkey_id

    def remove_hotkey(self, hotkey_id: str):
        with self._lock:
            self.data['hotkeys'] = [
                hk for hk in self.data.get('hotkeys', []) if hk.get('id') != hotkey_id
            ]
            self.save()

    def update_hotkey(self, hotkey_id: str, **kwargs):
        with self._lock:
            for hk in self.data.get('hotkeys', []):
                if hk.get('id') == hotkey_id:
                    hk.update(kwargs)
                    break
            self.save()

    # --- Auto-start ---
    def _apply_first_run_autostart(self) -> None:
        """On first launch, persist Windows Run entry when autostart defaults to ON."""
        if not self._was_created or not self.data.get("auto_start"):
            return
        if not self.set_auto_start(True):
            logging.warning("First-run autostart registry update failed")

    def is_auto_start(self) -> bool:
        return bool(self.data.get("auto_start", False))

    def set_auto_start(self, enabled: bool) -> bool:
        try:
            import winreg
            from autostart_util import (
                RUN_REG_SUBKEY,
                RUN_REG_VALUE,
                cleanup_legacy_autostart_in_key,
                resolve_autostart_target,
            )

            target_exe = None
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                RUN_REG_SUBKEY,
                0,
                winreg.KEY_READ | winreg.KEY_SET_VALUE,
            ) as key:
                if enabled:
                    if getattr(sys, 'frozen', False):
                        target_exe = resolve_autostart_target(sys.executable)
                        exe_path = f'"{target_exe}" {WINDOWS_AUTOSTART_ARG}'
                    else:
                        main_path = os.path.abspath(os.path.join(
                            os.path.dirname(__file__), 'main.py'
                        ))
                        exe_path = f'"{sys.executable}" "{main_path}"'
                    winreg.SetValueEx(key, RUN_REG_VALUE, 0, winreg.REG_SZ, exe_path)
                else:
                    try:
                        winreg.DeleteValue(key, RUN_REG_VALUE)
                    except FileNotFoundError:
                        pass
                cleanup_legacy_autostart_in_key(
                    key,
                    exclude_exe=target_exe if enabled else None,
                )
            with self._lock:
                self.data['auto_start'] = enabled
                self.save()
            return True
        except Exception as e:
            logging.warning("Failed to update auto-start registry: %s", e)
            return False

    # --- Update preferences ---
    def get_skipped_versions(self) -> list:
        with self._lock:
            return list(self.data.get('skipped_versions', []))

    def is_version_skipped(self, version: str) -> bool:
        """True while user chose Skip for this release (remind again after expiry)."""
        import time

        with self._lock:
            until_map = self.data.get("version_skip_until") or {}
            until = until_map.get(version, 0)
            if until and time.time() < until:
                return True
            if until and time.time() >= until:
                until_map.pop(version, None)
                self.data["version_skip_until"] = until_map
                self.save()
            return False

    def skip_version(self, version: str, days: int = 7):
        import time

        with self._lock:
            until_map = self.data.setdefault("version_skip_until", {})
            until_map[version] = time.time() + (days * 86400)
            self.save()

    def get_snooze_until(self) -> float:
        with self._lock:
            return self.data.get('snooze_update_until', 0)

    def snooze_update(self, days: int = 1):
        import time
        with self._lock:
            self.data['snooze_update_until'] = time.time() + (days * 86400)
            self.save()


def is_windows_autostart_launch() -> bool:
    return WINDOWS_AUTOSTART_ARG in sys.argv

