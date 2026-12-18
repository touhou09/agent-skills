"""Aggregate unique responses and independently observed coordination events."""
from collections import Counter, defaultdict

from p0_sources import FAMILIES, PHASES, PROVIDERS
from p0_store import consensus


TOKEN_FIELDS = ("input_tokens", "uncached_input_tokens", "output_tokens", "cache_read_input_tokens",
                "cache_write_input_tokens", "cache_write_5m_tokens", "cache_write_1h_tokens",
                "reasoning_output_tokens", "reported_total_tokens", "derived_total_tokens")
CORE_TOKENS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_write_input_tokens")
COMPARABLE_TOKENS = {"claude": CORE_TOKENS, "codex": ("input_tokens", "output_tokens", "cache_read_input_tokens")}
DIMENSIONS = ("family", "client", "provider", "model", "effort", "input_semantics")
EVENTS = ("api_request", "api_error", "turn_started", "turn_completed", "wake", "cli_call", "hook",
          "dispatch_started", "dispatch_settled", "dispatch_retry", "dispatch_follow_up",
          "message_created", "message_delivered", "delivery", "delivery_ack")


def merged(ledger, kind):
    return {identity: consensus(rows) for identity, rows in ledger.groups(kind)}


def metric(rows, key):
    known = [row[key] for row in rows if row.get(key) is not None]
    missing = len(rows) - len(known)
    subtotal = sum(known) if known else None
    return {"total": subtotal if not missing else None, "known_sum": subtotal, "known": len(known), "unknown": missing}


def breakdown(rows, key):
    return dict(sorted(Counter(row.get(key) or "unknown" for row in rows).items()))


def usage_groups(responses):
    groups = defaultdict(list)
    for row in responses:
        groups[tuple(row.get(field) for field in DIMENSIONS)].append(row)
    return [{**dict(zip(DIMENSIONS, dimensions)), "responses": len(rows),
             "comparison_required_tokens": list(COMPARABLE_TOKENS.get(dimensions[0], ())),
             "tokens": {name: metric(rows, name) for name in TOKEN_FIELDS}}
            for dimensions, rows in sorted(groups.items(), key=lambda item: tuple(str(x) for x in item[0]))]


def ancestry(nodes):
    """Resolve only explicit same-session parent links; cycles/gaps are unknown."""
    cache = {}

    def resolve(node):
        visited = set()
        answer = {}
        while node and node not in visited:
            if node in cache:
                answer = cache[node]
                break
            visited.add(node)
            row = nodes.get(node, {})
            if row.get("root"):
                answer = {key: row.get(key) for key in ("turn", "turn_origin")}
                break
            if row.get("root") is not False or "parent" in row.get("conflicts", ()):
                break
            node = row.get("parent")
        for key in visited:
            cache[key] = answer
        return answer

    return resolve


