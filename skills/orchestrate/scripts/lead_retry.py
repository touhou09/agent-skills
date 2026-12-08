"""Opt-in, bounded recovery of the same local Codex lead after an explicit transient error.

The dashboard calls tick separately from its read-only collector. No model, account,
session, worker, approval or service is created or changed. Ambiguous sends stop.
"""
import contextlib
import fcntl
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import tempfile
import time

DELAYS = (60, 180, 600)
FIELDS = ("run", "terminal", "worktree", "runtime", "incarnation", "session", "generation", "model_label")
CAPACITY = "Selected model is at capacity. Please try a different model."
TRANSPORT = re.compile(r"^(?:stream disconnected before completion:|websocket error:) "
                       r".*(?:connection reset|connection closed|connection timed out|connection was closed)", re.I)


class Unverified(Exception):
    pass


def load(path, default=None):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def save(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".lead-retry-")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)


def local_orca(*args):
    """Use this host's authenticated CLI, never a forwarded target terminal identity."""
    import orca_settings
    env = os.environ.copy()
    env.pop("ORCA_PAIRING_CODE", None)
    env.pop("ORCA_ENVIRONMENT", None)
    result = subprocess.run([os.environ.get("ORCA_CLI_COMMAND", "orca"), *orca_settings.full(args),
                             "--environment", "local", "--json"], env=env, stdin=subprocess.DEVNULL,
                            text=True, capture_output=True, timeout=20)
    if result.returncode:
        raise Unverified("native command failed")
    return json.loads(result.stdout)


def native(call, target, *args):
    out = call(*args)
    if not isinstance(out, dict) or out.get("ok") is not True or \
            (out.get("_meta") or {}).get("runtimeId") != target["runtime"]:
        raise Unverified("native runtime or result unverified")
    result = out.get("result")
    if not isinstance(result, dict):
        raise Unverified("native result is not an object")
    return result


def targets(cfg):
    if not isinstance(cfg, dict):
        raise ValueError("lead_retry must be an object")
    raw = cfg.get("targets", [])
    if not isinstance(raw, list) or len(raw) > 32:
        raise ValueError("lead_retry.targets must be a list of at most 32 explicit local bindings")
    result = {}
    for target in raw:
        if not isinstance(target, dict) or any(k not in target for k in FIELDS):
            raise ValueError("lead retry binding lacks an identity pin")
        if any(not isinstance(target[k], str) or not target[k] or len(target[k]) > 1000 or
               any(ord(c) < 32 for c in target[k]) for k in FIELDS if k != "generation") or \
                type(target["generation"]) is not int or target["generation"] < 0 or "::" not in target["worktree"]:
            raise ValueError("invalid lead retry binding")
        pin = {k: target[k] for k in FIELDS}
        key = hashlib.sha256(json.dumps(pin, sort_keys=True).encode()).hexdigest()[:24]
        if any(t["terminal"] == pin["terminal"] and k != key for k, t in result.items()):
            raise ValueError("conflicting bindings for one terminal")
        result[key] = pin
    return result


def human_blocked(root, target):
    """Local decisions and permission records supplement the fresh native gate read."""
    try:
        store = load(root / "decisions.json", {})
        decisions = store.get("decisions", {})
        decisions = decisions.values() if isinstance(decisions, dict) else decisions
        if any(d.get("handle") == target["terminal"] and d.get("status") == "open" for d in decisions):
            return True
        prompt = load(root / "prompts" / (target["terminal"] + ".json"))
        return bool(prompt)
    except (OSError, ValueError, TypeError, AttributeError):
        return True


