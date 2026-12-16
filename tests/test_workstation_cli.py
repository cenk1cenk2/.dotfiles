from __future__ import annotations

import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import click
from click.testing import CliRunner

BIN = Path(__file__).resolve().parents[1] / "scripts/.local/bin"
Update = runpy.run_path(str(BIN / "update"))["Update"]
Tunnel = runpy.run_path(str(BIN / "ssh-tunnel"))["Tunnel"]


Queue = runpy.run_path(str(BIN / "qf"))["Queue"]
Upload = runpy.run_path(str(BIN / "upload"))["Upload"]
ArgoCore = runpy.run_path(str(BIN / "argocd-core"))["ArgoCore"]


class UpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.run = self.enterContext(patch("subprocess.run"))
        self.run.return_value.returncode = 0
        self.runner = CliRunner()

    def test_bad_arguments_never_run_maintenance(self) -> None:
        for args in [
            [""],
            ["sytem"],
            ["--unknown"],
            ["mise", "extra"],
            ["system", "--bad"],
        ]:
            self.assertEqual(self.runner.invoke(Update.cli, args).exit_code, 2)
        self.run.assert_not_called()

    def test_full_update(self) -> None:
        result = self.runner.invoke(Update.cli, ["-f"])
        self.assertEqual(result.exit_code, 0, result.output)
        calls = self.run.call_args_list
        self.assertEqual(
            [c.kwargs["cwd"] for c in calls if c.args[0][:2] == ("git", "fetch")],
            [Path.home() / p for p in (".config/nvim", ".agents", ".dotfiles")],
        )
        commands = [c.args[0] for c in calls]
        self.assertIn(("yay", "-Syu", "--noconfirm", "--devel"), commands)
        self.assertIn(("mise", "upgrade", "--yes"), commands)
        self.assertEqual(commands[-1], ("task", "deploy:run"))

    def test_check_only(self) -> None:
        self.run.side_effect = [
            Mock(returncode=2),
            Mock(returncode=0),
            Mock(returncode=0),
        ]
        for args in [["system", "-cp"], ["mise", "--check"]]:
            self.assertEqual(self.runner.invoke(Update.cli, args).exit_code, 0)
        self.assertEqual(
            [c.args[0] for c in self.run.call_args_list],
            [
                ("checkupdates",),
                ("yay", "-Qu", "--aur"),
                ("mise", "upgrade", "--dry-run"),
            ],
        )

    def test_failed_merge_stops_deployment(self) -> None:
        self.run.side_effect = [Mock(returncode=n) for n in (0, 1, 0, 0, 1)]
        result = self.runner.invoke(Update.cli, ["dotfiles"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(
            self.run.call_args.args[0], ("git", "merge", "--ff-only", "FETCH_HEAD")
        )

    def test_failed_upgrade_skips_cache_clear(self) -> None:
        self.run.return_value.returncode = 1
        self.assertEqual(self.runner.invoke(Update.cli, ["mise"]).exit_code, 1)
        self.run.assert_called_once()

    def test_partial_run_reports_failure_and_remaining_steps(self) -> None:
        def fail_system(cmd, **kwargs):
            return Mock(returncode=1 if cmd[0] == "yay" else 0)

        self.run.side_effect = fail_system
        result = self.runner.invoke(Update.cli, ["-f"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("update system", result.output)
        self.assertIn("Failed", result.output)
        self.assertEqual(result.output.count("Skipped"), 2)
        self.assertEqual(self.run.call_args.args[0][0], "yay")

    def test_compact_logs_keep_failure_details_and_prompts(self) -> None:
        update = Update(force=False, verbose=False, full=False)
        update.compact = True

        def emit(cmd, **kwargs):
            if cmd[0] == "yay":
                self.assertIs(kwargs["stderr"], sys.stderr)
                return Mock(returncode=0)
            print("full diagnostic", file=kwargs["stderr"])
            return Mock(returncode=1)

        self.run.side_effect = emit
        with patch("sys.stderr", new_callable=io.StringIO) as errors:
            update.run("yay")
            with self.assertRaises(click.ClickException):
                update.run("nvim", collapse="Plugins")
            self.assertIn("full diagnostic", errors.getvalue())

    def test_check_result_is_not_reported_as_an_upgrade(self) -> None:
        result = self.runner.invoke(Update.cli, ["mise", "--check"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Checked", result.output)
        self.assertNotIn("\x1b[", result.output)


class TunnelTest(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Tunnel, "root", root))
        self.run = self.enterContext(patch("subprocess.run"))
        self.run.return_value.returncode = 0
        self.runner = CliRunner()

    def test_validate_all_ports_before_connecting(self) -> None:
        for port in ["0", "65536", "1:0", "1:", "10-1", "x", "1-4", "2:90"]:
            result = self.runner.invoke(Tunnel.cli, ["start", "dev", "2", port])
            self.assertEqual(result.exit_code, 2, port)
        for args in [
            ["start", "--name", "../dev", "dev", "80"],
            ["stop", "../dev"],
            ["stop"],
        ]:
            self.assertEqual(self.runner.invoke(Tunnel.cli, args).exit_code, 2)
        self.run.assert_not_called()

    def test_session_lifecycle(self) -> None:
        session = Tunnel("dev")

        def fake_ssh(cmd: list[str], **kwargs: object) -> Mock:
            if "-M" in cmd:
                session.socket.touch()
            return Mock(returncode=0)

        self.run.side_effect = fake_ssh
        result = self.runner.invoke(
            Tunnel.cli, ["start", "dev", "80", "1234:443", "7-8"]
        )
        self.assertEqual(result.exit_code, 0, result.output)
        cmd = self.run.call_args.args[0]
        self.assertIn("ExitOnForwardFailure=yes", cmd)
        self.assertEqual(cmd.count("-L"), 4)
        self.assertIn("127.0.0.1:1234:localhost:443", cmd)
        self.assertEqual(
            self.runner.invoke(Tunnel.cli, ["start", "dev", "82"]).exit_code, 1
        )
        self.assertEqual(self.runner.invoke(Tunnel.cli, ["stop", "de"]).exit_code, 1)
        self.run.assert_called_once()
        self.assertIn("active", self.runner.invoke(Tunnel.cli, ["list"]).output)
        self.assertEqual(self.runner.invoke(Tunnel.cli, ["stop", "dev"]).exit_code, 0)
        cmd = self.run.call_args.args[0]
        self.assertIn(str(session.socket), cmd)
        self.assertIn("exit", cmd)
        self.assertFalse(session.directory.exists())

    def test_failed_forward_does_not_reserve_name(self) -> None:
        self.run.return_value.returncode = 255
        self.assertEqual(
            self.runner.invoke(Tunnel.cli, ["start", "dev", "80"]).exit_code, 1
        )
        self.assertFalse(Tunnel("dev").directory.exists())


class CompletionTest(unittest.TestCase):
    def test_completion_never_runs_the_command(self) -> None:
        with patch("subprocess.run") as run:
            for cls, name in [
                (Update, "update"),
                (Tunnel, "ssh-tunnel"),
                (Upload, "upload"),
                (ArgoCore, "argocd-core"),
                (Queue, "qf"),
            ]:
                result = CliRunner().invoke(
                    cls.cli, ["completion", "zsh"], prog_name=name
                )
                self.assertEqual(result.exit_code, 0, result.output)
                self.assertIn(f"_{name.replace('-', '_')}_completion()", result.stdout)
            run.assert_not_called()

    def test_stop_completes_only_matching_sessions(self) -> None:
        with (
            tempfile.TemporaryDirectory() as root,
            patch.object(Tunnel, "root", Path(root)),
        ):
            for name in ("work", "dev"):
                session = Tunnel(name)
                session.directory.mkdir()
                session.description.touch()
            result = CliRunner().invoke(
                Tunnel.cli,
                [],
                prog_name="ssh-tunnel",
                env={
                    "_SSH_TUNNEL_COMPLETE": "zsh_complete",
                    "COMP_WORDS": "ssh-tunnel stop de",
                    "COMP_CWORD": "2",
                },
            )
            self.assertIn("dev", result.stdout)
            self.assertNotIn("work", result.stdout)


class QueueTest(unittest.TestCase):
    def test_picker_preserves_ids_and_one_row_per_task(self) -> None:
        tasks = {
            "123": {
                "command": "echo 'hi | there'\n42\tsecond line",
                "group": "default",
                "path": "/tmp",
                "status": {"Running": {}},
            }
        }
        rows = Queue.rows(tasks)
        header, task = rows.splitlines()
        self.assertIn("STATUS", header)
        with patch(
            "subprocess.run", return_value=Mock(returncode=0, stdout="ctrl-p\n" + task)
        ):
            self.assertEqual(Queue.choose(tasks), ("ctrl-p", ["123"]))

    def test_bindings_run_directly_and_only_clean_ignores_selection(self) -> None:
        for key, args in {
            "ctrl-r": ["restart", "-ik", "1", "2"],
            "ctrl-k": ["kill", "1", "2"],
            "ctrl-q": ["remove", "1", "2"],
            "ctrl-x": ["clean"],
        }.items():
            with (
                self.subTest(key=key),
                patch.object(Queue, "tasks", side_effect=[{"1": {}, "2": {}}, {}]),
                patch.object(Queue, "choose", return_value=(key, ["1", "2"])),
                patch("subprocess.run", return_value=Mock(returncode=0)) as run,
            ):
                result = CliRunner().invoke(Queue.cli)
                self.assertEqual(result.exit_code, 0, result.output)
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0], ["pueue", *args])


class ArgoCoreTest(unittest.TestCase):
    def test_native_completion_is_isolated_and_cleaned_up(self) -> None:
        config = {"contexts": [{"name": "dev", "context": {"namespace": "other"}}]}
        paths = []

        def run(cmd: list[str], **kwargs) -> Mock:
            if cmd[0] == "kubectl":
                self.assertEqual(os.environ["KUBECONFIG"], "custom")
                self.assertIn("--minify", cmd)
                return Mock(returncode=0, stdout=json.dumps(config), stderr="")
            self.assertEqual(cmd[:2], ["argocd", "__complete"])
            self.assertEqual(cmd[-2:], ["app", ""])
            kube = Path(kwargs["env"]["KUBECONFIG"])
            argo = Path(cmd[cmd.index("--config") + 1])
            paths.extend([kube, argo])
            self.assertIn("core: true", argo.read_text())
            self.assertEqual(
                json.loads(kube.read_text())["contexts"][0]["context"]["namespace"],
                "argocd",
            )
            for path in paths:
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            return Mock(returncode=0)

        with patch("subprocess.run", side_effect=run):
            result = CliRunner().invoke(
                ArgoCore.cli,
                ["__complete", "dev", "app", ""],
                env={"KUBECONFIG": "custom"},
            )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(len(paths), 2)
        self.assertFalse(any(path.exists() for path in paths))

    def test_never_falls_back_to_another_context(self) -> None:
        other = {"contexts": [{"name": "other", "context": {}}]}
        with patch(
            "subprocess.run",
            return_value=Mock(returncode=0, stdout=json.dumps(other), stderr=""),
        ) as run:
            result = CliRunner().invoke(ArgoCore.cli, ["dev", "app", "list"])
            self.assertEqual(result.exit_code, 1)
            run.assert_called_once()


class UploadTest(unittest.TestCase):
    def setUp(self) -> None:
        self.path = (
            Path(self.enterContext(tempfile.TemporaryDirectory())) / "sample.txt"
        )
        self.path.write_bytes(b"a" * (5 * 1024 * 1024) + b"end")
        self.connection = Mock()
        self.enterContext(
            patch.dict(
                Upload.post.__globals__,
                HTTPSConnection=Mock(return_value=self.connection),
            )
        )
        self.runner = CliRunner()
        self.env = {"UP_KILIC_DEV_TOKEN": "test-token"}

    def test_streamed_chunks_and_finalize(self) -> None:
        bodies = []

        def request(method, url, body, headers) -> None:
            self.assertEqual(method, "POST")
            self.assertEqual(headers["apikey"], "test-token")
            if url.endswith("/add"):
                data = b"".join(body)
                self.assertEqual(len(data), int(headers["Content-Length"]))
                bodies.append(data)

        self.connection.request.side_effect = request
        response = self.connection.getresponse.return_value
        response.status = 200
        response.read.side_effect = [b'{"Result":"OK"}'] * 2 + [
            b'{"Result":"OK","FileInfo":{"UrlDownload":"download-url"}}'
        ]
        result = self.runner.invoke(
            Upload.cli, ["-c", "5", "-d", "2", str(self.path)], env=self.env
        )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("download-url", result.stdout)
        self.assertEqual(len(bodies), 2)
        self.assertIn(b'name="offset"\r\n\r\n5242880\r\n', bodies[1])
        self.assertIn(b"\r\n\r\nend\r\n", bodies[1])
        final = self.connection.request.call_args
        self.assertEqual(final.args[1], "/api/chunk/complete")
        self.assertEqual(final.kwargs["headers"]["allowedDownloads"], "2")
        for data in bodies:
            self.assertIn(final.kwargs["headers"]["uuid"].encode(), data)

    def test_rejects_small_chunks_and_never_completes_failed_upload(self) -> None:
        result = self.runner.invoke(
            Upload.cli, ["-c", "1", str(self.path)], env=self.env
        )
        self.assertEqual(result.exit_code, 2)
        self.connection.request.assert_not_called()
        self.connection.getresponse.return_value.status = 403
        result = self.runner.invoke(Upload.cli, [str(self.path)], env=self.env)
        self.assertEqual(result.exit_code, 1)
        self.connection.request.assert_called_once()
        self.assertNotIn("test-token", result.output)
