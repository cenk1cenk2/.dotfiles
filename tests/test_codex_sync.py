from __future__ import annotations

import io
import json
import os
import runpy
import shutil
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
synco = runpy.run_path(str(ROOT / "scripts/.local/bin/synco"))


class CodexSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = synco["Profile"]("test/codex", synco["Vendor"].CODEX, self.home)
        self.sync = synco["Synco"](
            synco["Archive"](self.home / "archive"), False, False
        )
        self.sync.STATE_DIR = self.home / "state"
        self.sync.backup_root = self.sync.STATE_DIR / "backup"
        self.report = synco["Report"](
            self.profile, base=synco["Base"](self.home / "base")
        )

    def test_plans(self) -> None:
        plans = {"plans/one.md", "plans/more/two.md"}
        for path in plans | {
            "plans/cache",
            "auth.json",
            "config.toml",
            "sessions/x.sqlite",
        }:
            target = self.home / path
            target.parent.mkdir(exist_ok=True, parents=True)
            target.touch()
        self.assertEqual(set(self.sync.scan_local(self.profile)), plans)
        for plan in plans:
            self.assertEqual(
                self.sync.merge_kind(self.profile, plan), synco["Merge"].NEWER
            )
            self.assertEqual(
                self.sync.policy(self.profile, plan), synco["Policy"].RETAIN
            )
        if shutil.which("rclone"):
            cmd = self.sync.rclone_command(
                "lsf",
                "--config",
                "/dev/null",
                "-R",
                "--files-only",
                *self.sync.filters(self.profile),
                str(self.home),
            )
            listed = subprocess.check_output(cmd, text=True, timeout=10)
            self.assertEqual(set(listed.splitlines()), plans)

    def test_retry_after_pull_and_refresh_after_local_changes(self) -> None:
        path = "sessions/rollout.jsonl"
        target = self.home / path
        target.parent.mkdir()
        target.write_text("test")
        self.report.steps.append(
            synco["Step"](path, synco["Action"].PULL, synco["Merge"].APPEND)
        )
        with patch.object(
            self.sync, "reindex", side_effect=[ValueError, None, None, None]
        ) as scan:
            with self.assertRaises(ValueError):
                self.sync.index_rollouts(self.report)
            self.report.steps.clear()
            self.report.local = self.sync.scan_local(self.profile)
            self.sync.index_rollouts(self.report)
            self.sync.index_rollouts(self.report)
            self.assertEqual(scan.call_count, 2)
            restored = self.home / "restored"
            restored.write_text("edit")
            shutil.copystat(target, restored)
            restored.replace(target)
            self.sync.index_rollouts(self.report)
            self.assertEqual(scan.call_count, 3)
            peer = self.home / "archived_sessions/peer.jsonl"
            peer.parent.mkdir()
            peer.touch()
            self.report.local = self.sync.scan_local(self.profile)
            self.sync.index_rollouts(self.report)
            self.assertEqual(scan.call_count, 4)

    def test_dry_run(self) -> None:
        self.sync.dry_run = True
        with (
            patch.object(self.sync, "check_clock"),
            patch.object(self.sync, "live_vendors", return_value=set()),
            patch.object(self.sync, "plan"),
            patch.object(self.sync, "console"),
            patch.object(self.sync, "index_rollouts") as index,
        ):
            self.sync.run_locked([self.profile])
            index.assert_not_called()

    def test_bad_scans_never_succeed(self) -> None:
        page = {"data": [], "nextCursor": None}
        loop = {"data": [], "nextCursor": "again"}
        for pages, exit_code, error in (
            ([{}], 0, TypeError),
            ([loop, loop], 0, ValueError),
            ([page, page], 1, subprocess.CalledProcessError),
            ([page, page], 0, subprocess.TimeoutExpired),
        ):
            with self.subTest(error=error):
                replies = [{"id": "initialize", "result": {}}]
                replies += [{"id": "thread/list", "result": p} for p in pages]
                proc = Mock(
                    pid=123,
                    returncode=exit_code,
                    stdin=io.StringIO(),
                    stdout=io.StringIO("".join(json.dumps(r) + "\n" for r in replies)),
                )
                if error is subprocess.TimeoutExpired:
                    proc.wait.side_effect = [subprocess.TimeoutExpired("codex", 30), 0]
                with (
                    patch.object(subprocess, "Popen", return_value=proc) as start,
                    patch("threading.Timer"),
                    patch.object(os, "killpg") as kill,
                    self.assertRaises(error),
                ):
                    self.sync.reindex(self.profile)
                self.assertEqual(
                    start.call_args.kwargs["env"]["CODEX_HOME"], str(self.home)
                )
                if error is subprocess.TimeoutExpired:
                    kill.assert_called_once_with(proc.pid, signal.SIGKILL)
