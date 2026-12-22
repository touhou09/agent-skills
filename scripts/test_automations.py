#!/usr/bin/env python3
import contextlib, io, json, pathlib, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import automations as au  # noqa: E402

WANT = au.janitor_want(f"path:{au.REPO}")


def janitor(enabled=True, **over):
    a = {"id": "J1", "name": au.JANITOR_NAME, "enabled": enabled, "rrule": WANT["trigger"], "prompt": WANT["prompt"],
         "precheck": {"command": WANT["precheck"], "timeoutSeconds": WANT["precheck-timeout"]},
         "workspaceId": f"x::{au.REPO}"}
    a.update(over)
    return a


LOAD = au.janitor_want(f"path:{au.REPO}", load=True)


def load_job(enabled=True, **over):
    return janitor(enabled, **{"id": "J2", "name": au.reap.LOAD_NAME, "rrule": LOAD["trigger"],
                               "precheck": {"command": LOAD["precheck"], "timeoutSeconds": LOAD["precheck-timeout"]}, **over})


class FakeOrca:
    """Stands in for `sh`: answers `orca automations list` from a list and records every other call."""
    def __init__(self, autos):
        self.autos, self.calls = autos, []

    def __call__(self, cmd):
        self.calls.append(cmd)
        if cmd[1:3] == ["automations", "list"]:
            out = json.dumps({"ok": True, "result": {"automations": self.autos}}) if self.autos is not None else ""
            return subprocess.CompletedProcess(cmd, 0 if self.autos is not None else 1, out, "boom")
        if str(au.REAP) in cmd and self.autos is not None:
            # A created job is listed from then on, as `apply` creating the janitor before janitor-load relies on.
            self.autos.append({"id": f"new{len(self.autos)}", "enabled": True,
                               "name": au.reap.LOAD_NAME if "--load" in cmd else au.JANITOR_NAME})
        return subprocess.CompletedProcess(cmd, 0, "created", "")

    def edits(self):
        return [c for c in self.calls if c[1:3] == ["automations", "edit"]]

    def schedules(self):
        return [c for c in self.calls if str(au.REAP) in c]


class Base(unittest.TestCase):
    def orca(self, autos, main=True):
        fake = FakeOrca(autos)
        for p in (mock.patch.object(au, "sh", fake), mock.patch.object(au.shutil, "which", return_value="/x/orca"),
                  mock.patch.object(au, "main_checkout", return_value=main)):
            p.start()
            self.addCleanup(p.stop)
        return fake


class JanitorLoad(Base):
    """The load job is a second Orca automation: its own name, trigger and `precheck --load`, found and fixed apart."""
    j = au.JanitorLoad()

    def test_shape(self):
        self.assertTrue(LOAD["precheck"].endswith("precheck --load"), LOAD["precheck"])
        self.assertNotEqual(LOAD["trigger"], WANT["trigger"])
        self.assertEqual(WANT["trigger"], "17 */3 * * *")

    def test_status_finds_only_its_own_job(self):
        self.orca([janitor()])
        self.assertEqual(self.j.status()[0], "absent")
        self.orca([janitor(), load_job()])
        self.assertEqual(self.j.status(), ("on", f"{LOAD['trigger']} · {au.REPO}"))

    def test_enable_fixes_its_own_drift(self):
        fake = self.orca([janitor(), load_job(precheck={"command": WANT["precheck"], "timeoutSeconds": 300})])
        self.assertEqual(self.j.enable(False)[0], 0)
        edit = fake.edits()[0]
        self.assertEqual((edit[edit.index("--id") + 1], edit[edit.index("--precheck") + 1]), ("J2", LOAD["precheck"]))

    def test_enable_absent_creates_with_load(self):
        fake = self.orca([janitor()])
        self.assertEqual(self.j.enable(False)[0], 0)
        self.assertIn("--load", fake.schedules()[0])

    def test_absent_follows_the_janitor(self):
        """apply must not turn reaping back on for a user who turned the janitor off, and the load job runs where
        the janitor was moved to."""
        for autos in ([janitor(enabled=False)], []):
            fake = self.orca(autos)
            code, msg = self.j.enable(False)
            self.assertEqual((code, fake.schedules()), (0, []), msg)
        fake = self.orca([janitor(workspaceId="x::/w/runner")])
        self.assertEqual(self.j.enable(False)[0], 0)
        argv = fake.schedules()[0]
        self.assertEqual(argv[argv.index("--workspace") + 1], "path:/w/runner")