def observe(target, call, blocked):
    def get(*args):
        return native(call, target, *args)
    runs = get("orchestration", "run-list", "--full").get("runs", [])
    owners = [r for r in runs if r.get("id") == target["run"]]
    if len(owners) != 1 or owners[0].get("legacy") not in (False, 0) or \
            owners[0].get("coordinator_handle") != target["terminal"] or \
            owners[0].get("consumer_generation") != target["generation"]:
        raise Unverified("Run owner changed")
    gates = get("orchestration", "gate-list", "--run", target["run"], "--full").get("gates")
    if not isinstance(gates, list):
        raise Unverified("gate state unavailable")
    if any(g.get("status") not in ("resolved", "cancelled") for g in gates) or blocked(target):
        return {"status": "blocked", "reason": "human decision or permission pending"}
    term = get("terminal", "show", "--terminal", target["terminal"]).get("terminal", {})
    if term.get("handle") != target["terminal"] or term.get("worktreeId") != target["worktree"] or \
            term.get("incarnationId") != target["incarnation"] or term.get("agentIdentity") != "codex" or \
            not term.get("connected") or not term.get("writable") or term.get("orphaned"):
        raise Unverified("terminal identity or connection changed")
    if type(term.get("lastOutputAt")) not in (int, float) or not math.isfinite(term["lastOutputAt"]) or term["lastOutputAt"] <= 0:
        raise Unverified("terminal output observation unavailable")
    worktrees = get("worktree", "ps", "--limit", "500").get("worktrees", [])
    agents = [a for w in worktrees if w.get("path") == target["worktree"].partition("::")[2]
              for a in w.get("agents", []) if a.get("address") == target["terminal"]]
    if len(agents) != 1 or agents[0].get("orcaSessionId") != target["session"] or \
            agents[0].get("agentType") != "codex" or agents[0].get("hasLivePty") is not True:
        raise Unverified("agent session changed or unverified")
    agent = agents[0]
    screen = get("terminal", "read", "--terminal", target["terminal"], "--screen").get("terminal", {})
    if screen.get("source") != "screen" or screen.get("handle") != target["terminal"] or \
            screen.get("status") != "running" or screen.get("draft"):
        raise Unverified("fresh rendered screen unavailable or owner composing")
    lines = screen.get("tail")
    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
        raise Unverified("rendered lines unavailable")
    tail = lines[-8:]
    prompt_at = next((i for i in range(len(tail) - 1, -1, -1) if tail[i].lstrip().startswith("›")), len(tail))
    footer = next((line.strip() for line in tail[prompt_at + 1:] if line.strip()), "")
    fields = [part.strip() for part in footer.split("·")]
    if len(fields) < 4 or fields[2] != target["model_label"]:
        raise Unverified("selected model label changed")
    busy = agent.get("state") in ("working", "waiting") or (agent.get("mainAgent") or {}).get("state") in ("working", "waiting")
    errors = [line.strip().lstrip("■✗ ") for line in lines if re.match(r"\s*[■✗]", line)]
    error = errors[-1] if errors else ""
    if busy:
        return {"status": "working", "reason": "lead is active", "clear": not error,
                "active_goal": "Pursuing goal" in footer or "Goal active" in footer}
    if agent.get("state") != "done" or (agent.get("mainAgent") or {}).get("state") != "done" or \
            agent.get("interrupted") is not False or "Goal stalled" not in footer or \
            "Goal paused" in footer or "Pursuing goal" in footer or "Goal active" in footer:
        return {"status": "blocked", "reason": "goal not verified as idle and stalled"}
    prompts = [line.strip() for line in lines[-8:] if line.lstrip().startswith("›")]
    if prompts != ["› Ask Codex to do anything"]:
        return {"status": "blocked", "reason": "input is not a verified empty Codex prompt"}
    reason = "model capacity" if error == CAPACITY else "connection interrupted" if TRANSPORT.match(error) else None
    if not reason or re.search(r"\b(?:401|403|429)\b|usage limit|quota|permission|auth", error, re.I):
        return {"status": "blocked", "reason": "error is not an approved transient"}
    return {"status": "eligible", "reason": reason, "error": hashlib.sha256(error.encode()).hexdigest(),
            "output": term.get("lastOutputAt")}


def rows(root):
    data = load(pathlib.Path(root) / "lead-retry.json", {})
    enabled = set(data.get("enabled", []))
    return [{**r, "status": r["status"] if key in enabled else "disabled"}
            for key, r in data.get("targets", {}).items()]


def validate(data):
    if not isinstance(data, dict) or data.get("v") != 1 or not isinstance(data.get("targets"), dict):
        raise ValueError("lead retry state is invalid; refusing to reset attempt history")
    for row in data["targets"].values():
        if not isinstance(row, dict) or type(row.get("attempts")) is not int or not 0 <= row["attempts"] <= len(DELAYS) or \
                row.get("status") not in ("monitoring", "scheduled", "awaiting_resume", "recovered", "blocked", "exhausted", "uncertain", "sending"):
            raise ValueError("lead retry attempt history is invalid")
        due = row.get("next_at")
        if due is not None and (type(due) not in (int, float) or not math.isfinite(due) or due < 0):
            raise ValueError("lead retry deadline is invalid")