def responses_of(ledger, exclusions=None):
    routes = merged(ledger, "route")
    mixed = merged(ledger, "mixed_session")
    requests = merged(ledger, "request")
    sessions = merged(ledger, "session_meta")
    session_scope = merged(ledger, "session")
    snapshots = merged(ledger, "thread_snapshot")
    contexts = merged(ledger, "turn_context")
    origins = merged(ledger, "turn_origin")
    excluded = merged(ledger, "excluded_turn")
    rejected = merged(ledger, "rejected_session")
    resolve = ancestry(merged(ledger, "node"))
    responses = []
    for rid, observations in ledger.groups("response"):
        enriched = []
        provider_evidence, model_evidence = set(), set()
        for row in observations:
            family, session = row.get("family"), row.get("session")
            if family == "claude":
                row.update(resolve(row.pop("node", None)))
                route = routes.get(session, {}).get("provider")
                if session not in mixed and route in PROVIDERS:
                    row["provider"] = route
                    provider_evidence.add("claude_session_route")
                row["call_origin"] = requests.get(row.get("request"), {}).get("call_origin")
                if row.get("model"):
                    model_evidence.add("response")
            elif family == "codex":
                turn = row.get("turn")
                if session in rejected or turn in excluded or (session in mixed and turn not in contexts):
                    if exclusions is not None:
                        exclusions["excluded_response_observations"] += 1
                    continue
                meta, snapshot = sessions.get(session, {}), snapshots.get(session, {})
                for field in ("provider", "client"):
                    if field in meta:
                        row[field] = meta[field]
                        if field == "provider":
                            provider_evidence.add("codex_session_meta")
                    elif field not in meta.get("conflicts", ()) and field in snapshot:
                        row[field] = snapshot[field]
                        if field == "provider":
                            provider_evidence.add("codex_thread_snapshot")
                context = contexts.get(turn, {})
                if "project" in context.get("conflicts", ()):
                    row["project"] = None
                elif context.get("project") is not None:
                    row["project"] = context["project"]
                elif "project" in session_scope.get(session, {}).get("conflicts", ()):
                    # The thread's starting checkout no longer establishes the
                    # response checkout when multiple scoped cwd values exist.
                    row["project"] = None
                direct_model = row.pop("model_present", False)
                if row.get("model"):
                    model_evidence.add("response")
                elif not direct_model and context.get("model"):
                    row["model"] = context["model"]
                    model_evidence.add("matching_turn_context")
                row["effort"] = context.get("effort")
                row["turn_origin"] = origins.get(turn, {}).get("turn_origin")
                row["call_origin"] = row["turn_origin"]
                row["session_origin"] = meta.get("call_origin")
            enriched.append(row)
        if not enriched:
            if exclusions is not None:
                exclusions["excluded_responses"] += 1
            continue
        row = consensus(enriched)
        row["response"] = rid
        row["provider_provenance"] = "+".join(sorted(provider_evidence)) if row.get("provider") else None
        row["model_provenance"] = "+".join(sorted(model_evidence)) if row.get("model") else None
        if row.get("family") == "claude":
            row["input_semantics"] = "excludes_cache_read_and_write"
            row["uncached_input_tokens"] = row.get("input_tokens")
            if all(row.get(name) is not None for name in CORE_TOKENS):
                row["derived_total_tokens"] = sum(row[name] for name in CORE_TOKENS)
            if all(row.get(name) is not None for name in ("cache_write_input_tokens", "cache_write_5m_tokens", "cache_write_1h_tokens")):
                if row["cache_write_input_tokens"] != row["cache_write_5m_tokens"] + row["cache_write_1h_tokens"]:
                    row["conflicts"].append("cache_write_breakdown_mismatch")
        elif row.get("family") == "codex":
            row["input_semantics"] = "includes_cached_input"
            total, cached = row.get("input_tokens"), row.get("cache_read_input_tokens")
            if total is not None and cached is not None:
                if cached <= total:
                    row["uncached_input_tokens"] = total - cached
                else:
                    row["conflicts"].append("cache_read_exceeds_input")
        responses.append(row)
    return responses


def units_of(ledger, responses):
    definitions = merged(ledger, "unit")
    mixed = merged(ledger, "mixed_session")
    indexed = defaultdict(list)
    for _, observations in ledger.groups("link"):
        for link in observations:
            indexed[(link.get("project"), link.get("family"), link.get("session"))].append(link)
    attributed = defaultdict(list)
    ambiguous_units = set()
    ambiguous = 0
    for row in responses:
        links = [link for link in indexed[(row.get("project"), row.get("family"), row.get("session"))]
                 if (not link.get("response") or link["response"] == row["response"])
                 and (not link.get("turn") or link["turn"] == row.get("turn"))
                 and (link.get("response") or link.get("turn") or row.get("session") not in mixed)]
        choices = {(link["unit"], link["phase"]) for link in links}
        if len(choices) > 1:
            ambiguous += 1
            ambiguous_units.update(unit for unit, _ in choices)
            continue
        if not choices:
            continue
        unit, phase = next(iter(choices))
        row["unit"], row["phase"] = unit, phase
        link = consensus(links)
        row["dispatch"], row["attempt"] = link.get("dispatch"), link.get("attempt")
        if "dispatch" in link["conflicts"] or "attempt" in link["conflicts"]:
            ambiguous_units.add(unit)
        attributed[(unit, phase)].append(row)

    complete = []
    cohort_units = defaultdict(list)
    for uid, definition in sorted(definitions.items()):
        comparable = (not definition["conflicts"] and uid not in ambiguous_units
                      and all(definition.get(field) for field in ("cohort", "revision", "patch")))
        phases = {}
        for phase in PHASES:
            rows = attributed[(uid, phase)]
            expected = definition.get("expected_" + phase)
            present = len(rows) if rows or expected == 0 else None
            phase_complete = (expected is not None and expected == len(rows)
                              and all(not row["conflicts"] and all(row.get(name) is not None for name in COMPARABLE_TOKENS.get(row.get("family"), CORE_TOKENS))
                                      and all(row.get(name) for name in ("provider", "client", "model")) for row in rows))
            comparable = comparable and phase_complete
            phases[phase] = {"expected_responses": expected, "observed_responses": present,
                             "complete": phase_complete, "usage": usage_groups(rows)}
        complete.append({"unit_id": uid, "cohort_id": definition.get("cohort"), "revision": definition.get("revision"),
                         "patch_id": definition.get("patch"), "comparable": bool(comparable), "phases": phases})
        if comparable:
            cohort_units[definition["cohort"]].append(uid)
    cohorts = [{"cohort_id": cohort, "completed_units": len(ids),
                "phases": {phase: {"responses": sum(len(attributed[(uid, phase)]) for uid in ids),
                                   "usage": usage_groups([row for uid in ids for row in attributed[(uid, phase)]])}
                           for phase in PHASES}}
               for cohort, ids in sorted(cohort_units.items())]
    return {"completed": complete, "comparable_cohorts": cohorts, "ambiguous_responses": ambiguous,
            "unattributed_responses": sum("unit" not in row for row in responses),
            "responses_linked_to_uncompleted_units": sum("unit" in row and row["unit"] not in definitions for row in responses)}


