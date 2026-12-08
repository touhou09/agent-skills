"""An opted-in lead resumes only from a verified transient, stalled goal."""
import copy
import datetime as dt
import fcntl
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import lead_retry


class World:
    def __init__(self):
        self.target = {"run": "run_one", "terminal": "term_lead", "worktree": "repo::/tmp/project",
                       "runtime": "runtime_one", "incarnation": "process_one", "session": "session_one",
                       "generation": 4, "model_label": "GPT-Example"}
        self.cfg = {"targets": [self.target]}
        self.state = "done"
        self.interrupted = False
        self.draft = ""
        self.error = "Selected model is at capacity. Please try a different model."
        self.goal = "Goal stalled (/goal resume)"
        self.model = "GPT-Example"
        self.output = 1000
        self.gates = []
        self.runtime = "runtime_one"
        self.owner = "term_lead"
        self.incarnation = "process_one"
        self.session = "session_one"
        self.accepted = True
        self.ambiguous = False
        self.calls = []
        self.sends = []
        self.before_gate = None

    def call(self, *args):
        self.calls.append(args)
        if args[:2] == ("orchestration", "run-list"):
            result = {"runs": [{"id": "run_one", "coordinator_handle": self.owner,
                                "consumer_generation": 4, "legacy": 0}]}
        elif args[:2] == ("orchestration", "gate-list"):
            if self.before_gate:
                self.before_gate()
            result = {"gates": self.gates}
        elif args[:2] == ("terminal", "show"):
            result = {"terminal": {"handle": "term_lead", "worktreeId": self.target["worktree"],
                                   "incarnationId": self.incarnation, "agentIdentity": "codex", "orphaned": False,
                                   "connected": True, "writable": True, "lastOutputAt": self.output}}
        elif args[:2] == ("worktree", "ps"):
            result = {"worktrees": [{"path": "/tmp/project", "agents": [{"address": "term_lead", "orcaSessionId": self.session,
                        "agentType": "codex", "hasLivePty": True, "state": self.state,
                        "mainAgent": {"state": self.state}, "interrupted": self.interrupted}]}]}
        elif args[:2] == ("terminal", "read"):
            result = {"terminal": {"handle": "term_lead", "status": "running", "source": "screen",
                       "draft": self.draft, "tail": ["■ " + self.error, "› Ask Codex to do anything",
                       self.model + " high · project · " + self.model + " · high · " + self.goal]}}
        elif args[:2] == ("terminal", "send"):
            self.sends.append(args)
            if self.ambiguous:
                raise TimeoutError("ambiguous transport")
            self.output += 1
            result = {"send": {"accepted": self.accepted, "prompt": {"requestId": "request_one",
                      "processIncarnation": self.incarnation, "stages": ["input_accepted", "turn_started"]}}}
        else:
            raise AssertionError(args)
        return {"ok": True, "result": result, "_meta": {"runtimeId": self.runtime}}


