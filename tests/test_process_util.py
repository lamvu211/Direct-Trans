import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from process_util import iter_directtrans_pids, kill_other_directtrans_processes


class TestProcessUtil(unittest.TestCase):
    def test_iter_directtrans_pids_parses_csv(self):
        stdout = (
            '"DirectTrans_v2.0.0.exe","100","Console","1","12,345 K"\n'
            '"chrome.exe","200","Console","1","50,000 K"\n'
            '"DirectTrans_v2.0.1.exe","300","Console","1","12,400 K"\n'
            '"DirectTransInstaller.exe","400","Console","1","5,000 K"\n'
            '"DirectTransSetup.exe","500","Console","1","5,000 K"\n'
            '"DirectTransHelper.exe","600","Console","1","5,000 K"\n'
        )
        with patch("process_util.run_hidden") as run_hidden:
            run_hidden.return_value.returncode = 0
            run_hidden.return_value.stdout = stdout
            pids = iter_directtrans_pids(exclude_pid=300)
        self.assertEqual(pids, [100])
        cmd = run_hidden.call_args[0][0]
        self.assertTrue(cmd[0].lower().endswith(os.path.join("system32", "tasklist.exe")))
        self.assertEqual(run_hidden.call_args[1].get("errors"), "replace")

    def test_iter_directtrans_pids_excludes_current(self):
        stdout = '"DirectTrans.exe","42","Console","1","10 K"\n'
        with patch("process_util.run_hidden") as run_hidden:
            run_hidden.return_value.returncode = 0
            run_hidden.return_value.stdout = stdout
            pids = iter_directtrans_pids(exclude_pid=42)
        self.assertEqual(pids, [])

    def test_iter_directtrans_pids_nonzero_returncode_returns_empty(self):
        with patch("process_util.run_hidden") as run_hidden:
            run_hidden.return_value.returncode = 1
            run_hidden.return_value.stdout = '"DirectTrans.exe","99","Console","1","10 K"\n'
            run_hidden.return_value.stderr = "access denied"
            pids = iter_directtrans_pids()
        self.assertEqual(pids, [])

    def test_kill_other_uses_system32_and_checks_returncode(self):
        tasklist_first = unittest.mock.MagicMock(
            returncode=0,
            stdout='"DirectTrans.exe","101","Console","1","10 K"\n',
            stderr="",
        )
        taskkill_ok = unittest.mock.MagicMock(returncode=0, stdout="", stderr="")
        tasklist_after = unittest.mock.MagicMock(returncode=0, stdout="", stderr="")
        with patch(
            "process_util.run_hidden",
            side_effect=[tasklist_first, taskkill_ok, tasklist_after],
        ) as run_hidden:
            killed = kill_other_directtrans_processes(exclude_pid=999, wait_seconds=0.5)
        self.assertTrue(killed)
        kill_call = run_hidden.call_args_list[1]
        self.assertTrue(
            kill_call[0][0][0].lower().endswith(os.path.join("system32", "taskkill.exe"))
        )
        self.assertEqual(kill_call[1].get("errors"), "replace")

    def test_kill_other_returns_false_when_taskkill_fails(self):
        tasklist_first = unittest.mock.MagicMock(
            returncode=0,
            stdout='"DirectTrans.exe","101","Console","1","10 K"\n',
            stderr="",
        )
        taskkill_fail = unittest.mock.MagicMock(
            returncode=128, stdout="", stderr="ERROR: Access denied"
        )
        with patch(
            "process_util.run_hidden",
            side_effect=[tasklist_first, taskkill_fail],
        ):
            killed = kill_other_directtrans_processes(exclude_pid=999, wait_seconds=0.1)
        self.assertFalse(killed)


if __name__ == "__main__":
    unittest.main()