def estimates_of(ledger, sessions):
    mixed = merged(ledger, "mixed_session")
    snapshots = defaultdict(list)
    for _, rows in ledger.groups("cost"):
        # Keep the entire snapshot's identity, and quarantine disagreements.
        row = consensus(rows)
        if row.get("session"):
            snapshots[row["session"]].append(row)
    latest = []
    for sid, session in sessions.items():
        if session.get("family") != "claude":
            continue
        candidates = snapshots[sid]
        if sid in mixed or not candidates or len({row.get("start") for row in candidates}) != 1:
            latest.append({})
            continue
        row = max(candidates, key=lambda item: item.get("duration", -1))
        latest.append(row)
    usd = metric(latest, "usd")
    incomplete = sum(row.get("incomplete") is not False for row in latest)
    if incomplete:
        usd["total"] = None
    return {"claude_cost_state": {"provenance": "client_estimate_snapshot", "sessions": len(latest),
                                  "usd": usd, "api_duration_ms": metric(latest, "api_duration"),
                                  "api_duration_without_retries_ms": metric(latest, "without_retries"),
                                  "incomplete_or_unknown_model_cost": incomplete}}


def events_of(ledger):
    mixed = merged(ledger, "mixed_session")
    excluded = merged(ledger, "excluded_turn")
    contexts = merged(ledger, "turn_context")
    rejected = merged(ledger, "rejected_session")
    groups = defaultdict(list)
    for _, observations in ledger.groups("event"):
        valid = []
        for row in observations:
            if row.get("family") == "codex" and (row.get("session") in rejected or row.get("turn") in excluded
                    or (row.get("session") in mixed and row.get("turn") not in contexts)):
                continue
            if row.get("event") == "api_request" and row.get("session") in mixed:
                # No-cwd records of a mixed-scope session cannot supply a
                # project-level count even when response references are exact.
                continue
            valid.append(row)
        row = consensus(valid)
        if row.get("event"):
            groups[row["event"]].append(row)
    return {kind: {"count": len(groups[kind]), "conflicting": sum(bool(row["conflicts"]) for row in groups[kind]),
                   "by_family": breakdown(groups[kind], "family"),
                   "by_origin": breakdown(groups[kind], "turn_origin" if kind in ("wake", "turn_started") else "call_origin"),
                   "by_operation": breakdown(groups[kind], "operation") if kind == "cli_call" else {},
                   "duration_ms": metric(groups[kind], "duration_ms")}
            for kind in EVENTS}


