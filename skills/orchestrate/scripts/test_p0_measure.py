"""Synthetic metadata only. Run with the repository's ordinary Python checks."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).with_name("p0_measure.py")
AT = "2026-01-01T00:00:00Z"
PHASES = ("coordination", "implementation", "review", "repair")


def append(path, *rows):
    with path.open("a", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row) + "\n")


class MeasurementTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.db = self.root / "private" / "ledger.db"
        self.claude = self.root / "projects"
        folder = self.claude / self.project.as_posix().replace("/", "-")
        folder.mkdir(parents=True)
        self.transcript = folder / "session-example.jsonl"
        self.sid = "session-example"

    def command(self, verb, *args, ok=True):
        command = [sys.executable, str(CLI), verb, "--db", str(self.db)]
        if verb == "collect":
            command += ["--project", str(self.project)]
        result = subprocess.run([*command, *map(str, args)], capture_output=True, text=True)
        if not ok:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            return result
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def claude_row(self, kind, **fields):
        return {"type": kind, "sessionId": self.sid, "cwd": str(self.project),
                "timestamp": AT, **fields}

    def assistant(self, mid, **fields):
        usage = fields.pop("usage", {"input_tokens": 10, "output_tokens": 5,
                                     "cache_read_input_tokens": 20,
                                     "cache_creation_input_tokens": 4,
                                     "cache_creation": {"ephemeral_5m_input_tokens": 4,
                                                        "ephemeral_1h_input_tokens": 0}})
        return self.claude_row("assistant", uuid="node-" + mid, parentUuid="prompt-node",
                               entrypoint="cli", requestRef="request-1",
                               message={"id": mid, "model": "claude-opus-4-5", "usage": usage},
                               **fields)

    def setup_claude(self):
        append(self.transcript,
               self.claude_row("user", uuid="prompt-node", turnOrigin="scheduled",
                               turnPromptId="turn-1"),
               {"type": "api-request", "sessionId": self.sid, "id": "request-1",
                "querySource": "repl_main_thread", "timestamp": AT},
               {"type": "api-request-route", "sessionId": self.sid, "provider": "anthropic"})

    def test_claude_response_identity_origin_and_cost(self):
        self.setup_claude()
        first = self.assistant("message-1")
        first["message"]["content"] = [{"type": "tool_use", "id": "tool-1", "name": "Bash",
                                        "input": {"command": "orch wait example"}}]
        synthetic = self.assistant("synthetic-example", usage={"input_tokens": 0, "output_tokens": 0})
        synthetic["message"]["model"] = "<synthetic>"
        append(self.transcript, first, first,
               self.assistant("message-2", usage={"input_tokens": 7, "output_tokens": 2}),
               synthetic,
               self.claude_row("attachment", uuid="hook-1", attachment={"type": "hook_success",
                               "hookEvent": "PreToolUse", "durationMs": 10}),
               self.claude_row("system", uuid="error-1", subtype="api_error"),
               {"type": "cost-state", "sessionId": self.sid, "startTime": 1,
                "totalDuration": 100, "totalCostUSD": 1.2, "totalAPIDuration": 80,
                "totalAPIDurationWithoutRetries": 70, "hasUnknownModelCost": False},
               {"type": "cost-state", "sessionId": self.sid, "startTime": 1,
                "totalDuration": 200, "totalCostUSD": 2.3, "totalAPIDuration": 160,
                "totalAPIDurationWithoutRetries": 140, "hasUnknownModelCost": False})
        # Same message identity beyond a small in-memory duplicate window.
        for i in range(70):
            append(self.transcript, self.claude_row("user", uuid=f"meta-{i}", isMeta=True))
        append(self.transcript, first)
        rep = self.command("collect", "--claude-projects", self.claude)
        self.assertEqual(rep["coverage"]["responses"], 2)
        self.assertEqual(rep["availability"]["claude"]["ignored_synthetic_assistant_rows"], 1)
        row = rep["usage"][0]
        self.assertEqual((row["family"], row["client"], row["provider"], row["model"]),
                         ("claude", "cli", "anthropic", "claude-opus-4-5"))
        self.assertEqual(row["tokens"]["input_tokens"]["total"], 17)
        self.assertEqual(row["tokens"]["cache_read_input_tokens"],
                         {"total": None, "known_sum": 20, "known": 1, "unknown": 1})
        self.assertEqual(rep["coverage"]["turn_origin"]["scheduled"], 2)
        self.assertEqual(rep["coverage"]["call_origin"]["repl_main_thread"], 2)
        self.assertEqual(rep["events"]["cli_call"]["count"], 1)
        self.assertEqual(rep["events"]["hook"]["count"], 1)
        self.assertEqual(rep["events"]["api_error"]["count"], 1)
        self.assertEqual(rep["events"]["wake"]["count"], 1)
        self.assertEqual(rep["estimates"]["claude_cost_state"]["usd"]["total"], 2.3)
        self.assertIsNone(rep["billed_usd"])
        self.assertEqual(rep["coverage"]["dispatch_linked"], 0)

    def make_codex(self):
        db = self.root / "state.db"
        rollout = self.root / "rollout.jsonl"
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE threads(id TEXT, rollout_path TEXT, cwd TEXT, source TEXT, model_provider TEXT, originator TEXT)")
            con.executemany("INSERT INTO threads VALUES(?,?,?,?,?,?)", [
                ("thread-example", str(rollout), str(self.project), "cli", "openai", "codex-tui"),
                ("out-of-scope", str(self.root / "absent.jsonl"), str(self.root / "elsewhere"), "cli", "openai", "codex-tui")])
        sid = "thread-example"
        def row(kind, **payload):
            return {"type": kind, "timestamp": AT, "payload": payload}
        append(rollout, row("session_meta", id=sid, cwd=str(self.project), model_provider="openai",
                            originator="codex-tui", source="cli"),
               row("turn_context", turn_id="turn-a", cwd=str(self.project), model="gpt-6-astra", effort="high"),
               row("event_msg", type="task_started", turn_id="turn-a",
                   turn_attribution={"turn_trigger": "user", "turn_id": "turn-a"}),
               row("event_msg", type="token_count", info={"total_token_usage": {"input_tokens": 9000000}}))
        usage = {"input_tokens": 100, "cached_input_tokens": 75, "cache_write_input_tokens": 0,
                 "output_tokens": 10, "reasoning_output_tokens": 3, "total_tokens": 110}
        response = row("token_usage_record", thread_id=sid, session_id=sid,
                       turn_id="turn-a", response_id="response-a", usage=usage,
                       thread_token_usage={"total_tokens": 9000000})
        append(rollout, response, response,
               row("token_usage_record", thread_id=sid, session_id=sid, turn_id="turn-a",
                   response_id="response-b", model="gpt-6-astra", usage={"input_tokens": 20, "output_tokens": 1}),
               row("token_usage_record", thread_id=sid, usage=usage),
               row("event_msg", type="task_complete", turn_id="turn-a", duration_ms=50))
        return db, rollout

    def test_codex_response_ledger_only_and_missing_values(self):
        db, _ = self.make_codex()
        rep = self.command("collect", "--codex-state", db)
        row = rep["usage"][0]
        self.assertEqual((row["family"], row["client"], row["provider"], row["model"], row["effort"]),
                         ("codex", "codex-tui", "openai", "gpt-6-astra", "high"))
        self.assertEqual(row["input_semantics"], "includes_cached_input")
        self.assertEqual(row["responses"], 2)
        self.assertEqual(row["tokens"]["input_tokens"]["total"], 120)
        self.assertEqual(row["tokens"]["cache_read_input_tokens"]["known_sum"], 75)
        self.assertIsNone(row["tokens"]["cache_write_input_tokens"]["total"])
        self.assertEqual(rep["events"]["turn_completed"]["count"], 1)
        self.assertEqual(rep["coverage"]["turn_origin"]["human"], 2)
        self.assertEqual(rep["availability"]["codex"]["ignored_ui_rows"], 1)
        self.assertEqual(rep["availability"]["codex"]["unidentified_responses"], 1)
        self.assertEqual(rep["availability"]["codex"]["scoped_sessions"], 1)

    def test_cursor_restart_partial_rotation_and_conflict(self):
        self.setup_claude()
        row = self.assistant("message-1")
        append(self.transcript, row)
        raw = json.dumps(self.assistant("message-2"))
        with self.transcript.open("a") as out:
            out.write(raw[:20])
        args = ("--claude-projects", self.claude)
        self.assertEqual(self.command("collect", *args)["coverage"]["responses"], 1)
        with self.transcript.open("a") as out:
            out.write(raw[20:] + "\n")
        self.assertEqual(self.command("collect", *args)["coverage"]["responses"], 2)
        self.assertEqual(self.command("collect", *args)["coverage"]["responses"], 2)
        # Rotation plus replay of old IDs never adds responses.
        self.transcript.rename(self.transcript.with_suffix(".jsonl.1"))
        self.setup_claude()
        append(self.transcript, row, self.assistant("message-2"), self.assistant("message-3"))
        self.assertEqual(self.command("collect", *args)["coverage"]["responses"], 3)
        # In-place rewrite with the same inode, then a conflicting duplicate.
        self.transcript.write_text("")
        self.setup_claude()
        append(self.transcript, row, self.assistant("message-2", usage={"input_tokens": 999}),
               self.assistant("message-4"))
        rep = self.command("collect", *args)
        self.assertEqual(rep["coverage"]["responses"], 4)
        self.assertEqual(rep["coverage"]["conflicting_responses"], 1)
        self.assertIsNone(rep["usage"][0]["tokens"]["input_tokens"]["total"])
        self.assertEqual(self.command("collect", *args, "--replay")["coverage"]["responses"], 4)

    def test_storage_permissions_scope_and_privacy(self):
        self.setup_claude()
        row = self.assistant("example-opaque-message")
        row["message"]["model"] = "example-custom-model"
        append(self.transcript, row, self.claude_row("assistant", cwd=str(self.root / "elsewhere"),
               message={"id": "outside-response", "usage": {"input_tokens": 5000}}))
        rep = self.command("collect", "--claude-projects", self.claude)
        self.assertEqual(rep["coverage"]["responses"], 1)
        self.assertIsNone(rep["usage"][0]["model"])
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.db.parent.stat().st_mode & 0o777, 0o700)
        dump = json.dumps(rep).encode() + self.db.read_bytes()
        for value in (str(self.project), self.sid, "example-opaque-message", "outside-response",
                      "example-custom-model", "request-1"):
            self.assertNotIn(value.encode(), dump)
        other = self.root / "elsewhere"
        other.mkdir()
        self.command("collect", "--project", other, "--claude-projects", self.claude, ok=False)
        self.db.chmod(0o644)
        self.command("report", ok=False)

    def test_attested_completed_units_have_disjoint_phases(self):
        self.setup_claude()
        for phase in PHASES:
            append(self.transcript, self.assistant("message-" + phase))
        manifest = self.root / "links.jsonl"
        unit = {"kind": "unit", "project": str(self.project), "unit_id": "example-unit",
                "cohort_id": "example-cohort", "revision": "example-revision", "patch_id": "example-patch",
                "completed": True, "expected_responses": {phase: 1 for phase in PHASES}}
        append(manifest, unit)
        for phase in PHASES:
            append(manifest, {"kind": "link", "project": str(self.project), "family": "claude",
                              "session_id": self.sid, "response_id": "message-" + phase,
                              "unit_id": unit["unit_id"], "phase": phase, "dispatch_id": "example-dispatch"})
        rep = self.command("collect", "--claude-projects", self.claude, "--manifest", manifest)
        completed = rep["units"]["completed"][0]
        self.assertTrue(completed["comparable"])
        self.assertEqual(sum(completed["phases"][p]["observed_responses"] for p in PHASES), 4)
        self.assertEqual(rep["coverage"]["dispatch_linked"], 4)
        append(manifest, {"kind": "link", "project": str(self.project), "family": "claude",
                          "session_id": self.sid, "response_id": "message-review",
                          "unit_id": unit["unit_id"], "phase": "repair"})
        rep = self.command("collect", "--manifest", manifest)
        self.assertEqual(rep["units"]["ambiguous_responses"], 1)
        self.assertFalse(rep["units"]["completed"][0]["comparable"])
        self.assertEqual(sum(rep["units"]["completed"][0]["phases"][p]["observed_responses"] or 0
                             for p in PHASES), 3)

    def test_availability_without_guessing_tokens(self):
        agy = self.root / "conversation_summaries.db"
        conv = self.root / "conversations"
        conv.mkdir()
        with sqlite3.connect(agy) as con:
            con.execute("CREATE TABLE conversation_summaries(conversation_id TEXT, step_count INTEGER, workspace_uris TEXT)")
            con.execute("INSERT INTO conversation_summaries VALUES(?,?,?)",
                        ("conversation-example", 9, json.dumps([self.project.as_uri()])))
        with sqlite3.connect(conv / "conversation-example.db") as con:
            con.execute("CREATE TABLE gen_metadata(idx INTEGER)")
            con.executemany("INSERT INTO gen_metadata VALUES(?)", [(1,), (2,)])
        gemini = self.root / "projects.json"
        gemini.write_text(json.dumps({"projects": {str(self.project): "example-alias"}}))
        rep = self.command("collect", "--agy-db", agy, "--gemini-projects", gemini)
        self.assertEqual(rep["coverage"]["responses"], 0)
        self.assertEqual(rep["availability"]["agy"]["scoped_sessions"], 1)
        self.assertEqual(rep["availability"]["agy"]["opaque_generation_rows"], 2)
        self.assertIsNone(rep["availability"]["agy"]["model_calls"])
        self.assertIsNone(rep["availability"]["agy"]["observed_responses"])
        self.assertEqual(rep["availability"]["gemini"]["scoped_chat_files"], 0)
        self.assertIsNone(rep["availability"]["gemini"]["model_calls"])
        self.assertEqual(rep["availability"]["claude"]["state"], "not_configured")

    def test_native_dispatch_delivery_ack_and_session_association(self):
        codex, _ = self.make_codex()
        native = self.root / "orchestration.db"
        with sqlite3.connect(native) as con:
            con.executescript("""
                CREATE TABLE worker_dispatches(dispatch_id TEXT, worktree_id TEXT);
                CREATE TABLE dispatch_contexts(id TEXT, task_id TEXT, run_id TEXT, assignee_orca_session_id TEXT,
                    retry_of_dispatch_id TEXT, follow_up_of_dispatch_id TEXT, creator_turn_source TEXT,
                    status TEXT, dispatched_at TEXT, completed_at TEXT);
                CREATE TABLE worker_terminal_resources(owner_dispatch_id TEXT, origin_dispatch_id TEXT,
                    prior_owner_dispatch_ids TEXT, resume_session TEXT);
                CREATE TABLE messages(id TEXT, type TEXT, created_at TEXT, delivered_at TEXT);
                CREATE TABLE message_dispatch_provenance(message_id TEXT, dispatch_id TEXT);
                CREATE TABLE deliveries(id TEXT, run_id TEXT, message_ids TEXT, created_at TEXT, acknowledged_at TEXT);
            """)
            con.executemany("INSERT INTO worker_dispatches VALUES(?,?)", [
                ("dispatch-1", "repo::" + str(self.project)), ("dispatch-2", "repo::" + str(self.project)),
                ("", "repo::" + str(self.project)),
                ("dispatch-other", "repo::" + str(self.root / "elsewhere"))])
            con.executemany("INSERT INTO dispatch_contexts VALUES(?,?,?,?,?,?,?,?,?,?)", [
                ("dispatch-1", "task-1", "run-1", "orca-session-1", None, None, "automation", "completed", "2026-01-01 00:00:00", AT),
                ("dispatch-2", "task-1", "run-1", None, "dispatch-1", None, None, "dispatched", AT, None),
                ("", "invalid-task", "run-1", None, None, None, None, "dispatched", AT, None),
                ("dispatch-other", "task-other", "run-1", None, None, None, None, "dispatched", AT, None)])
            con.execute("INSERT INTO worker_terminal_resources VALUES(?,?,?,?)", ("dispatch-1", "dispatch-1", "[]",
                        json.dumps({"agent": "codex", "providerSession": {"id": "thread-example", "cwd": str(self.project)}})))
            con.executemany("INSERT INTO messages VALUES(?,?,?,?)", [
                ("mail-1", "worker_done", AT, AT), ("mail-2", "status", AT, AT),
                ("mail-invalid", "worker_done", AT, AT),
                ("mail-other", "worker_done", AT, AT)])
            con.executemany("INSERT INTO message_dispatch_provenance VALUES(?,?)", [
                ("mail-1", "dispatch-1"), ("mail-2", "dispatch-2"), ("mail-invalid", ""), ("mail-other", "dispatch-other")])
            con.executemany("INSERT INTO deliveries VALUES(?,?,?,?,?)", [
                ("delivery-1", "run-1", json.dumps(["mail-1", "mail-2", "mail-other"]), AT, None),
                ("delivery-invalid", "run-1", json.dumps(["mail-invalid"]), AT, AT),
                ("delivery-other", "run-1", json.dumps(["mail-other"]), AT, AT)])
        before = native.read_bytes()
        manifest = self.root / "links.jsonl"
        append(manifest, {"kind": "unit", "project": str(self.project), "unit_id": "example-unit", "completed": True})
        rep = self.command("collect", "--codex-state", codex, "--orca-db", native, "--manifest", manifest)
        self.assertEqual(native.read_bytes(), before)
        self.assertEqual(rep["coverage"]["scoped_native_dispatches"], 2)
        self.assertEqual(rep["availability"]["orca"]["invalid_dispatch_rows"], 1)
        self.assertEqual(len(rep["units"]["completed"]), 1)
        self.assertEqual(rep["coverage"]["native_response_session_associated"], 2)
        self.assertEqual(rep["coverage"]["dispatch_linked"], 0)
        self.assertEqual(rep["events"]["dispatch_started"]["count"], 2)
        self.assertIsNone(rep["events"]["dispatch_settled"]["duration_ms"]["total"])
        self.assertEqual(rep["events"]["dispatch_retry"]["count"], 1)
        self.assertEqual(rep["events"]["message_delivered"]["count"], 2)
        self.assertEqual(rep["events"]["delivery"]["count"], 1)
        self.assertEqual(rep["events"]["delivery_ack"]["count"], 0)
        self.assertEqual(rep["events"]["wake"]["count"], 0)
        with sqlite3.connect(native) as con:
            con.execute("UPDATE deliveries SET acknowledged_at=? WHERE id='delivery-1'", (AT,))
        rep = self.command("collect", "--orca-db", native)
        self.assertEqual(rep["events"]["delivery"]["count"], 1)
        self.assertEqual(rep["events"]["delivery_ack"]["count"], 1)
        limited = self.command("collect", "--orca-db", native, "--max-rows", 1)
        self.assertTrue(limited["availability"]["orca"]["row_limit_reached"])

    def test_known_model_families_and_read_only_report(self):
        self.setup_claude()
        for mid, model_name in (("a", "claude-fable-5-2"), ("b", "claude-opus-5-5"), ("c", "example-custom-model")):
            row = self.assistant(mid)
            row["message"]["model"] = model_name
            append(self.transcript, row)
        rep = self.command("collect", "--claude-projects", self.claude)
        self.assertEqual(rep["coverage"]["model"], {"claude-fable-5-2": 1, "claude-opus-5-5": 1, "unknown": 1})
        self.assertEqual(self.command("report")["coverage"], rep["coverage"])

    def test_budget_resume_across_scoped_files(self):
        self.setup_claude()
        append(self.transcript, self.assistant("message-1"))
        second = self.transcript.with_name("session-second.jsonl")
        append(second, self.assistant("message-2"))
        first = self.command("collect", "--claude-projects", self.claude, "--max-files", 1)
        self.assertEqual(first["coverage"]["responses"], 1)
        self.assertEqual(first["availability"]["claude"]["pending_files"], 1)
        self.assertEqual(first["availability"]["claude"]["state"], "partial")
        second = self.command("collect", "--claude-projects", self.claude, "--max-files", 1)
        self.assertEqual(second["coverage"]["responses"], 2)
        self.assertEqual(second["availability"]["claude"]["pending_files"], 0)

    def test_no_nearest_turn_or_invalid_manifest_join(self):
        self.setup_claude()
        row = self.assistant("message-orphan")
        row["parentUuid"] = "missing-node"
        row["requestRef"] = "missing-request"
        append(self.transcript, row)
        # A user-shaped record without a turn marker is a boundary for parent
        # traversal, but cannot by itself prove a new invocation.
        append(self.transcript, self.claude_row("user", uuid="unmarked-node", promptId="example-prompt"))
        append(self.transcript, self.claude_row("user", uuid="tool-result-node", turnOrigin="task_notification",
                                               sourceToolAssistantUUID="node-message-orphan"))
        db, rollout = self.make_codex()
        append(rollout, {"type": "token_usage_record", "timestamp": AT, "payload": {
            "thread_id": "thread-example", "response_id": "orphan-response", "turn_id": "other-turn",
            "usage": {"input_tokens": 2, "output_tokens": 1}}})
        manifest = self.root / "links.jsonl"
        append(manifest, {"kind": "link", "project": str(self.project), "family": "claude",
                          "session_id": self.sid, "response_id": [], "unit_id": "example-unit", "phase": "review"})
        rep = self.command("collect", "--claude-projects", self.claude, "--codex-state", db, "--manifest", manifest)
        self.assertEqual(rep["coverage"]["responses"], 4)
        self.assertEqual(rep["coverage"]["model"]["unknown"], 1)
        self.assertEqual(rep["coverage"]["turn_origin"]["unknown"], 2)
        self.assertEqual(rep["events"]["turn_started"]["count"], 2)
        self.assertEqual(rep["events"]["wake"]["count"], 1)
        self.assertEqual(rep["units"]["unattributed_responses"], 4)
        self.assertEqual(rep["availability"]["manifest"]["invalid_records"], 1)

    def test_source_cursor_and_observations_rollback_together(self):
        from p0_store import Budget, Ledger, read_file

        append(self.transcript, {"id": "first"}, {"id": "second"})
        with Ledger(self.db, [self.project]) as ledger:
            def fail_on_second(row, state, stats):
                ledger.put("event", ledger.key("test-event", row["id"]), event="hook")
                if row["id"] == "second":
                    raise RuntimeError("synthetic failure")

            with self.assertRaises(RuntimeError):
                read_file(ledger, self.transcript, "test", "binding", Budget(1, 10000), fail_on_second)
            self.assertEqual(ledger.db.execute("SELECT count(*) FROM observations").fetchone()[0], 0)
            self.assertEqual(ledger.db.execute("SELECT count(*) FROM cursors").fetchone()[0], 0)

            def save(row, state, stats):
                ledger.put("event", ledger.key("test-event", row["id"]), event="hook")

            read_file(ledger, self.transcript, "test", "binding", Budget(1, 10000), save)
            self.assertEqual(ledger.db.execute("SELECT count(*) FROM observations").fetchone()[0], 2)
            self.assertEqual(ledger.db.execute("SELECT offset FROM cursors").fetchone()[0], self.transcript.stat().st_size)

    def test_copied_session_history_deduplicates_native_events(self):
        self.setup_claude()
        assistant = self.assistant("message-original")
        assistant["message"]["content"] = [{"type": "tool_use", "id": "tool-original", "name": "Bash",
                                             "input": {"command": "orch wait example"}}]
        append(self.transcript, assistant,
               self.claude_row("attachment", uuid="hook-original", attachment={"type": "hook_success"}),
               self.claude_row("system", uuid="error-original", subtype="api_error"))
        original = self.command("collect", "--claude-projects", self.claude)
        clone = self.transcript.with_name("session-clone.jsonl")
        for line in self.transcript.read_text().splitlines():
            row = json.loads(line)
            row["sessionId"] = "session-clone"
            append(clone, row)
        rep = self.command("collect", "--claude-projects", self.claude)
        self.assertEqual(rep["coverage"]["responses"], 1)
        self.assertEqual(rep["coverage"]["conflicting_responses"], 1)
        for kind in ("turn_started", "wake", "api_request", "hook", "api_error", "cli_call"):
            self.assertEqual(rep["events"][kind]["count"], original["events"][kind]["count"], kind)

    def test_mixed_scope_reports_exclusions_and_rejects_dedicated_link(self):
        self.setup_claude()
        append(self.transcript, self.assistant("message-scoped"))
        outside = self.assistant("message-outside")
        outside["cwd"] = str(self.project / "subdir")
        append(self.transcript, outside)
        manifest = self.root / "links.jsonl"
        append(manifest, {"kind": "unit", "project": str(self.project), "unit_id": "example-unit", "completed": True,
                          "cohort_id": "cohort", "revision": "rev", "patch_id": "patch",
                          "expected_responses": {p: int(p == "implementation") for p in PHASES}},
               {"kind": "link", "project": str(self.project), "family": "claude", "session_id": self.sid,
                "dedicated_session": True, "unit_id": "example-unit", "phase": "implementation"})
        rep = self.command("collect", "--claude-projects", self.claude, "--manifest", manifest)
        self.assertEqual(rep["coverage"]["responses"], 1)
        self.assertEqual(rep["coverage"]["mixed_sessions"], 1)
        self.assertEqual(rep["availability"]["claude"]["out_of_scope_assistant_rows"], 1)
        self.assertEqual(rep["availability"]["claude"]["state"], "partial")
        self.assertEqual(rep["units"]["unattributed_responses"], 1)
        self.assertFalse(rep["units"]["completed"][0]["comparable"])

    def test_cross_checkout_completed_unit_and_codex_cache_semantics(self):
        self.setup_claude()
        append(self.transcript, self.assistant("coord-response"))
        other = self.root / "worker-project"
        other.mkdir()
        db = self.root / "codex.db"
        rollout = self.root / "codex.jsonl"
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE threads(id TEXT, rollout_path TEXT, cwd TEXT, source TEXT, model_provider TEXT, originator TEXT)")
            con.execute("INSERT INTO threads VALUES(?,?,?,?,?,?)", ("example-thread", str(rollout), str(other), "exec", "openai", "codex_exec"))
        append(rollout, {"type": "session_meta", "timestamp": AT, "payload": {"id": "example-thread", "cwd": str(other),
                         "model_provider": "openai", "originator": "codex_exec"}},
               {"type": "token_usage_record", "timestamp": AT, "payload": {"thread_id": "example-thread", "response_id": "review-response",
                "model": "gpt-6-astra", "usage": {"input_tokens": 10, "cached_input_tokens": 6, "output_tokens": 2}}})
        manifest = self.root / "links.jsonl"
        append(manifest, {"kind": "unit", "project": str(other), "unit_id": "shared-unit", "completed": True,
                          "cohort_id": "cohort", "revision": "rev", "patch_id": "patch",
                          "expected_responses": {"coordination": 1, "implementation": 0, "review": 1, "repair": 0}},
               {"kind": "link", "project": str(self.project), "family": "claude", "session_id": self.sid,
                "response_id": "coord-response", "unit_id": "shared-unit", "phase": "coordination"},
               {"kind": "link", "project": str(other), "family": "codex", "session_id": "example-thread",
                "response_id": "review-response", "unit_id": "shared-unit", "phase": "review"})
        rep = self.command("collect", "--project", other, "--claude-projects", self.claude, "--codex-state", db,
                           "--manifest", manifest)
        completed = rep["units"]["completed"][0]
        self.assertTrue(completed["comparable"])
        self.assertEqual(completed["phases"]["coordination"]["observed_responses"], 1)
        self.assertEqual(completed["phases"]["review"]["observed_responses"], 1)
        self.assertIsNone(completed["phases"]["review"]["usage"][0]["tokens"]["cache_write_input_tokens"]["total"])

    def test_codex_copied_turn_and_tool_events_dedup(self):
        db, rollout = self.make_codex()
        append(rollout, {"type": "response_item", "timestamp": AT, "payload": {"type": "function_call",
                        "name": "exec_command", "call_id": "call-original", "arguments": json.dumps({"cmd": "orch inbox --wait"})}})
        initial = self.command("collect", "--codex-state", db)
        clone = rollout.with_name("rollout-clone.jsonl")
        for line in rollout.read_text().splitlines():
            row = json.loads(line)
            payload = row["payload"]
            for key in ("id", "thread_id", "session_id"):
                if payload.get(key) == "thread-example":
                    payload[key] = "thread-clone"
            append(clone, row)
        with sqlite3.connect(db) as con:
            con.execute("INSERT INTO threads VALUES(?,?,?,?,?,?)", ("thread-clone", str(clone), str(self.project), "cli", "openai", "codex-tui"))
        rep = self.command("collect", "--codex-state", db)
        self.assertEqual(rep["coverage"]["responses"], 2)
        for kind in ("turn_started", "turn_completed", "cli_call"):
            self.assertEqual(rep["events"][kind]["count"], initial["events"][kind]["count"], kind)

    def test_claude_single_session_visits_two_opted_checkouts(self):
        self.setup_claude()
        other = self.root / "worker-project"
        other.mkdir()
        first, second = self.assistant("first-response"), self.assistant("second-response")
        second["cwd"] = str(other)
        append(self.transcript, first, second)
        manifest = self.root / "links.jsonl"
        append(manifest, {"kind": "unit", "project": str(self.project), "unit_id": "shared-unit", "completed": True,
                          "cohort_id": "cohort", "revision": "rev", "patch_id": "patch",
                          "expected_responses": {"coordination": 1, "implementation": 1, "review": 0, "repair": 0}},
               {"kind": "link", "project": str(self.project), "family": "claude", "session_id": self.sid,
                "response_id": "first-response", "unit_id": "shared-unit", "phase": "coordination"},
               {"kind": "link", "project": str(other), "family": "claude", "session_id": self.sid,
                "response_id": "second-response", "unit_id": "shared-unit", "phase": "implementation"})
        rep = self.command("collect", "--project", other, "--claude-projects", self.claude, "--manifest", manifest)
        self.assertEqual(rep["coverage"]["responses"], 2)
        self.assertEqual(rep["coverage"]["mixed_sessions"], 0)
        self.assertEqual(rep["availability"]["claude"]["out_of_scope_assistant_rows"], 0)
        self.assertTrue(rep["units"]["completed"][0]["comparable"])
        excluded = self.assistant("outside-response")
        excluded["cwd"] = str(self.root / "unapproved")
        append(self.transcript, excluded)
        rep = self.command("collect", "--project", other, "--claude-projects", self.claude)
        self.assertEqual(rep["coverage"]["responses"], 2)
        self.assertEqual(rep["coverage"]["mixed_sessions"], 1)
        self.assertEqual(rep["availability"]["claude"]["out_of_scope_assistant_rows"], 1)

    def test_codex_turn_project_inside_and_outside_opted_scope(self):
        other = self.root / "worker-project"
        other.mkdir()
        db = self.root / "state.db"
        rollout = self.root / "rollout.jsonl"
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE threads(id TEXT, rollout_path TEXT, cwd TEXT, source TEXT, model_provider TEXT, originator TEXT)")
            con.execute("INSERT INTO threads VALUES(?,?,?,?,?,?)", ("thread", str(rollout), str(self.project), "cli", "openai", "codex-tui"))
        def row(kind, **payload):
            return {"type": kind, "timestamp": AT, "payload": payload}
        append(rollout, row("session_meta", id="thread", cwd=str(self.project), model_provider="openai", originator="codex-tui"))
        def turn(project, name):
            append(rollout, row("turn_context", cwd=str(project), turn_id=name, model="gpt-6-astra"),
                   row("token_usage_record", thread_id="thread", turn_id=name, response_id="response-"+name,
                       usage={"input_tokens": 10, "cached_input_tokens": 6, "output_tokens": 2}))
        turn(self.project, "a")
        turn(other, "b")
        manifest = self.root / "links.jsonl"
        append(manifest, {"kind": "unit", "project": str(self.project), "unit_id": "shared-unit", "completed": True,
                          "cohort_id": "cohort", "revision": "rev", "patch_id": "patch",
                          "expected_responses": {"coordination": 1, "implementation": 0, "review": 1, "repair": 0}},
               {"kind": "link", "project": str(self.project), "family": "codex", "session_id": "thread",
                "response_id": "response-a", "unit_id": "shared-unit", "phase": "coordination"},
               {"kind": "link", "project": str(other), "family": "codex", "session_id": "thread",
                "response_id": "response-b", "unit_id": "shared-unit", "phase": "review"})
        rep = self.command("collect", "--project", other, "--codex-state", db, "--manifest", manifest)
        self.assertEqual(rep["coverage"]["responses"], 2)
        self.assertEqual(rep["coverage"]["mixed_sessions"], 0)
        self.assertTrue(rep["units"]["completed"][0]["comparable"])
        turn(self.root / "unapproved", "outside")
        rep = self.command("collect", "--project", other, "--codex-state", db)
        self.assertEqual(rep["coverage"]["responses"], 2)
        self.assertEqual(rep["coverage"]["mixed_sessions"], 1)
        self.assertEqual(rep["availability"]["codex"]["out_of_scope_response_rows"], 1)


if __name__ == "__main__":
    unittest.main()