class JanitorName(unittest.TestCase):
    def test_matches_what_reap_creates(self):
        argv = au.reap.schedule_cmd(au.REAP, au.reap.STATE, "path:x")
        self.assertEqual(argv[argv.index("--name") + 1], au.JANITOR_NAME)


class Janitor(Base):
    j = au.Janitor()

    def test_status(self):
        self.orca([])
        self.assertEqual(self.j.status()[0], "absent")
        self.orca([janitor()])
        self.assertEqual(self.j.status()[0], "on")
        self.orca([janitor(enabled=False)])
        self.assertEqual(self.j.status()[0], "off")
        self.orca(None)
        self.assertEqual(self.j.status()[0], "unknown")

    def test_status_names_drift(self):
        self.orca([janitor(rrule="17 */3 * * *" if WANT["trigger"] != "17 */3 * * *" else "0 * * * *")])
        self.assertIn("trigger", self.j.status()[1])

    def test_no_orca_cli(self):
        with mock.patch.object(au.shutil, "which", return_value=None):
            self.assertEqual(self.j.status()[0], "unknown")
            code, msg = self.j.enable(False)
        self.assertEqual(code, 1)
        self.assertIn("orca CLI", msg)

    def test_enable_absent_creates_through_reap_schedule(self):
        fake = self.orca([])
        self.assertEqual(self.j.enable(False)[0], 0)
        self.assertEqual([c[-2:] for c in fake.schedules()], [["schedule", "--write"]])

    def test_enable_absent_refuses_a_worktree(self):
        fake = self.orca([], main=False)
        code, msg = self.j.enable(False)
        self.assertEqual(code, 1)
        self.assertIn("worktree", msg)
        self.assertEqual(self.j.enable(True)[0], 1)
        self.assertEqual(fake.schedules(), [])

    def test_enable_when_on_changes_nothing(self):
        fake = self.orca([janitor()])
        self.assertEqual(self.j.enable(False), (0, "이미 켜져 있음"))
        self.assertEqual(fake.edits(), [])

    def test_enable_turns_on_and_fixes_drift(self):
        fake = self.orca([janitor(enabled=False, prompt="old")])
        self.assertEqual(self.j.enable(False)[0], 0)
        (edit,) = fake.edits()
        self.assertEqual(edit[edit.index("--prompt") + 1], WANT["prompt"])
        self.assertIn("--enabled", edit)
        self.assertNotIn("--trigger", edit)

    def test_timeout_drift_alone_still_passes_the_precheck(self):
        """orca rejects --precheck-timeout without --precheck."""
        fake = self.orca([janitor(precheck={"command": WANT["precheck"], "timeoutSeconds": 60}, prompt="old")])
        self.assertEqual(self.j.enable(False)[0], 0)
        (edit,) = fake.edits()
        self.assertEqual(edit[edit.index("--precheck") + 1], WANT["precheck"])
        self.assertEqual(edit[edit.index("--precheck-timeout") + 1], str(WANT["precheck-timeout"]))

    def test_drift_from_a_worktree_is_not_written(self):
        for here in (False, True):
            fake = self.orca([janitor(prompt="old")], main=False)
            self.assertEqual(self.j.enable(here), (0, "이미 켜져 있음"))
            self.assertEqual(fake.edits(), [])
            self.assertNotIn("다름", self.j.status()[1])

    def test_null_workspace(self):
        self.orca([janitor(workspaceId=None)])
        self.assertEqual(self.j.status()[0], "on")

    def test_disabled_without_drift_turns_on_from_a_worktree(self):
        fake = self.orca([janitor(enabled=False)], main=False)
        self.assertEqual(self.j.enable(False)[0], 0)
        self.assertEqual(fake.edits()[0][-2:], ["--enabled", "--json"])

    def test_disable(self):
        fake = self.orca([janitor()])
        self.assertEqual(self.j.disable()[0], 0)
        self.assertIn("--disabled", fake.edits()[0])
        for autos in ([janitor(enabled=False)], []):
            fake = self.orca(autos)
            self.assertEqual(self.j.disable(), (0, "이미 꺼져 있음 · janitor-load: 이미 꺼져 있음"))
            self.assertEqual(fake.edits(), [])

    def test_disable_turns_the_load_job_off_too(self):
        """Left on, the load job would go on reaping for a user who turned the janitor off."""
        fake = self.orca([janitor(), load_job()])
        self.assertEqual(self.j.disable()[0], 0)
        self.assertEqual([e[e.index("--id") + 1] for e in fake.edits()], ["J1", "J2"])
        self.assertTrue(all("--disabled" in e for e in fake.edits()))
        fake = self.orca([janitor(), load_job()])
        self.assertEqual(au.JanitorLoad().disable()[0], 0)
        self.assertEqual([e[e.index("--id") + 1] for e in fake.edits()], ["J2"])

    def test_enable_turns_a_disabled_load_job_back_on(self):
        """disable then enable janitor leaves both as they were; apply never turns a disabled job on."""
        fake = self.orca([janitor(enabled=False), load_job(enabled=False)])
        self.assertEqual(self.j.enable(False)[0], 0)
        self.assertEqual([e[e.index("--id") + 1] for e in fake.edits()], ["J1", "J2"])
        fake = self.orca([janitor(enabled=False)])
        self.assertEqual(self.j.enable(False)[0], 0)
        self.assertEqual(([e[e.index("--id") + 1] for e in fake.edits()], fake.schedules()), (["J1"], []))
        fake = self.orca([janitor(enabled=False), load_job(enabled=False)])
        self.assertEqual(au.JanitorLoad().enable(False)[0], 0)
        self.assertEqual([e[e.index("--id") + 1] for e in fake.edits()], ["J2"])
        # The refresh path on a running janitor leaves a load job the user turned off alone.
        fake = self.orca([janitor(), load_job(enabled=False)])
        self.assertEqual(self.j.enable(False), (0, "이미 켜져 있음"))
        self.assertEqual(fake.edits(), [])