def availability_of(ledger, sessions, responses):
    import json
    sources = defaultdict(list)
    for family, status in ledger.db.execute("SELECT family,status FROM sources"):
        sources[family].append(json.loads(status))
    availability = {}
    mixed = merged(ledger, "mixed_session")
    for family in (*FAMILIES, "manifest"):
        slots = sources[family]
        states = {slot["state"] for slot in slots}
        if not states:
            state = "not_configured"
        elif len(states) == 1:
            state = next(iter(states))
        else:
            state = "partial"
        keys = {key for slot in slots for key, value in slot.items() if isinstance(value, int) and not isinstance(value, bool)}
        # All slots must supply a counter before it can be a complete total.
        summary = {key: sum(slot[key] for slot in slots) if all(key in slot for slot in slots) else None for key in keys}
        summary["state"] = state
        summary["source_slots"] = len(slots)
        if any("row_limit_reached" in slot for slot in slots):
            summary["row_limit_reached"] = any(slot.get("row_limit_reached") is True for slot in slots)
        if family in ("claude", "codex", "agy"):
            seen_sessions = sum(row.get("family") == family for row in sessions.values())
            summary["scoped_sessions"] = seen_sessions if seen_sessions or state in ("available", "partial") else None
        if family in ("claude", "codex"):
            seen_responses = sum(row.get("family") == family for row in responses)
            summary["observed_responses"] = seen_responses if seen_responses or state in ("available", "partial") else None
            seen_mixed = sum(sid in mixed and row.get("family") == family for sid, row in sessions.items())
            summary["mixed_sessions"] = seen_mixed if seen_mixed or state in ("available", "partial") else None
        if family in ("claude", "codex", "agy", "gemini"):
            # A response ledger cannot establish the total number of attempted
            # provider calls; AGY and Gemini have no supported token source.
            summary["model_calls"] = None
        if family in ("agy", "gemini"):
            summary["token_usage"] = None
        if family == "agy":
            summary["observed_responses"] = None
            summary.setdefault("opaque_generation_rows", None)
            summary.setdefault("scoped_step_count", None)
        if family == "gemini":
            summary.setdefault("scoped_chat_files", None)
            summary.setdefault("mapped_projects", None)
        availability[family] = summary
    return availability


def report(ledger):
    sessions = merged(ledger, "session")
    exclusions = Counter(excluded_responses=0, excluded_response_observations=0)
    responses = responses_of(ledger, exclusions)
    units = units_of(ledger, responses)
    dispatches = merged(ledger, "dispatch")
    associations = {session: row for session, row in merged(ledger, "native_session_association").items()
                    if row.get("reused") is False and not row["conflicts"] and row.get("dispatch")}
    associated = [row for row in responses if row.get("session") in associations
                  and associations[row["session"]].get("project") == row.get("project")]
    times = [row["at"] for row in responses if row.get("at")]
    return {"schema_version": 1, "usage": usage_groups(responses), "coverage": {
                "responses": len(responses), "conflicting_responses": sum(bool(row["conflicts"]) for row in responses),
                **exclusions,
                "mixed_sessions": len(merged(ledger, "mixed_session")),
                "first_response_at": min(times) if times else None, "last_response_at": max(times) if times else None,
                "timestamp_unknown": len(responses) - len(times),
                "session_linked": sum(row.get("session") is not None for row in responses),
                "project_linked": sum(row.get("project") is not None for row in responses),
                "turn_linked": sum(row.get("turn") is not None for row in responses),
                "dispatch_linked": sum(row.get("dispatch") is not None for row in responses),
                "attempt_linked": sum(row.get("attempt") is not None for row in responses),
                "client": breakdown(responses, "client"), "provider": breakdown(responses, "provider"),
                "provider_provenance": breakdown(responses, "provider_provenance"), "model": breakdown(responses, "model"),
                "model_provenance": breakdown(responses, "model_provenance"), "effort": breakdown(responses, "effort"),
                "turn_origin": breakdown(responses, "turn_origin"), "call_origin": breakdown(responses, "call_origin"),
                "session_origin": breakdown(responses, "session_origin"),
                "sessions_with_responses": len({row["session"] for row in responses if row.get("session")}),
                "native_response_session_associated": len(associated),
                "scoped_native_dispatches": len(dispatches),
                "native_dispatches_with_orca_session": sum(row.get("native_session") is not None for row in dispatches.values())},
            "events": events_of(ledger), "availability": availability_of(ledger, sessions, responses),
            "estimates": estimates_of(ledger, sessions), "billed_usd": None, "billed_provenance": None, "units": units}
