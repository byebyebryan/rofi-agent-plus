"""Exercise the remote Tab action through the real registry, with inert clients."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from rofi_agent_plus.actions import Actions
from rofi_agent_plus.config import DesktopConfig, DirectConfig
from rofi_agent_plus.desktop import Desktop, ProcessIdentity, Window, observe_process
from rofi_agent_plus.host_mesh import Mesh, MeshHost, Route
from rofi_agent_plus.model import parse_entry_reference, parse_inventory
from rofi_agent_plus.registry import Registry
from rofi_agent_plus.rofi import build_context, build_rows, run_rofi
from rofi_agent_plus.transport import HostResult, Transport
from rofi_agent_plus.usage import now_ms
from rofi_agent_plus.viewer import run_viewer

FIXTURES = Path(__file__).parent / "fixtures" / "direct-host"


class MoshPickerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root)))
        self.enterContext(patch.object(ProcessIdentity, "alive", return_value=True))
        self.layout = self.enterContext(patch("rofi_agent_plus.actions.validate_kitty_layout"))
        self.enterContext(
            patch("rofi_agent_plus.actions.kitty_command", return_value=["fake-kitty"])
        )
        self.process = observe_process(os.getpid())
        self.registry = Registry("a" * 64, self.root / "registry")
        self.desktop = Mock(spec=Desktop)
        self.desktop.generation = self.registry.generation
        self.desktop.match = Desktop.match
        self.desktop.windows.return_value = ()
        self.env = {"PATH": str(self.root)}
        for name in ("mosh", "ssh"):
            (self.root / name).touch(mode=0o700)
        mesh = Mesh(
            None,
            "ssh",
            3,
            1,
            (
                MeshHost("here", "Here", True, (), ()),
                MeshHost("snap", "Peer", False, (), (Route("MyPeer", 0),)),
            ),
        )
        self.transport = Transport(
            env=self.env, mesh=mesh, runner=Mock(side_effect=AssertionError("unexpected probe"))
        )
        self.spawn = Mock(return_value=SimpleNamespace(pid=os.getpid()))
        self.actions = Actions(
            self.desktop, self.registry, self.transport, env=self.env, popen=self.spawn
        )
        self.context = build_context(
            self.env,
            config=DirectConfig(DesktopConfig(), ()),
            desktop=self.desktop,
            registry=self.registry,
            transport=self.transport,
            actions=self.actions,
            cache_root=self.root / "cache",
            state_root=self.root / "state",
        )
        inventory = parse_inventory(json.loads((FIXTURES / "inventory.json").read_text()))
        self.target = inventory.targets[0]
        self.key = self.actions.target_id(self.target)
        self.ref = parse_entry_reference(
            json.loads((FIXTURES / "entry-reference.json").read_text())
        )
        self.host = HostResult("snap", "Peer", False, "partial", now_ms(), "MyPeer", inventory)
        self.context.cache.publish_host(self.host, mesh_revision=None)

    def rows(self):
        return [
            row
            for row in build_rows(
                self.context.cache.load(),
                registry=self.registry,
                desktop=self.desktop,
                windows=self.desktop.windows(),
            )
            if row.target_id == self.key
        ]

    def callback(self, retv=0, frame=None, row=None):
        env = {"ROFI_RETV": str(retv)}
        if frame is not None:
            env["ROFI_DATA"] = frame.split("\x00data\x1f")[1].replace("\x1e", "\n").split("\n")[0]
        if row:
            env["ROFI_INFO"] = json.dumps(row.info)
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(run_rofi(env, context=self.context), 0)
        return output.getvalue()

    def live(self, kind, focus_ns=0):
        number = len(self.desktop.windows()) + 1
        terminal = replace(self.process, pid=100 + number)
        record, _ = self.registry.reserve(
            target_id=self.key,
            target=self.target.wire,
            reference=self.ref.wire,
            request_id=f"{number:032x}",
            additional=True,
            owner=self.process,
            transport=self.transport.pin_entry("snap", mosh=kind == "mosh").to_json(),
        )
        self.registry.update(
            self.key,
            record.instance_id,
            state="live",
            terminal=terminal.wire(),
            wrapper=self.process.wire(),
            client=self.process.wire(),
        )
        title = "[mosh] Reconnecting" if kind == "mosh" else "A regular title"
        window = Window(number, terminal.pid, record.marker, title, False, focus_ns)
        self.desktop.windows.return_value += (window,)
        return record

    def test_remote_tab_cycle_both_ways_and_launch(self):
        (row,) = self.rows()
        initial = self.callback()
        self.assertIn("[Open]</span> · Open via Mosh · New window", initial)
        mosh = self.callback(16, initial, row)
        self.assertIn("prompt\x1fOpen via Mosh", mosh)
        self.assertIn("[Open via Mosh]", mosh)
        self.assertIn("keep-filter\x1ftrue", mosh)
        self.assertIn("keep-selection\x1ftrue", mosh)
        new = self.callback(16, mosh, row)
        self.assertIn("[New window]", new)
        self.assertIn("[Open via Mosh]", self.callback(17, new, row))
        self.assertIn("[Open]", self.callback(17, mosh, row))
        self.assertIn("[New window]", self.callback(17, initial, row))
        self.assertIn("[Open]", self.callback(16, new, row))
        self.spawn.assert_not_called()
        self.assertEqual(self.callback(1, mosh, row), "")
        self.spawn.assert_called_once()
        (record,) = self.registry.records(self.key)
        self.assertEqual(record.transport_kind, "mosh")
        self.assertEqual(record.value["transport"]["route"], "MyPeer")
        self.assertEqual(self.context.preferences.load().last_instance_id, record.instance_id)
        self.assertEqual(self.context.usage.statistics()[self.key].count, 1)
        self.assertIn("Mosh · opening", self.rows()[0].display)

    def test_local_row_skips_mosh_and_rejects_cross_row_enter(self):
        (remote,) = self.rows()
        frame = self.callback(16, self.callback(), remote)
        self.context.cache.publish_host(
            replace(self.host, local=True, route=None, observed_at=now_ms() + 1), mesh_revision=None
        )
        (local,) = self.rows()
        initial = self.callback()
        self.assertNotIn("via Mosh", initial)
        self.assertIn("[New window]", self.callback(16, initial, local))
        self.assertIn("only for remote", self.callback(1, frame, local))
        self.spawn.assert_not_called()
        self.assertFalse(self.context.usage.path.exists())

    def test_missing_client_refuses_mosh_but_default_open_still_uses_ssh(self):
        (self.root / "mosh").unlink()
        (row,) = self.rows()
        initial = self.callback()
        self.assertIn("Mosh is missing", self.callback(1, self.callback(16, initial, row), row))
        self.spawn.assert_not_called()
        self.assertFalse(self.context.usage.path.exists())
        self.assertEqual(self.callback(1, initial, row), "")
        self.assertEqual(self.registry.records(self.key)[0].transport_kind, "ssh")

    def test_ssh_sibling_launches_once_and_replay_cannot_replace_retired_mosh(self):
        self.live("ssh")
        (row,) = self.rows()
        self.assertIn("Window 1 · SSH", row.display)
        frame = self.callback(16, self.callback(), row)
        self.assertEqual(self.callback(1, frame, row), "")
        ssh, mosh = self.rows()
        self.assertEqual((ssh.record.transport_kind, mosh.record.transport_kind), ("ssh", "mosh"))
        self.assertEqual(self.callback(1, frame, row), "")
        pending = self.callback(16, self.callback(), ssh)
        self.assertIn("still opening", self.callback(1, pending, ssh))
        self.registry.update(self.key, mosh.instance_id, state="exited")
        self.live("mosh")
        self.assertIn("previous window has closed", self.callback(1, frame, row))
        self.desktop.focus.assert_not_called()
        self.spawn.assert_called_once()
        self.assertEqual(self.context.usage.statistics()[self.key].count, 1)

    def test_bad_action_or_replay_token_never_falls_back_to_ssh(self):
        (row,) = self.rows()
        frame = self.callback(16, self.callback(), row)
        for broken in (
            frame.replace('"action":"mosh"', '"action":"unknown"'),
            frame.replace('"requestId":"', '"requestId":"bad-'),
        ):
            self.assertIn("Invalid picker action", self.callback(1, broken, row))
        self.spawn.assert_not_called()
        self.assertFalse(self.context.usage.path.exists())

    def test_selected_mosh_wins_then_most_recent_live_sibling_without_probe(self):
        self.live("ssh", 500)
        recent = self.live("mosh", 100)
        older = self.live("mosh", 50)
        ssh, first, second = self.rows()
        self.assertIn("Window 2 · Mosh · Reconnecting", first.display)
        self.assertIn("Mosh", first.meta)
        self.assertEqual(ssh.mosh_instance_id, recent.instance_id)
        self.assertEqual(second.mosh_instance_id, older.instance_id)
        (self.root / "mosh").unlink()
        with patch.object(self.transport, "pin_entry", side_effect=AssertionError("pin on focus")):
            for row, expected in ((ssh, 2), (first, 2), (second, 3)):
                frame = self.callback(16, self.callback(), row)
                self.assertEqual(self.callback(1, frame, row), "")
                self.assertEqual(self.desktop.focus.call_args.args[0], expected)
            self.assertEqual(self.callback(1, self.callback(), ssh), "")
            self.assertEqual(self.desktop.focus.call_args.args[0], 1)
        self.assertEqual(self.layout.call_count, 4)
        self.spawn.assert_not_called()
        self.assertEqual(self.context.usage.statistics()[self.key].count, 4)

    def test_stale_or_wrong_transport_sibling_never_launches_or_focuses_ssh(self):
        self.live("ssh")
        mosh = self.live("mosh")
        ssh, _ = self.rows()
        frame = self.callback(16, self.callback(), ssh)
        self.registry.update(self.key, mosh.instance_id, state="exited")
        for row in (ssh, replace(ssh, mosh_instance_id=ssh.instance_id)):
            self.assertIn("selection is stale", self.callback(1, frame, row))
        self.spawn.assert_not_called()
        self.desktop.focus.assert_not_called()
        self.assertFalse(self.context.usage.path.exists())

    def test_new_window_remains_explicit_ssh_and_does_not_replace_mosh(self):
        self.live("mosh")
        (row,) = self.rows()
        self.assertEqual(self.callback(1, self.callback(17, self.callback(), row), row), "")
        self.assertEqual([r.record.transport_kind for r in self.rows()], ["mosh", "ssh"])
        self.spawn.assert_called_once()

    def test_viewer_runs_pinned_mosh_once_and_reports_client_failure(self):
        record = self.actions.open_target(self.target, self.ref, mosh=True)
        client = Mock(pid=os.getpid())
        client.wait.return_value = 7
        popen = Mock(return_value=client)
        errors = io.StringIO()
        status = run_viewer(
            self.registry.root,
            self.registry.generation,
            self.key,
            record.instance_id,
            env={"PATH": "/absent"},
            popen=popen,
            stdin=io.StringIO("\n"),
            stderr=errors,
            is_tty=True,
        )
        self.assertEqual(status, 1)
        popen.assert_called_once()
        self.assertEqual(popen.call_args.args[0][0], str(self.root / "mosh"))
        self.assertIn("mosh client exited with status 7", errors.getvalue())
        self.assertIn("Press Enter", errors.getvalue())
        self.assertEqual(
            self.registry.find_request(self.key, record.value["requestId"]).state, "failed"
        )