class Pressure(unittest.TestCase):
    p = au.PressureWatch()

    def patch(self, loaded, spec, main=True, rc=0, disabled=False):
        self.install, self.uninstall = mock.Mock(return_value=rc), mock.Mock(return_value=rc)
        for p in (mock.patch.object(au.pressure, "loaded", return_value=loaded),
                  mock.patch.object(au.pressure, "plist_spec", return_value=spec),
                  mock.patch.object(au.pressure, "disabled", return_value=disabled),
                  mock.patch.object(au, "main_checkout", return_value=main),
                  mock.patch.object(au.sys, "platform", "darwin"),
                  mock.patch.object(au.pressure, "cmd_install", self.install),
                  mock.patch.object(au.pressure, "cmd_uninstall", self.uninstall)):
            p.start()
            self.addCleanup(p.stop)

    def current(self):
        return au.pressure.spec(au.pressure.config()["interval"])

    def test_default_on(self):
        self.assertTrue(self.p.default)

    def test_status(self):
        self.patch(False, None)
        self.assertEqual(self.p.status()[0], "absent")
        self.patch(True, self.current())
        self.assertEqual(self.p.status()[0], "on")
        self.patch(False, self.current())
        self.assertEqual(self.p.status()[0], "off")
        self.patch(True, {"ProgramArguments": ["python3", "/elsewhere/pressure.py", "round"]})
        self.assertIn("/elsewhere/pressure.py", self.p.status()[1])
        # Turned off with disable: off, which apply leaves alone, not absent, which apply turns on.
        self.patch(False, None, disabled=True)
        self.assertEqual(self.p.status()[0], "off")

    def test_enable(self):
        self.patch(False, None, disabled=True)
        self.assertEqual(self.p.enable(False), (0, "켬"))
        self.install.assert_called_once()
        self.patch(True, self.current())
        self.assertEqual(self.p.enable(False), (0, "이미 켜져 있음"))
        self.patch(False, None, main=False)
        self.assertEqual(self.p.enable(False)[0], 1)
        self.install.assert_not_called()
        self.patch(False, None)
        self.assertEqual(self.p.enable(False), (0, "켬"))
        self.install.assert_called_once()
        self.patch(False, None, rc=1)
        self.assertEqual(self.p.enable(False), (1, "실패 (위 출력)"))

    def test_disable(self):
        self.patch(False, None, disabled=True)
        self.assertEqual(self.p.disable(), (0, "이미 꺼져 있음"))
        self.uninstall.assert_not_called()
        # Never set up: disable still leaves the marker, so a later apply does not turn it on.
        self.patch(False, None)
        self.assertEqual(self.p.disable()[0], 0)
        self.uninstall.assert_called_once()
        self.patch(True, self.current())
        self.assertEqual(self.p.disable()[0], 0)
        self.uninstall.assert_called_once()

    def test_marker_round_trip(self):
        """uninstall leaves the marker and install clears it, so `pressure.py` by hand and setup agree."""
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(au.pressure.reap, "STATE", pathlib.Path(d)), \
                mock.patch.object(au.pressure, "DISABLED", pathlib.Path(d) / "pressure-disabled"), \
                mock.patch.object(au.pressure, "PLIST", pathlib.Path(d) / "agent.plist"), \
                mock.patch.object(au.pressure, "HERE", pathlib.Path(d) / "a" / "b" / "c"), \
                mock.patch.object(au.pressure.sys, "platform", "darwin"), \
                mock.patch.object(au.pressure, "config", return_value={"interval": 180}), \
                mock.patch.object(au.pressure.subprocess, "run",
                                  return_value=subprocess.CompletedProcess([], 0, "", "")), \
                contextlib.redirect_stdout(io.StringIO()):
            (pathlib.Path(d) / ".git").mkdir()
            self.assertFalse(au.pressure.disabled())
            self.assertEqual(au.pressure.cmd_uninstall(), 0)
            self.assertTrue(au.pressure.disabled())
            self.assertEqual(au.pressure.cmd_install(False), 0)
            self.assertFalse(au.pressure.disabled())