def tick(root, cfg, call=local_orca, now=None, blocked=None):
    root = pathlib.Path(root)
    bindings = targets(cfg)
    path = root / "lead-retry.json"
    if not bindings and not path.exists():
        return []
    root.mkdir(parents=True, exist_ok=True)
    fd = os.open(root / "lead-retry.lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return rows(root)
        data = load(path, {"v": 1, "targets": {}})
        validate(data)
        data["enabled"] = list(bindings)
        now = time.time() if now is None else now
        blocked = blocked or (lambda t: human_blocked(root, t))
        for key, target in bindings.items():
            row = data["targets"].setdefault(key, {"run": target["run"], "session": target["worktree"],
                   "terminal": target["terminal"], "attempts": 0, "status": "monitoring", "next_at": None})
            row["updated_at"] = now
            uncertain = row["status"] in ("sending", "uncertain")
            if uncertain:
                row.update(status="uncertain", next_at=None, reason="previous input delivery is uncertain; inspect the same lead")
            try:
                seen = observe(target, call, blocked)
            except (Unverified, OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
                if not uncertain:
                    row.update(status="blocked", reason="native identity or observation unverified", next_at=None)
                continue
            if seen["status"] == "working":
                if row["attempts"] and seen["active_goal"]:
                    row.update(status="recovered", started=True, reason="same lead observed pursuing its goal")
                    row["clear"] = seen["clear"]
                elif not row["attempts"] and seen["active_goal"] and seen["clear"]:
                    row.update(status="monitoring", next_at=None, reason="same lead observed healthy work")
                continue
            if uncertain:
                continue
            if seen["status"] != "eligible":
                row.update(status="blocked", reason=seen["reason"], next_at=None)
                continue
            if row.pop("clear", False):
                row.update(attempts=0, next_at=None, started=False)
            row["reason"] = seen["reason"]
            if row["attempts"] and not row.get("started"):
                row.update(status="uncertain", next_at=None, reason="accepted input has no observed turn start")
                continue
            if row["attempts"] and seen["output"] <= row.get("last_error_output", seen["output"]):
                row.update(status="uncertain", next_at=None, reason="no new failure output after the last resume attempt")
                continue
            if row["attempts"] >= len(DELAYS):
                row.update(status="exhausted", next_at=None, reason="three resume attempts exhausted")
                continue
            row["status"] = "scheduled"
            if row["next_at"] is None:
                row["next_at"] = now + DELAYS[row["attempts"]]
            if now < row["next_at"]:
                continue
            # Refresh every identity, gate and UI predicate immediately before sending.
            try:
                confirm = observe(target, call, blocked)
            except (Unverified, OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
                confirm = {"status": "blocked"}
            if confirm != seen:
                row.update(status="blocked", next_at=None, reason="preflight changed; no input sent")
                continue
            row.update(status="sending", attempts=row["attempts"] + 1, next_at=None,
                       last_attempt=now, last_error_output=seen["output"], started=False)
            save(path, data)  # Durable intent BEFORE the mutation; a crash cannot create a duplicate.
            try:
                sent = native(call, target, "terminal", "send", "--terminal", target["terminal"],
                              "--text", "/goal resume", "--enter", "--wait-submit", "5").get("send", {})
                prompt = sent.get("prompt") or {}
                if sent.get("accepted") is not True or not prompt.get("requestId") or \
                        prompt.get("processIncarnation") != target["incarnation"]:
                    raise Unverified("input receipt incomplete")
                row.update(status="awaiting_resume", request_id=prompt["requestId"],
                           started="turn_started" in prompt.get("stages", []), reason="input accepted; awaiting observed recovery",
                           next_at=now + DELAYS[row["attempts"]] if row["attempts"] < len(DELAYS) else None)
            except (Unverified, OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
                row.update(status="uncertain", next_at=None, reason="input delivery uncertain; no automatic resend")
            save(path, data)
        save(path, data)
    return rows(root)
