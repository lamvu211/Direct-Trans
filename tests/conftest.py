"""Pytest fixtures: isolate tests from real Windows profile paths."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_user_profile(monkeypatch, tmp_path):
  root = tmp_path / "user_profile"
  appdata = root / "AppData" / "Roaming"
  localappdata = root / "AppData" / "Local"
  appdata.mkdir(parents=True)
  localappdata.mkdir(parents=True)
  monkeypatch.setenv("APPDATA", str(appdata))
  monkeypatch.setenv("LOCALAPPDATA", str(localappdata))
  direct = appdata / "DirectTrans"
  direct.mkdir(parents=True, exist_ok=True)
  direct_local = localappdata / "DirectTrans"
  direct_local.mkdir(parents=True, exist_ok=True)
  yield