class Apply(Base):
    def setUp(self):
        p = mock.patch.object(au.PressureWatch, "status", return_value=("on", ""))
        p.start()
        self.addCleanup(p.stop)

    def test_turns_on_only_default_on_never_set_up(self):
        fake = self.orca([])
        with mock.patch.object(au.PressureWatch, "status", return_value=("absent", "")), \
                mock.patch.object(au.PressureWatch, "enable", return_value=(0, "켬")) as pr:
            self.assertEqual(au.cmd_apply(False), 0)
        pr.assert_called_once()
        self.assertEqual(["--load" in c for c in fake.schedules()], [False, True])

    def test_leaves_a_disabled_janitor_off(self):
        fake = self.orca([janitor(enabled=False), load_job(enabled=False)])
        self.assertEqual(au.cmd_apply(False), 0)
        self.assertEqual(fake.edits() + fake.schedules(), [])

    def test_leaves_a_disabled_pressure_watch_off(self):
        self.orca([janitor(), load_job()])
        with mock.patch.object(au.pressure, "loaded", return_value=False), \
                mock.patch.object(au.pressure, "plist_spec", return_value=None), \
                mock.patch.object(au.pressure, "disabled", return_value=True), \
                mock.patch.object(au.sys, "platform", "darwin"), \
                mock.patch.object(au.PressureWatch, "status", au.PressureWatch.status), \
                mock.patch.object(au.PressureWatch, "enable") as pr:
            self.assertEqual(au.cmd_apply(False), 0)
        pr.assert_not_called()

    def test_unknown_janitor_fails(self):
        self.orca(None)
        self.assertEqual(au.cmd_apply(False), 1)


class Cli(Base):
    def test_unknown_name(self):
        self.assertEqual(au.main(["enable", "nope"]), 2)

    def test_removed_automations_are_gone_and_their_old_keys_break_nothing(self):
        # A user who turned watch-prs, watch-mentions, preview-watch or share-server on before keeps their keys.
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        cfg = d / "agent-skills.json"
        cfg.write_text(json.dumps({"prs": {"orgs": ["acme"]}, "mentions": {"channels": ["C0FAKE"]},
                                   "share-server": {"root": "~/share"}, "reap": {"hours": 6}}))
        self.orca([janitor(), load_job()])
        with mock.patch.object(au.reap, "CONFIG", cfg), \
                mock.patch.object(au.PressureWatch, "status", return_value=("on", "")):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(au.main(["status", "--json"]), 0)
            rows = json.loads(out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(au.cmd_apply(False), 0)
        self.assertEqual([r["name"] for r in rows], ["janitor", "janitor-load", "pressure-watch"])
        self.assertEqual({r["state"] for r in rows}, {"on"})
        with contextlib.redirect_stderr(io.StringIO()):
            for gone in ("watch-prs", "watch-mentions", "preview-watch", "share-server"):
                self.assertEqual(au.main(["enable", gone]), 2)

if __name__ == "__main__":
    unittest.main()