class LeadRetry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.world = World()

    def tick(self, at, **kw):
        return lead_retry.tick(self.root, self.world.cfg, self.world.call, now=at, **kw)

    def row(self):
        return lead_retry.rows(self.root)[0]

    def test_disabled_by_default_and_no_native_calls(self):
        self.world.cfg = {}
        self.assertEqual(self.tick(100), [])
        self.assertEqual(self.world.calls, [])

    def test_exact_backoff_and_three_attempt_cap_survive_controller_restart(self):
        self.tick(100)
        self.assertEqual(self.row()["next_at"], 160)
        self.tick(159)
        self.assertFalse(self.world.sends)
        for at, next_at in [(160, 340), (340, 940), (940, None)]:
            self.tick(at)
            self.assertEqual(self.row()["next_at"], next_at)
        self.tick(10000)
        self.assertEqual(len(self.world.sends), 3)
        self.assertEqual(self.row()["status"], "exhausted")
        self.assertTrue(all(a[2:] == ("--terminal", "term_lead", "--text", "/goal resume", "--enter",
                                     "--wait-submit", "5") for a in self.world.sends))

    def test_identity_changes_never_receive_input(self):
        for field, value in [("runtime", "other"), ("owner", "other"), ("incarnation", "other"),
                             ("session", "other")]:
            with self.subTest(field=field):
                self.setUp()
                self.tick(100)
                setattr(self.world, field, value)
                self.tick(200)
                self.assertFalse(self.world.sends)

    def test_complete_current_model_field_must_match_the_pin(self):
        for selected in ["GPT-Example Pro", "Other-Model"]:
            with self.subTest(selected=selected):
                self.setUp()
                self.tick(100)
                self.world.model = selected
                original = self.world.call
                def call(*args):
                    result = original(*args)
                    if args[:2] == ("terminal", "read"):
                        result["result"]["terminal"]["tail"].insert(0, "Previously selected GPT-Example")
                    return result
                lead_retry.tick(self.root, self.world.cfg, call, now=200)
                self.assertFalse(self.world.sends)

    def test_help_row_after_current_footer_is_not_the_selected_model(self):
        original = self.world.call
        def call(*args):
            result = original(*args)
            if args[:2] == ("terminal", "read"):
                result["result"]["terminal"]["tail"].append("? for shortcuts    warning · f2 to view")
            return result
        lead_retry.tick(self.root, self.world.cfg, call, now=100)
        lead_retry.tick(self.root, self.world.cfg, call, now=160)
        self.assertEqual(len(self.world.sends), 1)

    def test_unknown_current_footer_does_not_reuse_an_old_model_footer(self):
        original = self.world.call
        def call(*args):
            result = original(*args)
            if args[:2] == ("terminal", "read"):
                lines = result["result"]["terminal"]["tail"]
                result["result"]["terminal"]["tail"] = [lines[0], lines[-1], lines[1], "Other-Model · unknown layout"]
            return result
        lead_retry.tick(self.root, self.world.cfg, call, now=100)
        lead_retry.tick(self.root, self.world.cfg, call, now=160)
        self.assertFalse(self.world.sends)

    def test_healthy_manual_recovery_before_first_attempt_resets_deadline(self):
        self.tick(100)
        self.world.state, self.world.goal, self.world.error = "working", "Pursuing goal", ""
        self.tick(120)
        self.world.state, self.world.goal, self.world.error = "done", "Goal stalled", lead_retry.CAPACITY
        self.world.output += 1
        self.tick(200)
        self.assertFalse(self.world.sends)
        self.assertEqual(self.row()["next_at"], 260)

    def test_rescheduled_failure_is_not_displayed_as_recovered(self):
        self.tick(100)
        self.tick(160)
        self.world.state, self.world.goal = "working", "Pursuing goal"
        self.tick(170)
        self.assertEqual(self.row()["status"], "recovered")
        self.world.state, self.world.goal = "done", "Goal stalled"
        self.tick(200)
        self.assertEqual(self.row()["status"], "scheduled")
        self.assertEqual(self.row()["next_at"], 340)

    def test_later_target_timeout_preserves_an_earlier_schedule(self):
        other = dict(self.world.target, run="run_two", terminal="term_two")
        self.world.cfg["targets"].append(other)
        original = self.world.call
        def call(*args):
            if args[:2] == ("orchestration", "gate-list") and "run_two" in args:
                raise subprocess.TimeoutExpired("orca", 20)
            result = original(*args)
            if args[:2] == ("orchestration", "run-list"):
                result["result"]["runs"].append({"id": "run_two", "coordinator_handle": "term_two",
                                                "consumer_generation": 4, "legacy": 0})
            return result
        rows = lead_retry.tick(self.root, self.world.cfg, call, now=100)
        self.assertEqual([r["status"] for r in rows], ["scheduled", "blocked"])
        self.assertEqual(lead_retry.rows(self.root)[0]["next_at"], 160)
        self.assertFalse(self.world.sends)

    def test_final_preflight_timeout_blocks_only_that_target(self):
        self.tick(100)
        original = self.world.call
        gate_reads = [0]
        def call(*args):
            if args[:2] == ("orchestration", "gate-list"):
                gate_reads[0] += 1
                if gate_reads[0] == 2:
                    raise subprocess.TimeoutExpired("orca", 20)
            return original(*args)
        lead_retry.tick(self.root, self.world.cfg, call, now=160)
        self.assertEqual(self.row()["status"], "blocked")
        self.assertFalse(self.world.sends)

    def test_busy_waiting_paused_interrupted_and_drafts_are_protected(self):
        for field, value in [("state", "working"), ("state", "waiting"), ("state", "blocked"),
                             ("goal", "Goal paused"), ("interrupted", True), ("draft", "owner is typing")]:
            with self.subTest(field=field, value=value):
                self.setUp()
                self.tick(100)
                setattr(self.world, field, value)
                self.tick(200)
                self.assertFalse(self.world.sends)

    def test_quota_auth_ambiguous_429_and_unknown_errors_are_not_transient(self):
        for error in ["429 Too Many Requests", "You've hit your usage limit", "unexpected status 401",
                      "Permission denied", "some unknown error", "stream disconnected before completion: 429"]:
            with self.subTest(error=error):
                self.setUp()
                self.world.error = error
                self.tick(100)
                self.tick(200)
                self.assertFalse(self.world.sends)

    def test_gate_opened_during_final_preflight_blocks_send(self):
        self.tick(100)
        gate_reads = [0]
        def gate():
            gate_reads[0] += 1
            if gate_reads[0] == 2:
                self.world.gates = [{"status": "pending"}]
        self.world.before_gate = gate
        self.tick(160)
        self.assertFalse(self.world.sends)
        self.assertEqual(self.row()["status"], "blocked")

    def test_local_human_decision_blocks_send(self):
        self.tick(100)
        self.tick(160, blocked=lambda target: True)
        self.assertFalse(self.world.sends)

    def test_ambiguous_send_is_persisted_before_call_and_never_replayed(self):
        self.tick(100)
        self.world.ambiguous = True
        self.tick(160)
        self.assertEqual(self.row()["status"], "uncertain")
        self.tick(10000)
        self.assertEqual(len(self.world.sends), 1)

    def test_accepted_without_observed_start_never_sends_another_prompt(self):
        self.tick(100)
        original = self.world.call
        def call(*args):
            got = original(*args)
            if args[:2] == ("terminal", "send"):
                got["result"]["send"]["prompt"]["stages"] = ["input_accepted"]
            return got
        lead_retry.tick(self.root, self.world.cfg, call, now=160)
        self.tick(10000)
        self.assertEqual(len(self.world.sends), 1)
        self.assertEqual(self.row()["status"], "uncertain")

    def test_recovery_is_observed_not_inferred_from_input_acceptance(self):
        self.tick(100)
        self.tick(160)
        self.assertEqual(self.row()["status"], "awaiting_resume")
        self.world.state = "working"
        self.world.goal = "Pursuing goal"
        self.world.error = ""
        self.tick(170)
        self.assertEqual(self.row()["status"], "recovered")
        self.assertEqual(len(self.world.sends), 1)

    def test_corrupt_state_fails_closed(self):
        (self.root / "lead-retry.json").write_text("not json")
        with self.assertRaises(ValueError):
            self.tick(100)
        self.assertFalse(self.world.calls)

    def test_crash_after_intent_is_uncertain_on_restart(self):
        self.tick(100)
        data = json.loads((self.root / "lead-retry.json").read_text())
        next(iter(data["targets"].values())).update(status="sending", attempts=1)
        (self.root / "lead-retry.json").write_text(json.dumps(data))
        self.tick(200)
        self.assertFalse(self.world.sends)
        self.assertEqual(self.row()["status"], "uncertain")

    def test_duplicate_targets_are_one_controller(self):
        self.world.cfg["targets"].append(copy.deepcopy(self.world.target))
        self.tick(100)
        self.tick(160)
        self.assertEqual(len(self.world.sends), 1)

    def test_two_controllers_share_the_nonblocking_lock(self):
        self.tick(100)
        with (self.root / "lead-retry.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.tick(160)
        self.assertFalse(self.world.sends)
        self.tick(160)
        self.assertEqual(len(self.world.sends), 1)

    def test_damaged_counter_cannot_reset_the_attempt_budget(self):
        self.tick(100)
        data = json.loads((self.root / "lead-retry.json").read_text())
        next(iter(data["targets"].values()))["attempts"] = -1
        (self.root / "lead-retry.json").write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            self.tick(160)
        self.assertFalse(self.world.sends)

    def test_local_decision_permission_and_malformed_records_block(self):
        self.tick(100)
        for filename, text in [("decisions.json", json.dumps({"decisions": {"d1": {
                "handle": "term_lead", "status": "open"}}})), ("decisions.json", "bad json"),
                ("prompts/term_lead.json", json.dumps({"id": "prompt_one"}))]:
            with self.subTest(filename=filename):
                path = self.root / filename
                path.parent.mkdir(exist_ok=True)
                path.write_text(text)
                self.tick(160)
                self.assertFalse(self.world.sends)
                path.unlink()

    def test_explicit_transport_error_is_retryable(self):
        self.world.error = "stream disconnected before completion: connection reset by peer"
        self.tick(100)
        self.tick(160)
        self.assertEqual(len(self.world.sends), 1)

    def test_native_client_is_local_and_does_not_forward_target_identity(self):
        completed = subprocess.CompletedProcess([], 0, '{"ok":true}')
        with mock.patch.dict(os.environ, {"ORCA_PAIRING_CODE": "private", "ORCA_ENVIRONMENT": "remote"}), \
                mock.patch.object(subprocess, "run", return_value=completed) as run:
            lead_retry.local_orca("terminal", "send", "--terminal", "term_lead", "--text", "/goal resume")
        argv, env = run.call_args.args[0], run.call_args.kwargs["env"]
        self.assertEqual(argv[-3:], ["--environment", "local", "--json"])
        self.assertNotIn("--from", argv)
        self.assertNotIn("ORCA_PAIRING_CODE", env)
        self.assertNotIn("ORCA_ENVIRONMENT", env)

    @unittest.skipUnless(shutil.which("node"), "Node is required for the UI rendering check")
    def test_ui_shows_attempt_next_time_and_escaped_reason(self):
        source = (pathlib.Path(__file__).parents[1] / "assets/dashboard/fleet.js").read_text()
        row = {"session": "wt_one", "status": "scheduled", "attempts": 1, "next_at": 200,
               "reason": "<script>unsafe</script>"}
        state = {"sessions": [{"id": "wt_one", "name": "<Lead>"}], "lead_retries": [row]}
        script = """
const esc = s => String(s ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const icon = () => '', relSpan = () => 'soon';
const S = {filters: {}}; const document = {addEventListener() {}};
""" + source + "\nprocess.stdout.write(leadRetryCard(" + json.dumps(state) + "));"
        result = subprocess.run(["node"], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1/3", result.stdout)
        self.assertIn("Next", result.stdout)
        self.assertIn("&lt;Lead&gt;", result.stdout)
        self.assertIn("&lt;script&gt;", result.stdout)
        self.assertNotIn("<script>", result.stdout)

    def test_fleet_exposes_retry_state_and_only_failed_recovery_needs_attention(self):
        import dash_demo
        now = dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc)
        world = dash_demo.FakeFleetWorld(now)
        sample = {"session": "wt-login", "terminal": "term_login", "run": "run_one", "status": "scheduled",
                  "attempts": 0, "next_at": now.timestamp() + 60, "updated_at": now.timestamp(), "reason": "model capacity"}
        with mock.patch.dict(os.environ, dash_demo.build(self.root / "demo")), \
                mock.patch.object(lead_retry, "rows", return_value=[sample]):
            app = world.fleet(clock=lambda: now)
            state = app.tick(force=True)
            self.assertEqual(state["lead_retries"], [sample])
            self.assertFalse(any(i["type"] == "lead_retry_failed" for i in state["items"]))
            sample["status"] = "exhausted"
            state = app.tick()
            alert = next(i for i in state["items"] if i["type"] == "lead_retry_failed")
            self.assertEqual(alert["session"], "wt-login")
            self.assertIn("0/3", alert["detail"])

    def test_dashboard_calls_controller_outside_read_only_collection(self):
        import dash
        with mock.patch.object(lead_retry, "tick", return_value=[]) as tick, \
                mock.patch.object(dash.fleet, "config", return_value={}), \
                mock.patch.object(dash.fleet, "state_dir", return_value=self.root), \
                mock.patch.object(dash.jobs, "record"):
            dash.retry_leads()
        tick.assert_called_once_with(self.root, {})

    def test_retry_loop_runs_independently_of_fleet_collection(self):
        import dash
        with mock.patch.object(dash, "retry_leads") as retry, \
                mock.patch.object(dash.time, "sleep", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                dash.lead_retry_loop()
        retry.assert_called_once_with()

    def test_old_unchanged_error_after_a_start_is_not_a_new_failed_attempt(self):
        self.tick(100)
        self.tick(160)
        self.world.output = 1000
        self.tick(340)
        self.assertEqual(len(self.world.sends), 1)
        self.assertEqual(self.row()["status"], "uncertain")

    def test_manual_recovery_can_clear_uncertainty_without_resending(self):
        self.tick(100)
        self.world.ambiguous = True
        self.tick(160)
        self.world.state = "working"
        self.world.goal = "Pursuing goal"
        self.world.error = ""
        self.tick(200)
        self.assertEqual(self.row()["status"], "recovered")
        self.assertEqual(len(self.world.sends), 1)

    def test_disabling_and_reenabling_does_not_reset_counter(self):
        self.tick(100)
        self.tick(160)
        cfg = self.world.cfg
        self.world.cfg = {}
        self.tick(200)
        self.assertEqual(self.row()["status"], "disabled")
        self.world.cfg = cfg
        self.tick(340)
        self.assertEqual(len(self.world.sends), 2)
        self.assertEqual(self.row()["attempts"], 2)

    def test_stream_fallback_and_changed_model_are_not_input_authority(self):
        original = self.world.call
        def fallback(*args):
            result = original(*args)
            if args[:2] == ("terminal", "read"):
                result["result"]["terminal"]["source"] = "screen-unavailable"
            return result
        lead_retry.tick(self.root, self.world.cfg, fallback, now=100)
        lead_retry.tick(self.root, self.world.cfg, fallback, now=200)
        self.world.cfg["targets"][0]["model_label"] = "Other-Model"
        self.tick(300)
        self.tick(400)
        self.assertFalse(self.world.sends)


if __name__ == "__main__":
    unittest.main()
