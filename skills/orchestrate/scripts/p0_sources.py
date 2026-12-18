"""Read-side adapters for explicitly scoped local metadata sources."""
from collections import Counter
from contextlib import closing
import datetime as dt
import json
import math
from pathlib import Path
import re
import shlex
import sqlite3

from p0_store import MeasurementError, read_file


FAMILIES = ("claude", "codex", "orca", "agy", "gemini")
PHASES = ("coordination", "implementation", "review", "repair")
PROVIDERS = {"anthropic", "openai", "bedrock", "vertex", "foundry", "google"}
EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "auto"}
ORIGINS = {"human", "task_notification", "peer", "scheduled", "sdk", "auto_continuation",
           "automation", "hook", "subagent", "cli"}
WAKE_ORIGINS = {"task_notification", "peer", "scheduled", "auto_continuation", "automation"}
QUERY_SOURCES = {"repl_main_thread", "sdk", "cli", "agent", "subagent", "hook", "automation",
                 "compact", "memory", "title", "classifier", "scheduled"}
CLAUDE_CLIENTS = {"cli", "sdk-cli", "sdk", "desktop"}
HOOK_EVENTS = {"PreToolUse", "PostToolUse", "PostToolUseFailure", "UserPromptSubmit", "SessionStart",
               "SessionEnd", "Stop", "SubagentStart", "SubagentStop", "Notification", "PreCompact",
               "PermissionRequest", "TaskCompleted", "TeammateIdle"}
MODEL = re.compile(r"(?:claude-(?:(?:opus|sonnet|haiku|fable)-\d{1,2}(?:-\d{1,2})?|\d{1,2}(?:-\d{1,2})?-(?:opus|sonnet|haiku|fable))"
                   r"(?:-\d{8}|-latest)?|gpt-\d{1,2}(?:\.\d{1,2})?(?:-(?:astra|luna|sol|codex|mini|nano|max|pro|preview)){0,3}(?:-\d{4}-\d{2}-\d{2})?"
                   r"|o[1-9](?:-mini|-pro)?(?:-\d{4}-\d{2}-\d{2})?)\Z")


def obj(value):
    return value if isinstance(value, dict) else {}


def ident(value):
    return value if isinstance(value, str) and 0 < len(value) <= 1024 and value.strip() and "\0" not in value else None


def enum(value, choices):
    return value if isinstance(value, str) and value in choices else None


def integer(value):
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 2**63 - 1:
        return value
    return None


def number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 2**63 - 1:
        if math.isfinite(value):
            return value
    return None


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            return parsed.astimezone(dt.timezone.utc).isoformat()
    except (ValueError, OverflowError):
        pass
    return None


def elapsed_ms(start, end):
    start, end = timestamp(start), timestamp(end)
    if start is None or end is None:
        return None
    elapsed = (dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(start)).total_seconds()
    return round(elapsed * 1000) if elapsed >= 0 else None


def model(value):
    # Custom or opaque model labels may themselves contain private identifiers.
    return value if isinstance(value, str) and len(value) <= 80 and MODEL.fullmatch(value) else None


def origin(value):
    return "human" if value == "user" else enum(value, ORIGINS)


def query_source(value):
    if isinstance(value, str) and value.startswith("agent:"):
        return "subagent"
    return enum(value, QUERY_SOURCES)


def codex_client(originator, source):
    known = enum(originator, {"codex-tui", "codex_exec", "codex_vscode", "codex_app_server"})
    if known:
        return known
    return {"cli": "cli", "exec": "codex_exec"}.get(enum(source, {"cli", "exec"}))


def native(ledger, family, kind, value, session=None):
    value = ident(value)
    if value:
        parts = [session, value] if session is not None else [value]
        return ledger.key(f"{family}:{kind}", *parts)
    return None


def event(ledger, family, kind, key, **fields):
    if key is not None:
        ledger.put("event", ledger.key("event", family, kind, key), family=family, event=kind, **fields)


def turn_event(ledger, family, key, *, turn_origin=None, **fields):
    event(ledger, family, "turn_started", key, turn_origin=turn_origin, **fields)
    if turn_origin in WAKE_ORIGINS:
        event(ledger, family, "wake", key, turn_origin=turn_origin, **fields)


