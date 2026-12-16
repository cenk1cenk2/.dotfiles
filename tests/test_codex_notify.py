from __future__ import annotations

import json
import os
import runpy
import sqlite3
import tempfile
import tomllib
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner
from dotlib import agents

ROOT = Path(__file__).resolve().parents[1]
hook = runpy.run_path(str(ROOT / "wayland/.config/wayland/scripts/notify.py"))
Notify = hook["Notify"]


class CodexNotifyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(agents, "WAITING", self.home / "waiting.json"))
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(self.home)))
        self.focus = self.enterContext(
            patch.object(Notify, "focused", return_value=False)
        )
        module = Notify.alarm.__globals__
        self.play = self.enterContext(patch.object(module["Chime"], "play"))
        self.enterContext(
            patch.dict(
                module,
                {
                    "ancestor": lambda _: None,
                    "own_pane": lambda: None,
                    "create_logger": lambda _: None,
                    "Settings": lambda: self,
                },
            )
        )
        self.vendors = dict.fromkeys(("codex", "amp", "opencode"), self)
        self.waiting = self.chime = True
        self.bell = self.popup = False
        self.db = self.home / "thread_history_1.sqlite"

    def send(self, event: str, vendor: str = "codex", **fields) -> None:
        payload = {"hook_event_name": event, "session_id": "s", "turn_id": "t"}
        result = CliRunner().invoke(
            Notify.cli,
            [vendor, "test"],
            input=json.dumps(payload | fields),
            catch_exceptions=False,
        )
        self.assertEqual(result.exit_code, 0, result.output)

    def test_only_real_events(self) -> None:
        for event in ("Question", "SubagentStop", "unknown"):
            self.send(event)
        self.send("Stop", turn_id=None)
        self.send("Stop", last_assistant_message=[])
        self.play.assert_not_called()
        self.send("Question", "opencode", tool_name="Which one?")
        self.send("Stop", "amp")
        self.assertEqual(self.play.call_count, 2)

    def test_only_one_terminal_bell(self) -> None:
        config = tomllib.loads(
            (ROOT / "wayland/.config/wayland/agents.toml").read_text()
        )
        features = hook["Features"](**config["vendors"]["codex"])
        self.assertFalse(features.bell)
        self.assertTrue(features.chime and features.popup and features.waiting)

    def test_stop_wins_even_after_dismissal(self) -> None:
        self.send("PermissionRequest")
        self.send("PermissionRequest")
        self.send("Stop", last_assistant_message="done")
        (entry,) = agents.waiting(None)
        self.assertEqual((entry["event"], entry["context"]), ("Stop", "done"))
        agents.edit_waiting(lambda _: [])
        self.send("Stop")
        self.send("PermissionRequest")
        self.assertEqual(agents.waiting(None), [])
        self.assertEqual(self.play.call_count, 3)
        self.assertFalse(self.db.exists())

    def test_watched_stop_retires_approval(self) -> None:
        self.send("PermissionRequest")
        self.focus.return_value = True
        self.send("Stop")
        self.focus.return_value = False
        self.send("PermissionRequest")
        self.assertEqual(agents.waiting(None), [])
        self.play.assert_called_once()

    def test_no_waiting_and_account_isolation(self) -> None:
        self.waiting = False
        self.send("Stop")
        self.send("Stop")
        with patch.dict(os.environ, CODEX_HOME=str(self.home / "other")):
            self.send("Stop")
        self.assertEqual(self.play.call_count, 2)
        self.assertEqual(agents.waiting(None), [])

    def test_quiet_stop_preserves_another_turn_in_the_same_pane(self) -> None:
        with patch.dict(Notify.alarm.__globals__, {"own_pane": lambda: "%1"}):
            self.send("PermissionRequest", turn_id="next")
            self.focus.return_value = True
            self.send("Stop")
            self.send("PermissionRequest", turn_id="other")
            self.assertEqual(agents.waiting(None)[0]["turn_id"], "next")
            self.send("Stop", turn_id="next")
            self.assertEqual(agents.waiting(None), [])

    def test_concurrent_stops(self) -> None:
        def stop(_: int) -> bool:
            return Notify.record(
                "Codex",
                "test",
                {"session_id": "s", "turn_id": "t", "hook_event_name": "Stop"},
                "/",
                "done",
                "",
                False,
                True,
            )

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(stop, range(8))), 1)

    def test_projection_lag_and_new_turn(self) -> None:
        with closing(sqlite3.connect(self.db, autocommit=True)) as db:
            db.execute(
                "CREATE TABLE thread_turns(thread_id, turn_id, rollout_ordinal, status)"
            )
            db.execute("INSERT INTO thread_turns VALUES ('s','t',1,'inProgress')")
            self.send("PermissionRequest")
            self.assertEqual(len(agents.waiting(None)), 1)
            db.execute("UPDATE thread_turns SET status='completed'")
            self.assertEqual(agents.waiting(None), [])
            self.send("PermissionRequest")
            self.play.assert_called_once()
            self.send("Stop", turn_id="next")
            db.execute("INSERT INTO thread_turns VALUES ('s','next',2,'inProgress')")
            db.execute("INSERT INTO thread_turns VALUES ('other','t',3,'completed')")
            self.assertEqual(agents.waiting(None)[0]["turn_id"], "next")
            db.execute("BEGIN EXCLUSIVE")
            self.assertEqual(len(agents.waiting(None)), 1)
            db.execute("ROLLBACK")
            db.execute("INSERT INTO thread_turns VALUES ('s','new',3,'inProgress')")
            self.assertEqual(agents.waiting(None), [])
            self.send("Stop")
            self.assertEqual(self.play.call_count, 2)
