import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestReleaseScriptsAndIss(unittest.TestCase):
    def test_make_manifest_and_checksums_use_exact_version_no_glob(self):
        with tempfile.TemporaryDirectory() as td:
            dist = Path(td)
            # Create older version artifacts that must NOT be picked up
            (dist / "DirectTrans_v1.0.0.exe").write_bytes(b"old")
            (dist / "dtlauncher_v1.0.0.exe").write_bytes(b"old")
            (dist / "DirectTrans-Setup_v1.0.0.exe").write_bytes(b"old")

            # Missing target version -> must fail
            res_fail = subprocess.run(
                [
                    "pwsh",
                    "-NoProfile",
                    "-File",
                    str(ROOT / "scripts" / "make_manifest.ps1"),
                    "-Version",
                    "3.0.0",
                    "-DistDir",
                    str(dist),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(res_fail.returncode, 0)

            # Create exact 3.0.0 files
            (dist / "DirectTrans_v3.0.0.exe").write_bytes(b"app-3.0.0")
            (dist / "dtlauncher_v3.0.0.exe").write_bytes(b"launcher-3.0.0")
            (dist / "DirectTrans-Setup_v3.0.0.exe").write_bytes(b"setup-3.0.0")

            res_man = subprocess.run(
                [
                    "pwsh",
                    "-NoProfile",
                    "-File",
                    str(ROOT / "scripts" / "make_manifest.ps1"),
                    "-Version",
                    "3.0.0",
                    "-DistDir",
                    str(dist),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_man.returncode, 0, res_man.stderr)

            manifest = json.loads((dist / "release-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema"], 1)
            self.assertEqual(manifest["version"], "3.0.0")
            self.assertEqual(manifest["app_protocol"], 1)
            self.assertEqual(manifest["launcher_protocol"], 1)
            self.assertEqual(manifest["config_schema"], 1)
            self.assertEqual(manifest["files"]["setup"]["name"], "DirectTrans-Setup_v3.0.0.exe")
            self.assertEqual(manifest["files"]["app"]["size"], len(b"app-3.0.0"))

            res_sum = subprocess.run(
                [
                    "pwsh",
                    "-NoProfile",
                    "-File",
                    str(ROOT / "scripts" / "make_checksums.ps1"),
                    "-Version",
                    "3.0.0",
                    "-DistDir",
                    str(dist),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_sum.returncode, 0, res_sum.stderr)
            lines = (dist / "SHA256SUMS.txt").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 4)
            names = [line.split("  ", 1)[1] for line in lines]
            self.assertEqual(
                names,
                [
                    "DirectTrans-Setup_v3.0.0.exe",
                    "DirectTrans_v3.0.0.exe",
                    "dtlauncher_v3.0.0.exe",
                    "release-manifest.json",
                ],
            )

    def test_iss_code_section_has_no_leading_brackets_and_is_hkcu_only(self):
        iss_text = (ROOT / "installer" / "directtrans.iss").read_text(encoding="utf-8")
        self.assertIn("PrivilegesRequired=lowest", iss_text)
        self.assertIn("RestartApplications=no", iss_text)
        self.assertIn(r"{localappdata}\Programs\DirectTrans", iss_text)
        self.assertNotIn("HKEY_LOCAL_MACHINE", iss_text)
        self.assertNotIn("HKLM", iss_text)
        self.assertIn("CheckIntentExpectedHashes", iss_text)
        self.assertIn("RetryMs < 60000", iss_text)
        self.assertIn("CloseRunningAppForUninstall", iss_text)
        self.assertIn("Removed stale HKCU Run autostart", iss_text)
        self.assertIn("AcquireNamedMutex(MUTEX_A_NAME", iss_text)

        code_idx = iss_text.index("[Code]")
        code_body = iss_text[code_idx + len("[Code]") :]
        for lineno, line in enumerate(code_body.splitlines(), start=1):
            self.assertFalse(
                re.match(r"^\s*\[", line),
                f"Line {lineno} in [Code] starts with '[' which breaks ISCC.exe: {line!r}",
            )


if __name__ == "__main__":
    unittest.main()