def usage_fields(usage, family):
    names = {"input_tokens": "input_tokens", "output_tokens": "output_tokens",
             "cache_read_input_tokens": "cache_read_input_tokens" if family == "claude" else "cached_input_tokens",
             "cache_write_input_tokens": "cache_creation_input_tokens" if family == "claude" else "cache_write_input_tokens",
             "reasoning_output_tokens": "reasoning_output_tokens", "reported_total_tokens": "total_tokens"}
    fields = {key: integer(usage.get(source)) for key, source in names.items()}
    if family == "claude":
        creation = obj(usage.get("cache_creation"))
        fields["cache_write_5m_tokens"] = integer(creation.get("ephemeral_5m_input_tokens"))
        fields["cache_write_1h_tokens"] = integer(creation.get("ephemeral_1h_input_tokens"))
    return fields


def cli_operation(command):
    """Classify simple, explicit tool invocations; never retain command text."""
    if not isinstance(command, str) or len(command) > 8192 or "$(" in command or "`" in command or "\n" in command:
        return None
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        argv = list(lexer)
    except ValueError:
        return None
    if len(argv) < 2 or any(arg and all(c in ";&|<>()" for c in arg) for arg in argv):
        return None
    executable = Path(argv[0]).name
    if executable in ("python", "python3") and len(argv) > 2:
        executable = {"prog.py": "orch", "dash.py": "orch-dash", "token_usage.py": "token-usage",
                      "skill_tokens.py": "skill-tokens"}.get(Path(argv[1]).name)
        argv = argv[1:]
    if executable == "orca" and len(argv) > 2 and argv[1] == "orchestration":
        action = enum(argv[2], {"check", "send", "reply", "worker-start", "dispatch", "worker-show",
                                "task-list", "task-update", "gate-list", "gate-resolve"})
        if action == "check":
            if "--ack" in argv and "--wait" in argv:
                return "orca_check_ack_wait"
            if "--ack" in argv:
                return "orca_check_ack"
            if "--wait" in argv:
                return "orca_check_wait"
        return "orca_" + action if action else None
    allowed = {"orch": {"wait", "inbox", "status", "gate", "record", "verdict", "land", "land-check"},
               "orch-dash": {"collect", "serve", "fleet", "inbox", "ack"},
               "skill-tokens": {"usage"}, "token-usage": {"usage"}}
    action = enum(argv[1], allowed.get(executable, set()))
    return executable + "_" + action if action else None


def scoped_db(path):
    return closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True, timeout=2))


def columns(db, table):
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def projection(db, table, required, optional):
    available = columns(db, table)
    if not set(required) <= available:
        raise MeasurementError("unsupported source schema")
    return ",".join([*required, *(name if name in available else "NULL AS " + name for name in optional)])


def placeholders(values):
    return ",".join("?" for _ in values)


class Collector:
    def __init__(self, ledger, projects, budget, max_rows, replay=False):
        self.ledger = ledger
        self.projects = {str(path): ledger.key("project", str(path)) for path in projects}
        self.budget = budget
        self.max_rows = max_rows
        self.replay = replay

    def run(self, family, path, adapter):
        try:
            status = adapter(path)
        except MeasurementError as exc:
            status = {"state": "unsupported" if str(exc) == "unsupported source schema" else "unavailable", "source_error": 1}
        except (OSError, sqlite3.Error, ValueError, UnicodeError, RecursionError):
            # Exceptions may contain paths, SQL values or raw source text.
            status = {"state": "unavailable", "source_error": 1}
        except Exception:
            # A defective or future adapter must not expose raw record values
            # in a traceback or prevent other explicitly selected sources.
            status = {"state": "unavailable", "source_error": 1, "unexpected_error": 1}
        self.ledger.source_status(family, path, **status)

    def scan(self, path, family, binding, parse):
        return read_file(self.ledger, path, family, binding, self.budget, parse, self.replay)

    def claude(self, root):
        if not root.is_dir():
            raise MeasurementError("source unavailable")
        stats = Counter(files_discovered=0, out_of_scope_rows=0, out_of_scope_assistant_rows=0, pending_files=0)
        seen = set()
        for project in self.projects:
            names = {project.replace("/", "-"), re.sub(r"[^A-Za-z0-9-]", "-", project)}
            for folder in sorted(root / name for name in names):
                if not folder.is_dir():
                    continue
                base = folder.resolve()
                paths = sorted([*folder.glob("*.jsonl*"), *folder.glob("*/subagents/*.jsonl*")])
                for path in paths:
                    if not re.search(r"\.jsonl(?:\.\d+)?$", path.name) or not path.is_file():
                        continue
                    resolved = path.resolve()
                    if not resolved.is_relative_to(base) or resolved in seen:
                        continue
                    seen.add(resolved)
                    stats["files_discovered"] += 1
                    try:
                        counts, pending = self.scan(resolved, "claude", "scope",
                                                    self.claude_parser(path.parent.name == "subagents"))
                        stats.update(counts)
                        stats["pending_files"] += pending
                    except (OSError, MeasurementError):
                        stats["unreadable_files"] += 1
        partial = any(stats[key] for key in ("pending_files", "unreadable_files", "out_of_scope_rows", "invalid_records", "oversized_records"))
        return {**stats, "state": "partial" if partial else "available"}

    def claude_parser(self, subagent):
        ledger = self.ledger

        def parse(row, state, stats):
            kind = row.get("type")
            session = native(ledger, "claude", "session", row.get("sessionId"))
            if not session:
                return
            cwd = row.get("cwd")
            # The transcript's directory is a discovery hint. A session can
            # visit multiple opted-in checkouts, so its row supplies scope.
            project = self.projects.get(cwd) if isinstance(cwd, str) else None
            if cwd is not None:
                if project is None:
                    stats["out_of_scope_rows"] += 1
                    if kind == "assistant":
                        stats["out_of_scope_assistant_rows"] += 1
                    state["saw_other_cwd"] = True
                    if state.get("session") == session:
                        ledger.put("mixed_session", session, mixed=True)
                        state["mixed"] = True
                    return
                if state.get("session") != session:
                    saw_other = state.get("saw_other_cwd", False)
                    state.clear()
                    state["session"] = session
                    if saw_other:
                        ledger.put("mixed_session", session, mixed=True)
                        state["mixed"] = True
                ledger.put("session", session, family="claude", project=project)
            elif state.get("session") != session or state.get("mixed"):
                if kind in ("api-request", "api-request-route", "cost-state"):
                    stats["unbound_metadata_rows"] += 1
                return

            at = timestamp(row.get("timestamp"))
            common = {"project": project, "session": session, "at": at}
            node = native(ledger, "claude", "node", row.get("uuid"), session)
            event_node = native(ledger, "claude", "event_node", row.get("uuid"))
            if project is not None and node:
                parent = native(ledger, "claude", "node", row.get("parentUuid"), session)
                user = kind == "user" and not row.get("isMeta")
                tool_result = bool(row.get("sourceToolAssistantUUID") or row.get("sourceToolUseID"))
                explicit_turn = bool(user and not tool_result and (row.get("turnOrigin") is not None or ident(row.get("turnPromptId"))))
                conflicting_marker = bool(user and tool_result and row.get("turnOrigin") is not None)
                if conflicting_marker:
                    stats["ambiguous_turn_rows"] += 1
                root = bool(explicit_turn or conflicting_marker or (user and not tool_result))
                raw_turn = row.get("turnPromptId") or row.get("promptId")
                turn = native(ledger, "claude", "turn", raw_turn, session) if explicit_turn else None
                turn_origin = origin(row.get("turnOrigin")) if explicit_turn else None
                ledger.put("node", node, parent=parent, root=root, turn=turn, turn_origin=turn_origin)
                if explicit_turn:
                    event_turn = native(ledger, "claude", "event_turn", raw_turn) or event_node
                    turn_event(ledger, "claude", event_turn, turn_origin=turn_origin, **common)

            if kind == "api-request":
                request = native(ledger, "claude", "request", row.get("id"), session)
                source = query_source(row.get("querySource"))
                ledger.put("request", request, call_origin=source)
                event(ledger, "claude", "api_request", native(ledger, "claude", "event_request", row.get("id")), call_origin=source, **common)
            elif kind == "api-request-route":
                ledger.put("route", session, provider=enum(row.get("provider"), PROVIDERS) or "unknown")
            elif kind == "cost-state" and not subagent:
                start, duration = integer(row.get("startTime")), integer(row.get("totalDuration"))
                if start is not None and duration is not None:
                    snapshot = ledger.key("claude:cost", session, start, duration)
                    ledger.put("cost", snapshot, session=session, start=start, duration=duration,
                               usd=number(row.get("totalCostUSD")), api_duration=integer(row.get("totalAPIDuration")),
                               without_retries=integer(row.get("totalAPIDurationWithoutRetries")),
                               incomplete=row.get("hasUnknownModelCost") if isinstance(row.get("hasUnknownModelCost"), bool) else None)
            elif kind == "assistant" and project is not None:
                message = obj(row.get("message"))
                if message.get("model") == "<synthetic>":
                    stats["ignored_synthetic_assistant_rows"] += 1
                    return
                response = native(ledger, "claude", "response", message.get("id"))
                if isinstance(message.get("usage"), dict):
                    if response is None:
                        stats["unidentified_responses"] += 1
                    else:
                        ledger.put("response", response, family="claude", **common, node=node,
                                   client=enum(row.get("entrypoint"), CLAUDE_CLIENTS), model=model(message.get("model")),
                                   effort=enum(row.get("perTurnEffort"), EFFORTS) or enum(row.get("effort"), EFFORTS),
                                   request=native(ledger, "claude", "request", row.get("requestRef"), session),
                                   **usage_fields(message["usage"], "claude"))
                elif response:
                    stats["assistant_rows_without_usage"] += 1
                content = message.get("content")
                for block in content if isinstance(content, list) else ():
                    block = obj(block)
                    if block.get("type") != "tool_use" or block.get("name") != "Bash":
                        continue
                    operation = cli_operation(obj(block.get("input")).get("command"))
                    if operation:
                        event(ledger, "claude", "cli_call", native(ledger, "claude", "tool", block.get("id")),
                              operation=operation, **common)
            elif kind == "attachment" and project is not None:
                attachment = obj(row.get("attachment"))
                outcome = enum(attachment.get("type"), {"hook_success", "hook_error", "hook_cancelled"})
                if outcome:
                    event(ledger, "claude", "hook", event_node, outcome=outcome,
                          hook_event=enum(attachment.get("hookEvent"), HOOK_EVENTS),
                          duration_ms=integer(attachment.get("durationMs")), **common)
            elif kind == "system" and project is not None and row.get("subtype") == "api_error":
                event(ledger, "claude", "api_error", event_node, **common)

        return parse

    def codex(self, path):
        with scoped_db(path) as db:
            db.row_factory = sqlite3.Row
            fields = projection(db, "threads", ("id", "rollout_path", "cwd"), ("source", "model_provider", "originator"))
            rows = db.execute(f"SELECT {fields} FROM threads WHERE cwd IN ({placeholders(self.projects)}) ORDER BY id LIMIT ?",
                              (*self.projects, self.max_rows + 1)).fetchall()
        stats = Counter(files_discovered=0, scoped_sessions=0, ignored_ui_rows=0, unidentified_responses=0)
        seen = set()
        for row in rows[:self.max_rows]:
            sid = native(self.ledger, "codex", "session", row["id"])
            if not sid or sid in seen:
                continue
            seen.add(sid)
            project = self.projects[row["cwd"]]
            stats["scoped_sessions"] += 1
            with self.ledger.transaction():
                self.ledger.put("session", sid, family="codex", project=project)
                self.ledger.put("thread_snapshot", sid, provider=enum(row["model_provider"], PROVIDERS),
                                client=codex_client(row["originator"], row["source"]))
            if not ident(row["rollout_path"]) or not Path(row["rollout_path"]).is_absolute():
                stats["unreadable_files"] += 1
                continue
            file = Path(row["rollout_path"])
            stats["files_discovered"] += 1
            try:
                counts, pending = self.scan(file, "codex", sid, self.codex_parser(row["id"], sid, row["cwd"], project))
                stats.update(counts)
                stats["pending_files"] += pending
            except (OSError, MeasurementError):
                stats["unreadable_files"] += 1
        partial = len(rows) > self.max_rows or any(stats[key] for key in ("pending_files", "unreadable_files", "scope_mismatches",
                                                                        "out_of_scope_response_rows", "out_of_scope_turns",
                                                                        "invalid_records", "oversized_records", "unidentified_responses"))
        return {**stats, "state": "partial" if partial else "available", "row_limit_reached": len(rows) > self.max_rows}

    def codex_parser(self, raw_session, session, project_path, project):
        ledger = self.ledger

        def parse(row, state, stats):
            kind, payload = row.get("type"), obj(row.get("payload"))
            at = timestamp(row.get("timestamp"))
            common = {"project": project, "session": session, "at": at}
            if kind == "session_meta":
                state["verified"] = payload.get("id") == raw_session and payload.get("cwd") == project_path
                if state["verified"]:
                    ledger.put("session_meta", session, provider=enum(payload.get("model_provider"), PROVIDERS),
                               client=codex_client(payload.get("originator"), payload.get("source")),
                               call_origin=origin(payload.get("thread_source")))
                else:
                    stats["scope_mismatches"] += 1
                    ledger.put("rejected_session", session, rejected=True)
                return
            if state.get("verified") is False:
                return
            turn = native(ledger, "codex", "turn", payload.get("turn_id"), session)
            if kind == "turn_context" and turn:
                cwd = payload.get("cwd")
                turn_project = self.projects.get(cwd) if isinstance(cwd, str) else None
                if cwd is not None and turn_project is None:
                    ledger.put("excluded_turn", turn, excluded=True)
                    ledger.put("mixed_session", session, mixed=True)
                    stats["out_of_scope_turns"] += 1
                elif turn_project is not None or state.get("verified"):
                    ledger.put("turn_context", turn, project=turn_project,
                               model=model(payload.get("model")), effort=enum(payload.get("effort"), EFFORTS))
                    if turn_project is not None:
                        ledger.put("session", session, family="codex", project=turn_project)
            elif kind == "token_usage_record":
                # The response ledger is the only usage source. The UI event,
                # last-token count, and cumulative thread/turn counters overlap it.
                if payload.get("thread_id") != raw_session:
                    stats["scope_mismatches"] += 1
                    return
                response = native(ledger, "codex", "response", payload.get("response_id"))
                if not response:
                    stats["unidentified_responses"] += 1
                    return
                if turn and ledger.db.execute("SELECT 1 FROM observations WHERE kind='excluded_turn' AND identity=?", (turn,)).fetchone():
                    stats["out_of_scope_response_rows"] += 1
                    return
                ledger.put("response", response, family="codex", **common, turn=turn,
                           model=model(payload.get("model")), model_present=payload.get("model") is not None,
                           **usage_fields(obj(payload.get("usage")), "codex"))
            elif kind == "event_msg" and payload.get("type") == "token_count":
                stats["ignored_ui_rows"] += 1
            elif kind == "event_msg" and state.get("verified") and turn:
                event_turn = native(ledger, "codex", "event_turn", payload.get("turn_id"))
                if payload.get("type") == "task_started":
                    attribution = obj(payload.get("turn_attribution"))
                    turn_origin = origin(attribution.get("turn_trigger")) if attribution.get("turn_id") == payload.get("turn_id") else None
                    ledger.put("turn_origin", turn, turn_origin=turn_origin)
                    turn_event(ledger, "codex", event_turn, turn_origin=turn_origin, turn=turn, **common)
                elif payload.get("type") == "task_complete":
                    event(ledger, "codex", "turn_completed", event_turn, turn=turn, duration_ms=integer(payload.get("duration_ms")), **common)
            elif kind == "response_item" and state.get("verified") and payload.get("type") == "function_call":
                if payload.get("name") in ("exec_command", "functions.exec_command"):
                    try:
                        args = obj(json.loads(payload.get("arguments", "")))
                    except (TypeError, ValueError, RecursionError):
                        return
                    operation = cli_operation(args.get("cmd"))
                    if operation:
                        key = native(ledger, "codex", "tool", payload.get("call_id"))
                        event(ledger, "codex", "cli_call", key, operation=operation, turn=turn, **common)

        return parse

    def orca(self, path):
        ledger = self.ledger
        stats = Counter(scoped_dispatches=0)
        # The native worktree identity supplies the exact checkout. No task
        # title/spec, mail body, launch options, or task result is selected.
        checkout = f"instr(w.worktree_id,'::')>0 AND substr(w.worktree_id,instr(w.worktree_id,'::')+2) IN ({placeholders(self.projects)})"
        valid_id = "typeof(d.id)='text' AND length(d.id) BETWEEN 1 AND 1024 AND trim(d.id)<>'' AND instr(d.id,char(0))=0"
        scoped = f"""SELECT d.id,d.task_id,d.run_id,d.assignee_orca_session_id,d.retry_of_dispatch_id,
                    d.follow_up_of_dispatch_id,d.creator_turn_source,d.dispatched_at,d.completed_at,
                    substr(w.worktree_id,instr(w.worktree_id,'::')+2) AS cwd
                    FROM dispatch_contexts d JOIN worker_dispatches w ON w.dispatch_id=d.id
                    WHERE {checkout} AND {valid_id}"""
        with scoped_db(path) as db, ledger.transaction():
            db.row_factory = sqlite3.Row
            stats["invalid_dispatch_rows"] = db.execute(f"""SELECT count(*) FROM dispatch_contexts d
                JOIN worker_dispatches w ON w.dispatch_id=d.id WHERE {checkout} AND NOT ({valid_id})""",
                                                        tuple(self.projects)).fetchone()[0]
            rows = db.execute(scoped + " ORDER BY d.id LIMIT ?", (*self.projects, self.max_rows + 1)).fetchall()
            scope = {}
            for row in rows[:self.max_rows]:
                dispatch = native(ledger, "orca", "dispatch", row["id"])
                if not dispatch:
                    stats["invalid_dispatch_rows"] += 1
                    continue
                project = self.projects[row["cwd"]]
                task = native(ledger, "orca", "task", row["task_id"])
                scope[row["id"]] = project, dispatch, task
                native_session = native(ledger, "orca", "session", row["assignee_orca_session_id"])
                retry = native(ledger, "orca", "dispatch", row["retry_of_dispatch_id"])
                follow = native(ledger, "orca", "dispatch", row["follow_up_of_dispatch_id"])
                common = {"project": project, "dispatch": dispatch, "attempt": dispatch, "task": task,
                          "native_session": native_session, "call_origin": origin(row["creator_turn_source"])}
                ledger.put("dispatch", dispatch, **common, retry_of=retry, follow_up_of=follow)
                if ident(row["dispatched_at"]):
                    event(ledger, "orca", "dispatch_started", dispatch, at=timestamp(row["dispatched_at"]), **common)
                if retry:
                    event(ledger, "orca", "dispatch_retry", dispatch, at=timestamp(row["dispatched_at"]), **common)
                if follow:
                    event(ledger, "orca", "dispatch_follow_up", dispatch, at=timestamp(row["dispatched_at"]), **common)
                if row["completed_at"]:
                    event(ledger, "orca", "dispatch_settled", dispatch, at=timestamp(row["completed_at"]),
                          duration_ms=elapsed_ms(row["dispatched_at"], row["completed_at"]), **common)
            stats["scoped_dispatches"] = len(scope)
            partial = len(rows) > self.max_rows or stats["invalid_dispatch_rows"] > 0
            row_limited = len(rows) > self.max_rows
            # Only messages with an explicit native dispatch provenance link.
            if scope:
                # Native terminal resources may name a provider session directly.
                # This proves an association, not which turns the attempt caused.
                resource_fields = {"owner_dispatch_id", "origin_dispatch_id", "prior_owner_dispatch_ids", "resume_session"}
                if resource_fields <= columns(db, "worker_terminal_resources"):
                    resume = "CASE WHEN json_valid(r.resume_session) THEN r.resume_session ELSE '{}' END"
                    link_query = f"""WITH scoped AS ({scoped} ORDER BY d.id LIMIT ?)
                        SELECT r.owner_dispatch_id,r.origin_dispatch_id,
                        json_extract({resume},'$.agent') AS agent,
                        json_extract({resume},'$.providerSession.id') AS session_id,
                        json_extract({resume},'$.providerSession.cwd') AS cwd,
                        CASE WHEN json_valid(r.prior_owner_dispatch_ids) THEN json_array_length(r.prior_owner_dispatch_ids) END AS prior_count
                        FROM worker_terminal_resources r JOIN scoped s ON s.id=r.owner_dispatch_id
                        WHERE r.resume_session IS NOT NULL ORDER BY r.owner_dispatch_id LIMIT ?"""
                    links = db.execute(link_query, (*self.projects, self.max_rows, self.max_rows + 1)).fetchall()
                    partial |= len(links) > self.max_rows
                    row_limited |= len(links) > self.max_rows
                    for row in links[:self.max_rows]:
                        owner = scope.get(row["owner_dispatch_id"])
                        if not owner:
                            continue
                        project, dispatch, _ = owner
                        family = enum(row["agent"], {"claude", "codex"})
                        if not family or self.projects.get(row["cwd"]) != project:
                            continue
                        session = native(ledger, family, "session", row["session_id"])
                        if session:
                            reused = row["owner_dispatch_id"] != row["origin_dispatch_id"] or row["prior_count"] != 0
                            ledger.put("native_session_association", session, family=family, project=project,
                                       dispatch=dispatch, reused=reused)
                else:
                    stats["native_session_links_unavailable"] += 1
                message_query = f"""WITH scoped AS ({scoped} ORDER BY d.id LIMIT ?)
                    SELECT m.id,m.type,m.created_at,m.delivered_at,p.dispatch_id
                    FROM messages m JOIN message_dispatch_provenance p ON p.message_id=m.id
                    JOIN scoped s ON s.id=p.dispatch_id ORDER BY m.id LIMIT ?"""
                messages = db.execute(message_query, (*self.projects, self.max_rows, self.max_rows + 1)).fetchall()
                partial |= len(messages) > self.max_rows
                row_limited |= len(messages) > self.max_rows
                scoped_mail = []
                for row in messages[:self.max_rows]:
                    owner = scope.get(row["dispatch_id"])
                    if not owner:
                        continue
                    project, dispatch, task = owner
                    mid = native(ledger, "orca", "message", row["id"])
                    if not mid:
                        continue
                    scoped_mail.append(row["id"])
                    message_type = enum(row["type"], {"worker_done", "question", "escalation", "status", "handoff",
                                                      "heartbeat", "dispatch", "merge_ready", "decision_gate"})
                    common = {"project": project, "dispatch": dispatch, "task": task, "message_type": message_type}
                    event(ledger, "orca", "message_created", mid, at=timestamp(row["created_at"]), **common)
                    if row["delivered_at"]:
                        event(ledger, "orca", "message_delivered", mid, at=timestamp(row["delivered_at"]),
                              duration_ms=elapsed_ms(row["created_at"], row["delivered_at"]), **common)
                # A retained delivery can contain multiple scoped messages.
                # Count the delivery and its acknowledgement once by delivery ID.
                delivery_query = f"""WITH scoped AS ({scoped} ORDER BY d.id LIMIT ?)
                    SELECT v.id,v.created_at,v.acknowledged_at FROM deliveries v
                    WHERE v.run_id IN (SELECT run_id FROM scoped) AND EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid(v.message_ids) THEN v.message_ids ELSE '[]' END) j
                    JOIN json_each(?) mail ON mail.value=j.value) ORDER BY v.id LIMIT ?"""
                deliveries = db.execute(delivery_query, (*self.projects, self.max_rows, json.dumps(scoped_mail), self.max_rows + 1)).fetchall()
                partial |= len(deliveries) > self.max_rows
                row_limited |= len(deliveries) > self.max_rows
                for row in deliveries[:self.max_rows]:
                    did = native(ledger, "orca", "delivery", row["id"])
                    event(ledger, "orca", "delivery", did, at=timestamp(row["created_at"]))
                    if row["acknowledged_at"]:
                        event(ledger, "orca", "delivery_ack", did, at=timestamp(row["acknowledged_at"]),
                              duration_ms=elapsed_ms(row["created_at"], row["acknowledged_at"]))
        return {**stats, "state": "partial" if partial else "available", "row_limit_reached": row_limited}

    def agy(self, path):
        ledger = self.ledger
        uri_projects = {**self.projects, **{Path(p).as_uri(): key for p, key in self.projects.items()}}
        with scoped_db(path) as db:
            rows = db.execute(f"""SELECT conversation_id,step_count,workspace_uris FROM conversation_summaries
                WHERE EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid(workspace_uris) THEN workspace_uris ELSE '[]' END)
                WHERE value IN ({placeholders(uri_projects)})) ORDER BY conversation_id LIMIT ?""",
                              (*uri_projects, self.max_rows + 1)).fetchall()
        stats = Counter(scoped_sessions=0, opaque_generation_rows=0, unreadable_conversations=0,
                        scoped_step_count=0, mixed_workspace_skipped=0)
        unknown_steps = False
        with ledger.transaction():
            for raw_id, steps, workspaces in rows[:self.max_rows]:
                uris = json.loads(workspaces)
                if not isinstance(uris, list) or not uris or not all(isinstance(uri, str) and uri in uri_projects for uri in uris):
                    stats["mixed_workspace_skipped"] += 1
                    continue
                sid = native(ledger, "agy", "session", raw_id)
                if not sid:
                    continue
                project_ids = {uri_projects[uri] for uri in uris}
                project = next(iter(project_ids)) if len(project_ids) == 1 else None
                stats["scoped_sessions"] += 1
                if integer(steps) is None:
                    unknown_steps = True
                else:
                    stats["scoped_step_count"] += steps
                ledger.put("session", sid, family="agy", project=project)
                count = None
                if re.fullmatch(r"[A-Za-z0-9_-]+", raw_id):
                    try:
                        with scoped_db(path.parent / "conversations" / (raw_id + ".db")) as conv:
                            count = conv.execute("SELECT count(*) FROM gen_metadata").fetchone()[0]
                    except (sqlite3.Error, OSError):
                        pass
                if count is None:
                    stats["unreadable_conversations"] += 1
                else:
                    stats["opaque_generation_rows"] += count
                ledger.put("agy_activity", sid, project=project, steps=integer(steps), opaque_generation_rows=count)
        if stats["unreadable_conversations"]:
            # A partial count is not a complete opaque-row total.
            stats.pop("opaque_generation_rows", None)
        if unknown_steps:
            stats.pop("scoped_step_count", None)
        return {**stats, "state": "partial" if len(rows) > self.max_rows or stats["unreadable_conversations"] or stats["mixed_workspace_skipped"] else "available",
                "row_limit_reached": len(rows) > self.max_rows, "model_calls": None, "token_usage": None}

    def gemini(self, path):
        mapping = obj(json.loads(path.read_text(encoding="utf-8"))).get("projects")
        if not isinstance(mapping, dict):
            raise MeasurementError("unsupported source schema")
        scoped_paths = {*self.projects, *(Path(project).as_uri() for project in self.projects)}
        aliases = set()
        for project in scoped_paths:
            alias = mapping.get(project)
            if (isinstance(alias, str) and re.fullmatch(r"[A-Za-z0-9_-]+", alias)
                    and all(key in scoped_paths for key, value in mapping.items() if value == alias)):
                aliases.add(alias)
        files = set()
        for alias in aliases:
            directory = path.parent / "tmp" / alias / "chats"
            files.update(file.resolve() for file in directory.glob("session-*.json") if file.is_file())
        return {"state": "available", "mapped_projects": len(aliases), "scoped_chat_files": len(files) if aliases else None,
                "model_calls": None, "token_usage": None}

    def manifest(self, path):
        """Explicit metadata attestations, never inferred from task or prompt text."""
        ledger = self.ledger

        def parse(row, state, stats):
            project = self.projects.get(row.get("project")) if isinstance(row.get("project"), str) else None
            raw_unit = ident(row.get("unit_id"))
            if not project or not raw_unit:
                stats["invalid_records"] += 1
                return
            # Unit IDs are unique within the opt-in ledger scope. A completed
            # unit can have explicitly linked phases in multiple checkouts.
            unit = ledger.key("unit", raw_unit)
            if row.get("kind") == "unit" and row.get("completed") is False:
                stats["pending_units"] += 1
            elif row.get("kind") == "unit" and row.get("completed") is True:
                expected = obj(row.get("expected_responses"))
                ledger.put("unit", unit, project=project, completed=True,
                           cohort=native(ledger, "unit", "cohort", row.get("cohort_id")),
                           revision=native(ledger, "unit", "revision", row.get("revision")),
                           patch=native(ledger, "unit", "patch", row.get("patch_id")),
                           **{"expected_" + phase: integer(expected.get(phase)) for phase in PHASES})
            elif row.get("kind") == "link":
                family = enum(row.get("family"), {"claude", "codex"})
                phase = enum(row.get("phase"), PHASES)
                session = native(ledger, family, "session", row.get("session_id")) if family else None
                if not family or not phase or not session:
                    stats["invalid_records"] += 1
                    return
                response = native(ledger, family, "response", row.get("response_id"))
                turn = native(ledger, family, "turn", row.get("turn_id"), session)
                if (("response_id" in row and not response) or ("turn_id" in row and not turn)
                        or (not response and not turn and row.get("dedicated_session") is not True)):
                    stats["invalid_records"] += 1
                    return
                dispatch = native(ledger, "orca", "dispatch", row.get("dispatch_id"))
                attempt = native(ledger, "orca", "dispatch", row.get("attempt_id") or row.get("dispatch_id"))
                if ("dispatch_id" in row and not dispatch) or ("attempt_id" in row and not native(ledger, "orca", "dispatch", row.get("attempt_id"))):
                    stats["invalid_records"] += 1
                    return
                target = ledger.key("link", project, family, session, response, turn)
                ledger.put("link", target, project=project, family=family, session=session, response=response,
                           turn=turn, unit=unit, phase=phase,
                           dispatch=dispatch, attempt=attempt)
            else:
                stats["invalid_records"] += 1

        counts, pending = self.scan(path, "manifest", "scope", parse)
        return {**counts, "state": "partial" if pending or counts.get("invalid_records") else "available"}
