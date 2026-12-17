#!/usr/bin/env python3
"""Offline tests for tracker.py: python3 test_tracker.py

Linear runs against a fake `orca` placed first on PATH; Jira runs against a local http.server.
Nothing here reaches a real tracker.
"""

import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
TRACKER = os.path.join(HERE, "tracker.py")
LINEAR_SAMPLE = os.path.join(HERE, "testdata", "linear_list_issues.json")
sys.path.insert(0, HERE)
import tracker  # noqa: E402

# Canned `orca linear` responses. The list-issues page split exercises cursor paging.
FAKE_ORCA = r'''#!/usr/bin/env python3
import json, os, re, sys
args = sys.argv[1:]
with open(os.environ["FAKE_ORCA_LOG"], "a") as fh:
    fh.write(json.dumps(args) + "\n")
sample = json.load(open(os.environ["FAKE_ORCA_SAMPLE"]))["result"]["issues"]
def ok(result):
    print(json.dumps({"id": "x", "ok": True, "result": result})); sys.exit(0)
def fail(code, msg):
    print(json.dumps({"id": "x", "ok": False, "error": {"code": code, "message": msg}})); sys.exit(1)
def val(flag):
    return args[args.index(flag) + 1] if flag in args else None
cmd = args[1] if args[0] == "linear" else None
rest = args[2:]
if cmd == "list-issues" and "--updated-at" in args:
    ok({"issues": [dict(sample[1], identifier="9X-4"), dict(sample[0], identifier="9X-5"),
                   dict(sample[0], identifier="94S-1"), dict(sample[0], identifier="ENG-7")],
        "meta": {"hasMore": False}})
if cmd == "list-issues":
    newest = sorted(sample, key=lambda i: i["createdAt"], reverse=True)
    if val("--cursor") == "c1":
        ok({"issues": newest[2:], "truncated": False, "meta": {"hasMore": False}})
    ok({"issues": newest[:2], "truncated": True, "meta": {"hasMore": True, "nextCursor": "c1"}})
if cmd == "issue":
    ident = rest[0]
    if not re.match(r"^[A-Za-z][A-Za-z0-9_]*-\d+$", ident) or ident == "ENG-7":
        fail("linear_issue_required", "Pass a Linear issue identifier or issue URL.")
    issue = dict(sample[0], identifier=ident)
    if os.environ.get("FAKE_ORCA_STATE"):
        name, kind = os.environ["FAKE_ORCA_STATE"].split(":")
        issue["state"] = {"name": name, "type": kind}
    ok({"issue": issue})
if cmd == "search":
    if rest[0] == "94S-1":
        ok({"issues": [{"identifier": "94S-1", "title": "t", "team": {"key": "94S"},
                        "updatedAt": "2026-09-21T00:00:00.000Z", "state": sample[0]["state"]}]})
    if rest[0] == "ENG-7":
        ok({"issues": [{"identifier": "ENG-7", "title": "t", "team": {"key": "ENG"},
                        "updatedAt": "2026-09-21T00:00:00.000Z", "state": sample[0]["state"]}]})
    ok({"issues": [{"identifier": "9X-5", "title": "t", "team": {"key": "9X"},
                    "updatedAt": "2026-09-21T00:00:00.000Z", "state": sample[0]["state"]}]})
if cmd == "project":
    ok({"projects": [{"id": "p1", "name": "demo", "teams": [{"key": "ENG", "id": "t1"}]}]})
if cmd == "create":
    ok({"issue": {"identifier": os.environ.get("FAKE_ORCA_NEW_ID", "ENG-99"), "title": val("--title"),
                  "url": "https://linear.app/acme/issue/ENG-99", "state": sample[1]["state"]}})
if cmd == "team":
    ok({"states": [
        {"name": "Backlog", "type": "backlog", "position": 0},
        {"name": "Todo", "type": "unstarted", "position": 1},
        {"name": "In Review", "type": "started", "position": 1002},
        {"name": "In Progress", "type": "started", "position": 2},
        {"name": "Done", "type": "completed", "position": 3},
        {"name": "Canceled", "type": "canceled", "position": 4},
        {"name": "Duplicate", "type": "duplicate", "position": 5}]})
if cmd in ("label", "comment", "status", "relation"):
    ok({"issue": {"identifier": rest[1]}})
fail("unknown", "fake orca: unhandled " + " ".join(args))
'''


class Env:
    """A throwaway HOME with a fake orca first on PATH."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(os.path.join(self.home, ".claude"))
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        orca = os.path.join(bindir, "orca")
        with open(orca, "w") as fh:
            fh.write(FAKE_ORCA.replace("#!/usr/bin/env python3", "#!" + sys.executable, 1))
        os.chmod(orca, 0o755)
        self.log = os.path.join(self.tmp.name, "orca.log")
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("TRACKER_FIXTURES", "JIRA_EMAIL", "JIRA_API_TOKEN")}
        self.env.update(HOME=self.home, PATH=bindir + os.pathsep + os.environ.get("PATH", ""),
                        FAKE_ORCA_LOG=self.log, FAKE_ORCA_SAMPLE=LINEAR_SAMPLE)

    def file(self, name, content):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content if isinstance(content, str) else json.dumps(content))
        return path

    def config(self, data):
        with open(os.path.join(self.home, ".claude", "agent-skills.json"), "w") as fh:
            json.dump(data, fh)

    def run(self, *argv, **extra_env):
        env = dict(self.env, **extra_env)
        proc = subprocess.run([sys.executable, TRACKER, *argv], capture_output=True, text=True, env=env)
        out = json.loads(proc.stdout) if proc.returncode == 0 else None
        return proc, out

    def orca_calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as fh:
            return [json.loads(line) for line in fh]

    def close(self):
        self.tmp.cleanup()


# ---------------------------------------------------------------- fake Jira

JIRA_EMAIL, JIRA_TOKEN = "bot@example.com", "s3cr3t-token-value"


def jira_issue(key, created, status, category, resolution=None, resolved=None, **extra):
    fields = {"summary": f"Summary {key}", "created": created, "updated": created,
              "status": {"name": status, "statusCategory": {"key": category}},
              "resolution": {"name": resolution} if resolution else None,
              "resolutiondate": resolved, "labels": extra.get("labels", []),
              "parent": {"key": extra["parent"]} if extra.get("parent") else None,
              "assignee": {"displayName": "Bob"}, "priority": {"name": "High"},
              "description": {"type": "doc", "version": 1, "content": [
                  {"type": "paragraph", "content": [{"type": "text", "text": "Line one"},
                                                    {"type": "hardBreak"},
                                                    {"type": "text", "text": "line two"}]},
                  {"type": "heading", "content": [{"type": "text", "text": "Heading"}]}]}}
    return {"key": key, "fields": fields}


JIRA_ISSUES = [
    jira_issue("ABC-1", "2026-09-01T10:00:00.000+0900", "Backlog", "new"),
    jira_issue("ABC-2", "2026-09-02T10:00:00.000+0000", "To Do", "new"),
    jira_issue("ABC-3", "2026-09-03T10:00:00.000+0000", "In Progress", "indeterminate", parent="ABC-1"),
    jira_issue("ABC-4", "2026-09-04T10:00:00.000+0000", "Done", "done", "Done",
               "2026-09-05T12:30:00.000+0000", labels=["follow-up"]),
    jira_issue("ABC-5", "2026-09-05T10:00:00.000+0000", "Done", "done", "Won't Do",
               "2026-09-06T08:00:00.000+0000"),
]


class FakeJira:
    def __init__(self, legacy_only=False):
        self.requests = []
        self.legacy_only = legacy_only
        self.transitions = [
            {"id": "11", "name": "Start", "to": {"name": "In Progress", "statusCategory": {"key": "indeterminate"}}},
            {"id": "21", "name": "Won't do", "to": {"name": "Closed", "statusCategory": {"key": "done"}}},
            {"id": "31", "name": "Resolve", "to": {"name": "Done", "statusCategory": {"key": "done"}}},
        ]
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _reply(self, code, body=None):
                data = json.dumps(body).encode() if body is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                fake.requests.append((self.command, self.path, body))
                want = "Basic " + base64.b64encode(f"{JIRA_EMAIL}:{JIRA_TOKEN}".encode()).decode()
                if self.headers.get("Authorization") != want:
                    return self._reply(401, {"errorMessages": ["unauthorized"]})
                path = self.path.split("?")[0]
                m, p = self.command, path
                if m == "POST" and p == "/rest/api/3/search/jql":
                    if fake.legacy_only:
                        return self._reply(404, {"errorMessages": ["not found"]})
                    ordered = JIRA_ISSUES[::-1] if "DESC" in body["jql"] else JIRA_ISSUES
                    start = int(body.get("nextPageToken") or 0)
                    size = min(2, body["maxResults"])
                    page = ordered[start:start + size]
                    nxt = start + size
                    resp = {"issues": page, "isLast": nxt >= len(ordered)}
                    if nxt < len(ordered):
                        resp["nextPageToken"] = str(nxt)
                    return self._reply(200, resp)
                if m == "POST" and p == "/rest/api/3/search":
                    start = body["startAt"]
                    return self._reply(200, {"issues": JIRA_ISSUES[start:start + 2], "total": len(JIRA_ISSUES)})
                if m == "POST" and p == "/rest/api/3/issue":
                    return self._reply(201, {"id": "1009", "key": "ABC-9"})
                if m == "POST" and p == "/rest/api/3/issueLink":
                    return self._reply(201)
                if p.endswith("/transitions"):
                    if m == "GET":
                        return self._reply(200, {"transitions": fake.transitions})
                    return self._reply(204)
                if m == "POST" and p.endswith("/comment"):
                    return self._reply(201, {"id": "c1"})
                if p.startswith("/rest/api/3/issue/"):
                    key = p.rsplit("/", 1)[1]
                    if m == "PUT":
                        return self._reply(204)
                    for issue in JIRA_ISSUES + [jira_issue("ABC-9", "2026-09-09T00:00:00.000+0000", "To Do", "new")]:
                        if issue["key"] == key:
                            return self._reply(200, issue)
                    return self._reply(404, {"errorMessages": ["Issue does not exist"]})
                return self._reply(404, {"errorMessages": [f"no route {m} {p}"]})

            do_GET = do_POST = do_PUT = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


# ---------------------------------------------------------------- tests

class NormalizeLinear(unittest.TestCase):
    def test_sample_from_real_orca_output(self):
        with open(LINEAR_SAMPLE) as fh:
            raw = json.load(fh)["result"]["issues"]
        issues = {i["id"]: i for i in map(tracker.normalize_linear, raw)}
        done = issues["ENG-10"]
        self.assertEqual(set(done), set(tracker.issue_template()))
        self.assertEqual(done["state_type"], "completed")
        self.assertEqual(done["created_at"], "2026-09-21T08:18:45Z")
        self.assertEqual(done["completed_at"], done["updated_at"])
        self.assertTrue(done["closed_approx"])
        self.assertEqual(done["labels"], ["Spike"])
        self.assertEqual(done["assignee"], "alice")
        self.assertIsNone(done["parent"])
        backlog = issues["ENG-11"]
        self.assertEqual(backlog["state_type"], "backlog")
        self.assertIsNone(backlog["completed_at"])
        self.assertIsNone(backlog["canceled_at"])

    def test_duplicate_and_explicit_fields(self):
        issue = tracker.normalize_linear({
            "identifier": "ENG-1", "state": {"name": "Duplicate", "type": "duplicate"},
            "updatedAt": "2026-01-02T00:00:00.000Z", "canceledAt": "2026-01-01T00:00:00Z",
            "parent": {"identifier": "ENG-0"}, "labels": {"nodes": [{"name": "follow-up"}]}})
        self.assertEqual(issue["state_type"], "canceled")
        self.assertEqual(issue["canceled_at"], "2026-01-01T00:00:00Z")
        self.assertEqual(issue["parent"], "ENG-0")
        self.assertEqual(issue["labels"], ["follow-up"])

    def test_iso_z(self):
        self.assertEqual(tracker.iso_z("2026-09-01T10:00:00.123+0900"), "2026-09-01T01:00:00Z")
        self.assertEqual(tracker.iso_z("2026-09-01T10:00:00Z"), "2026-09-01T10:00:00Z")
        self.assertIsNone(tracker.iso_z(None))


class LinearCli(unittest.TestCase):
    def setUp(self):
        self.env = Env()

    def tearDown(self):
        self.env.close()

    def test_list_pages_with_filters_repeated(self):
        proc, out = self.env.run("list", "--project", "demo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(out), 3)
        created = [i["created_at"] for i in out]
        self.assertEqual(created, sorted(created))
        calls = [c for c in self.env.orca_calls() if c[1] == "list-issues"]
        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertIn("--include-archived", call)
            self.assertEqual(call[call.index("--project") + 1], "demo")
        self.assertIn("--cursor", calls[1])

    def test_children(self):
        proc, out = self.env.run("children", "94S-110")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        call = self.env.orca_calls()[0]
        self.assertEqual(call[call.index("--parent-id") + 1], "94S-110")  # identifiers `issue` rejects work here
        self.assertNotIn("--project", call)
        self.env.run("children", "--project", "demo")
        call = self.env.orca_calls()[-1]
        self.assertEqual((call[call.index("--parent-id") + 1], call[call.index("--project") + 1]), ("null", "demo"))
        proc, _ = self.env.run("children")
        self.assertEqual(proc.returncode, 1)

    def test_list_since_and_limit(self):
        proc, out = self.env.run("list", "--project", "demo", "--since", "2026-01-01T00:00:00Z", "--limit", "2")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(out), 2)
        call = self.env.orca_calls()[0]
        self.assertEqual(call[call.index("--created-at") + 1], "2026-01-01T00:00:00Z")
        self.assertEqual(call[call.index("--limit") + 1], "2")

    def test_get_and_digit_team_fallback(self):
        proc, out = self.env.run("get", "ENG-10")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["id"], "ENG-10")
        proc, out = self.env.run("get", "9X-5")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((out["id"], out["labels"], out["state_type"]), ("9X-5", ["Spike"], "completed"))
        calls = self.env.orca_calls()
        self.assertEqual([c[1] for c in calls], ["issue", "search", "list-issues"])
        self.assertEqual(calls[2][calls[2].index("--team") + 1], "9X")
        proc, out = self.env.run("get", "94S-1")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((out["id"], out["created_at"]), ("94S-1", "2026-09-21T08:18:45Z"))
        # A letter-led id that Orca still answers with linear_issue_required also falls back.
        proc, out = self.env.run("get", "ENG-7")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["id"], "ENG-7")
        self.assertEqual([c[1] for c in self.env.orca_calls()[-3:]], ["issue", "search", "list-issues"])
        proc, _ = self.env.run("get", "9X-6")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not found", proc.stderr)

    def test_create_label_comment_transition(self):
        body = self.env.file("body.md", "파생: ENG-10 · 원인: 누락\n\ndetails")
        proc, out = self.env.run("create", "--project", "demo", "--title", "Follow-up", "--body-file", body,
                                 "--label", "follow-up", "--parent", "ENG-10", "--related", "ENG-10")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["id"], "ENG-99")
        calls = self.env.orca_calls()
        create = next(c for c in calls if c[1] == "create")
        for flag, value in (("--team", "ENG"), ("--label", "follow-up"), ("--parent", "ENG-10"),
                            ("--body-file", body), ("--project", "demo")):
            self.assertEqual(create[create.index(flag) + 1], value)
        relation = next(c for c in calls if c[1] == "relation")
        self.assertEqual(relation[2:8], ["add", "ENG-99", "--related", "ENG-10", "--type", "related"])

        proc, out = self.env.run("label", "ENG-10", "--add", "follow-up", "--add", "bug")
        self.assertEqual(out, {"ok": True, "op": "label", "id": "ENG-10", "added": ["follow-up", "bug"]})
        self.assertEqual(self.env.orca_calls()[-1][:8],
                         ["linear", "label", "add", "ENG-10", "--label", "follow-up", "--label", "bug"])

        proc, out = self.env.run("comment", "ENG-10", "--body-file", body)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.env.orca_calls()[-1][:5], ["linear", "comment", "add", "ENG-10", "--body-file"])

        for target, name in (("started", "In Progress"), ("review", "In Review"), ("completed", "Done"),
                             ("canceled", "Canceled")):
            proc, out = self.env.run("transition", "ENG-10", "--to", target, FAKE_ORCA_STATE="Todo:unstarted")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(out["state"], name)
            self.assertEqual(self.env.orca_calls()[-1][:6], ["linear", "status", "set", "ENG-10", "--to", name])

    def test_transition_never_moves_back(self):
        for current, target, moves_to in (("In Review:started", "started", None),
                                          ("In Progress:started", "started", None),
                                          ("In Progress:started", "review", "In Review"),
                                          ("In Review:started", "review", None),
                                          ("In Review:started", "completed", "Done"),
                                          ("Done:completed", "started", None),
                                          ("Done:completed", "review", None),
                                          ("Canceled:canceled", "completed", None)):
            before = len(self.env.orca_calls())
            proc, out = self.env.run("transition", "ENG-10", "--to", target, FAKE_ORCA_STATE=current)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            sets = [c for c in self.env.orca_calls()[before:] if c[1] == "status"]
            if moves_to:
                self.assertEqual(sets[0][:6], ["linear", "status", "set", "ENG-10", "--to", moves_to])
            else:
                self.assertEqual((sets, out["state"], out.get("unchanged")), ([], current.split(":")[0], True),
                                 f"{current} --to {target}")

    def test_review_status_from_config(self):
        self.env.config({"tracker": {"linear": {"review_status": "Todo"}}})
        proc, out = self.env.run("transition", "ENG-10", "--to", "review", FAKE_ORCA_STATE="Backlog:backlog")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((out["state"], out["state_type"]), ("Todo", "unstarted"))
        self.assertEqual(self.env.orca_calls()[-1][:6], ["linear", "status", "set", "ENG-10", "--to", "Todo"])

        self.env.config({"tracker": {"linear": {"review_status": "Waiting"}}})
        before = len(self.env.orca_calls())
        proc, _ = self.env.run("transition", "ENG-10", "--to", "review", FAKE_ORCA_STATE="Todo:unstarted")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("review_status 'Waiting'", proc.stderr)
        self.assertFalse([c for c in self.env.orca_calls()[before:] if c[1] == "status"])

    def test_writes_refuse_ids_orca_cannot_parse(self):
        proc, _ = self.env.run("label", "9X-5", "--add", "bug")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("MCP", proc.stderr)
        self.assertEqual(self.env.orca_calls(), [])

    def test_create_relation_failure_still_reports_new_id(self):
        body = self.env.file("body.md", "x")
        proc, _ = self.env.run("create", "--project", "demo", "--title", "t", "--body-file", body,
                               "--related", "ENG-1", FAKE_ORCA_NEW_ID="9X-7")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["id"], "9X-7")
        self.assertIn("created 9X-7", proc.stderr)

    def test_missing_body_file(self):
        proc, _ = self.env.run("comment", "ENG-1", "--body-file", "/nonexistent/body.md")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("cannot read body file", proc.stderr)
        self.assertEqual(self.env.orca_calls(), [])


class JiraCli(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.jira = FakeJira()
        self.env.config({"tracker": {"adapter": "jira", "jira": {"base_url": self.jira.url}}})
        self.env.env.update(JIRA_EMAIL=JIRA_EMAIL, JIRA_API_TOKEN=JIRA_TOKEN)

    def tearDown(self):
        self.jira.close()
        self.env.close()

    def test_list_maps_states_and_pages(self):
        proc, out = self.env.run("list", "--project", "ABC")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        by = {i["id"]: i for i in out}
        self.assertEqual([i["id"] for i in out], ["ABC-1", "ABC-2", "ABC-3", "ABC-4", "ABC-5"])
        self.assertEqual(by["ABC-1"]["state_type"], "backlog")
        self.assertEqual(by["ABC-1"]["created_at"], "2026-09-01T01:00:00Z")
        self.assertEqual(by["ABC-2"]["state_type"], "unstarted")
        self.assertEqual(by["ABC-3"]["state_type"], "started")
        self.assertEqual(by["ABC-3"]["parent"], "ABC-1")
        self.assertEqual(by["ABC-4"]["state_type"], "completed")
        self.assertEqual(by["ABC-4"]["completed_at"], "2026-09-05T12:30:00Z")
        self.assertEqual(by["ABC-4"]["labels"], ["follow-up"])
        self.assertEqual(by["ABC-5"]["state_type"], "canceled")
        self.assertEqual(by["ABC-5"]["canceled_at"], "2026-09-06T08:00:00Z")
        self.assertIsNone(by["ABC-5"]["completed_at"])
        self.assertEqual(by["ABC-3"]["description"], "Line one\nline two\nHeading")
        self.assertEqual(by["ABC-3"]["url"], f"{self.jira.url}/browse/ABC-3")
        self.assertEqual(by["ABC-3"]["priority"], 2)
        searches = [r for r in self.jira.requests if r[1] == "/rest/api/3/search/jql"]
        self.assertEqual(len(searches), 3)
        self.assertEqual(searches[0][2]["jql"], 'project = "ABC" ORDER BY created ASC')
        self.assertEqual(searches[1][2]["nextPageToken"], "2")

    def test_children_jql(self):
        self.env.run("children", "ABC-1")
        self.env.run("children", "--project", "ABC")
        jqls = [r[2]["jql"] for r in self.jira.requests if r[1] == "/rest/api/3/search/jql"]
        self.assertEqual(jqls[0], 'parent = "ABC-1" ORDER BY created ASC')
        self.assertIn('project = "ABC" AND parent is EMPTY', jqls[-1])

    def test_list_since_limit_and_legacy_fallback(self):
        proc, out = self.env.run("list", "--project", "ABC", "--since", "2026-09-02T00:00:00Z", "--limit", "2")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([i["id"] for i in out], ["ABC-4", "ABC-5"])
        jql = self.jira.requests[0][2]["jql"]
        self.assertIn('created >= "2026-09-02 00:00"', jql)
        self.jira.legacy_only = True
        proc, out = self.env.run("list", "--project", "ABC")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(out), 5)
        self.assertTrue(any(r[1] == "/rest/api/3/search" for r in self.jira.requests))

    def test_writes(self):
        body = self.env.file("body.md", "파생: ABC-1 · 원인: 누락\n\nsecond para")
        proc, out = self.env.run("create", "--project", "ABC", "--title", "Follow-up", "--body-file", body,
                                 "--label", "follow-up", "--parent", "ABC-1", "--related", "ABC-1")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["id"], "ABC-9")
        create = next(r for r in self.jira.requests if r[:2] == ("POST", "/rest/api/3/issue"))[2]["fields"]
        self.assertEqual(create["project"], {"key": "ABC"})
        self.assertEqual(create["labels"], ["follow-up"])
        self.assertEqual(create["parent"], {"key": "ABC-1"})
        self.assertEqual(create["issuetype"], {"name": "Task"})
        self.assertEqual(len(create["description"]["content"]), 2)
        link = next(r for r in self.jira.requests if r[1] == "/rest/api/3/issueLink")[2]
        self.assertEqual(link, {"type": {"name": "Relates"}, "inwardIssue": {"key": "ABC-9"},
                                "outwardIssue": {"key": "ABC-1"}})

        proc, out = self.env.run("label", "ABC-2", "--add", "follow-up")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.jira.requests[-1], ("PUT", "/rest/api/3/issue/ABC-2",
                                                  {"update": {"labels": [{"add": "follow-up"}]}}))

        proc, out = self.env.run("comment", "ABC-2", "--body-file", body)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.jira.requests[-1][2]["body"]["type"], "doc")

        for target, tid in (("started", "11"), ("completed", "31"), ("canceled", "21")):
            proc, out = self.env.run("transition", "ABC-2", "--to", target)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(self.jira.requests[-1][2], {"transition": {"id": tid}})

        proc, out = self.env.run("transition", "ABC-3", "--to", "started")
        self.assertEqual((out["state"], out.get("unchanged")), ("In Progress", True))
        self.assertEqual(self.jira.requests[-1][0], "GET", "already started: nothing posted")
        self.jira.transitions.append(
            {"id": "41", "name": "Ask review", "to": {"name": "In Review", "statusCategory": {"key": "indeterminate"}}})
        proc, out = self.env.run("transition", "ABC-3", "--to", "review")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.jira.requests[-1][2], {"transition": {"id": "41"}})

        self.jira.transitions = self.jira.transitions[:1]
        proc, _ = self.env.run("transition", "ABC-2", "--to", "completed")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no single transition leads to 'completed'", proc.stderr)

    def test_review_status_from_config(self):
        self.env.config({"tracker": {"adapter": "jira",
                                     "jira": {"base_url": self.jira.url, "review_status": "Awaiting Review"}}})
        self.jira.transitions += [
            {"id": "41", "name": "Ask review", "to": {"name": "In Review", "statusCategory": {"key": "indeterminate"}}},
            {"id": "51", "name": "Hand over", "to": {"name": "Awaiting Review", "statusCategory": {"key": "new"}}}]
        proc, out = self.env.run("transition", "ABC-3", "--to", "review")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.jira.requests[-1][2], {"transition": {"id": "51"}})
        self.assertEqual((out["state"], out["state_type"]), ("Awaiting Review", "unstarted"))

        self.jira.transitions.pop()
        proc, _ = self.env.run("transition", "ABC-3", "--to", "review")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("review_status 'Awaiting Review'", proc.stderr)
        self.assertEqual(self.jira.requests[-1][0], "GET", "missing review_status: nothing posted")

    def test_bad_token_error_never_leaks_secret(self):
        proc, _ = self.env.run("get", "ABC-1", JIRA_API_TOKEN="wrong-token-zzz")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("HTTP 401", proc.stderr)
        for secret in ("wrong-token-zzz", JIRA_TOKEN):
            self.assertNotIn(secret, proc.stderr + proc.stdout)

    def test_missing_env_and_base_url(self):
        env = {k: v for k, v in self.env.env.items() if k != "JIRA_API_TOKEN"}
        proc = subprocess.run([sys.executable, TRACKER, "get", "ABC-1"], capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("JIRA_API_TOKEN", proc.stderr)
        self.env.config({"tracker": {"adapter": "jira"}})
        proc, _ = self.env.run("get", "ABC-1")
        self.assertIn("base_url is not set", proc.stderr)


class ConfigAndFixtures(unittest.TestCase):
    def setUp(self):
        self.env = Env()

    def tearDown(self):
        self.env.close()

    def test_defaults_without_config_file_use_linear(self):
        # Env's HOME has no agent-skills.json, so this exercises the built-in defaults.
        proc, out = self.env.run("list", "--project", "demo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.env.orca_calls())

    def test_precedence(self):
        self.env.config({"tracker": {"adapter": "jira", "jira": {"base_url": "http://127.0.0.1:9"}}})
        proc, _ = self.env.run("list", "--project", "demo")
        self.assertIn("JIRA_EMAIL", proc.stderr)
        proc, out = self.env.run("--adapter", "linear", "list", "--project", "demo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        explicit = self.env.file("explicit.json", {"tracker": {"adapter": "linear"}})
        proc, out = self.env.run("--config", explicit, "list", "--project", "demo")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc, _ = self.env.run("--config", "/nonexistent/agent-skills.json", "list", "--project", "demo")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("config file not found", proc.stderr)

    def test_merge_keeps_defaults(self):
        path = self.env.file("partial.json", {"tracker": {"jira": {"base_url": "https://x.atlassian.net"}}})
        cfg = tracker.load_config(path)
        self.assertEqual(cfg["tracker"]["adapter"], "linear")
        self.assertEqual(cfg["tracker"]["jira"]["token_env"], "JIRA_API_TOKEN")
        self.assertEqual(cfg["tracker"]["jira"]["base_url"], "https://x.atlassian.net")

    def test_fixture_mode(self):
        fixtures = os.path.join(self.env.tmp.name, "fx")
        os.makedirs(fixtures)
        issues = [dict(tracker.issue_template(), id=f"F-{n}", created_at=f"2026-09-0{n}T00:00:00Z")
                  for n in (3, 1, 2)]
        with open(os.path.join(fixtures, "issues.json"), "w") as fh:
            json.dump(issues, fh)
        proc, out = self.env.run("list", "--project", "any", TRACKER_FIXTURES=fixtures)
        self.assertEqual([i["id"] for i in out], ["F-1", "F-2", "F-3"])
        proc, out = self.env.run("list", "--project", "any", "--since", "2026-09-02T00:00:00Z", "--limit", "1",
                                 TRACKER_FIXTURES=fixtures)
        self.assertEqual([i["id"] for i in out], ["F-3"])
        proc, out = self.env.run("get", "F-2", TRACKER_FIXTURES=fixtures)
        self.assertEqual(out["id"], "F-2")
        proc, out = self.env.run("children", "--project", "any", TRACKER_FIXTURES=fixtures)
        self.assertEqual([i["id"] for i in out], ["F-1", "F-2", "F-3"])
        proc, _ = self.env.run("label", "F-2", "--add", "x", TRACKER_FIXTURES=fixtures)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("write operations are disabled", proc.stderr)
        self.assertEqual(self.env.orca_calls(), [])


class MarkdownCli(unittest.TestCase):
    """The markdown adapter: one file per ticket under <root>/<project>/, state in the frontmatter."""

    def setUp(self):
        self.env = Env()
        self.root = os.path.join(self.env.tmp.name, "vault")
        os.makedirs(os.path.join(self.root, "abc"))
        self.env.config({"tracker": {"adapter": "markdown", "markdown": {"root": self.root}}})
        self.body = self.env.file("body.md", "## Done when\n- [ ] it works\n")

    def tearDown(self):
        self.env.close()

    def ok(self, *argv):
        proc, out = self.env.run(*argv)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return out

    def fail(self, *argv):
        proc, _ = self.env.run(*argv)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        return proc.stderr

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def read(self, *parts):
        with open(self.path(*parts), encoding="utf-8") as fh:
            return fh.read()

    def write(self, rel, text):
        with open(self.path(rel), "w", encoding="utf-8") as fh:
            fh.write(text)

    def plan(self, nodes, *keys, fail=False):
        args = ["plan", "--project", "abc", "--file", self.env.file("plan.json", nodes)]
        for key in keys:
            args.extend(["--apply", key])
        return (self.fail if fail else self.ok)(*args)

    def export_plan(self):
        def node(key, level, title, **extra):
            return dict(key=key, level=level, title=title, type="Feature", goal="목록을 내려받는다",
                        outside="예약 발송", verify=["빈 목록 지원 — 확인: 빈 목록을 내려받아 머리글만 있는지 확인"], **extra)
        return [node("export", "epic", "목록 내보내기"),
                node("download", "story", "사용자가 표를 저장한다", parent="export"),
                node("csv", "task", "표 파일 생성", parent="download", steps=["빈 표 테스트 추가"]),
                node("save", "task", "저장 단추 연결", parent="download", depends_on=["csv"],
                     steps=["단추를 눌러 파일명 확인"])]

    def test_plan_preview_select_retry_and_checklist(self):
        nodes = self.export_plan()
        preview = self.plan(nodes)
        self.assertEqual(os.listdir(self.root), ["abc"])
        self.assertFalse(os.listdir(self.path("abc")))
        self.assertIn("완료 조건", preview[0]["body"])
        self.assertIn("빈 표 테스트 추가", preview[2]["body"])
        self.plan(nodes, "save", fail=True)
        self.assertFalse(os.listdir(self.path("abc")))
        self.plan(nodes, "export", "download", "csv")
        self.assertEqual(len(self.ok("list", "--project", "abc")), 3)
        saved = self.plan(nodes, "save")
        self.assertEqual(saved[-1]["id"], "ABC-4")
        self.assertEqual(self.ok("get", "ABC-4")["depends_on"], ["ABC-3"])
        self.assertEqual(self.ok("children", "ABC-1")[0]["level"], "story")
        self.assertEqual(self.ok("get", "ABC-3")["labels"], ["Feature"])
        self.assertEqual(self.ok("get", "ABC-3")["parent"], "ABC-2")
        self.ok("check", "ABC-3", "--step", "빈 표 테스트 추가")
        self.assertEqual(self.ok("get", "ABC-3")["steps"], [{"text": "빈 표 테스트 추가", "done": True}])
        self.assertEqual([n["action"] for n in self.plan(nodes, "all")], ["reuse"] * 4)
        self.assertEqual(len(self.ok("board")["tickets"]), 4)

    def test_plan_existing_detail_backlog_and_active_design(self):
        original = ('---\nid: ABC-1\nstate: backlog\ntitle: 상세 패널 열기\nlabels: ["Feature"]\n'
                    'related: ["[[ABC-9]]"]\ncustom: keep\n---\n\n# 상세 보기\n- [x] 기존 검증\n\n'
                    '## Comments\n### 이전 기록\n키보드 지원 요청\n')
        self.write("abc/ABC-1.md", original)
        plan = [dict(key="panel", id="ABC-1", level="task", steps=["Esc로 닫기 확인"])]
        self.assertEqual(self.plan(plan)[0]["state"], "backlog")
        self.assertEqual(self.read("abc", "ABC-1.md"), original)
        self.plan(plan, "panel")
        updated = self.read("abc", "ABC-1.md")
        self.assertEqual(updated.replace('plan_key: "panel"\nlevel: "task"\n', '').replace(
            '## 🧩 하위 작업\n- [ ] Esc로 닫기 확인\n\n', ''), original)
        self.plan(plan, "panel")
        self.assertEqual(self.read("abc", "ABC-1.md"), updated)
        self.write("abc/ABC-2.md", "---\nstate: started\ntitle: 보고서 내보내기\n---\n기존 계획\n")
        design = '---\nstate: completed\nparent: "[[ABC-2]]"\ntitle: 형식 결정\n---\n결정 기록\n'
        self.write("abc/ABC-3.md", design)
        nodes = [dict(key="export", level="epic", id="ABC-2"), *self.export_plan()[1:]]
        nodes[2]["depends_on"] = ["ABC-3"]
        self.plan(nodes, "all")
        self.assertEqual(self.read("abc", "ABC-3.md"), design)
        self.assertEqual(self.ok("get", "ABC-2")["state"], "started")
        self.assertEqual(self.ok("get", "ABC-5")["depends_on"], ["ABC-3"])
        self.assertEqual(len(self.ok("children", "ABC-2")), 2)
        self.plan([dict(key="design", id="ABC-3", level="task", parent="ABC-4")], "all", fail=True)
        self.assertEqual(self.read("abc", "ABC-3.md"), design)

    def test_plan_invalid_graph_duplicate_and_other_adapter(self):
        for edit in [dict(level="story"), dict(parent="ABC-8"), dict(depends_on=["save"]),
                     dict(steps=[]), dict(steps=["\n"]), dict(type="Task"), dict(key="save")]:
            nodes = self.export_plan()
            nodes[2].update(edit)
            self.plan(nodes, "all", fail=True)
            self.assertFalse(os.listdir(self.path("abc")))
        nodes = self.export_plan()
        self.plan(nodes, "all")
        nodes[2].update(key="file", title="표  파일 생성")
        self.assertIn("ABC-3", self.plan(nodes, "all", fail=True))
        self.write("abc/ABC-1.md", "---\nstate: started\ntitle: 이전\nparent: ABC-2\n---\n")
        self.plan([dict(key="old", id="ABC-1", level="epic")], "all", fail=True)
        self.assertIn("markdown", self.fail("--adapter", "linear", "plan", "--project", "abc", "--file", self.body))

    def test_plan_concurrent_apply_and_tracked_subtask(self):
        from concurrent.futures import ThreadPoolExecutor
        nodes = self.export_plan()
        nodes.append(dict(nodes[2], key="audit", level="subtask", title="양식 검수", parent="csv"))
        del nodes[-1]["steps"]
        path = self.env.file("batch.json", nodes)
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: self.ok("plan", "--project", "abc", "--file", path,
                                                      "--apply", "all"), range(3)))
        self.assertEqual([r[-1]["id"] for r in results], ["ABC-5"] * 3)
        self.assertEqual(self.ok("children", "ABC-3")[0]["level"], "subtask")
        self.assertEqual(len(self.ok("board")["tickets"]), 5)

    def test_plan_resume_partial_failure_and_outline(self):
        import hierarchy
        adapter = tracker.MarkdownAdapter({"root": self.root})
        nodes = self.export_plan()
        publish = adapter.publish
        def interrupted(project, row):
            if row["key"] == "csv":
                raise OSError("out of space")
            return publish(project, row)
        with mock.patch.object(adapter, "publish", interrupted), self.assertRaises(OSError):
            hierarchy.plan(adapter, "abc", nodes, ["all"])
        self.assertEqual(len(adapter.list("abc")), 2)
        self.plan(nodes, "all")
        self.ok("comment", "ABC-3", "--body-file", self.env.file("feedback", "다시 확인"))
        rows = self.ok("outline", "ABC-1")
        self.assertEqual([r["id"] for r in rows if r["ready"]], ["ABC-3"])
        self.assertIn("다시 확인", rows[2]["comments"])
        self.assertEqual(rows[0]["progress"], {"done": 0, "total": 2})
        self.ok("transition", "ABC-3", "--to", "completed")
        board = self.ok("board")["tickets"]
        self.assertEqual(board[0]["progress"], {"done": 1, "total": 2})
        self.assertTrue(board[3]["ready"])
        self.assertNotIn("comments", board[2])
        self.assertNotIn("description", board[2])
        nodes[2]["goal"] = "다른 작업"
        self.plan(nodes, "all", fail=True)

    def test_plan_follows_orchestrator_example(self):
        from pathlib import Path
        skills = Path(HERE).parents[1]
        orch = skills / "orchestrate"
        for path in (orch / "SKILL.md", orch / "references/top-level.md"):
            self.assertIn("breakdown.md", path.read_text())
        doc = (orch / "references/breakdown.md").read_text()
        nodes = json.loads(doc.split("```json\n")[1].split("```")[0])
        self.plan(nodes[:1], "all", fail=True)
        self.plan(nodes, "all")
        tree = self.ok("outline", "ABC-1")
        self.assertEqual([t["level"] for t in tree[:3]], ["epic", "story", "task"])
        self.assertTrue(tree[2]["steps"])

    def test_plan_legacy_safety_and_predicate(self):
        nodes = self.export_plan()
        self.assertIn("- [ ] 1. ", self.plan(nodes)[0]["body"])
        self.assertIn(" — 확인: ", self.plan(nodes)[0]["body"])
        self.write("abc/ABC-1.md", "---\nstate: started\ntitle: 내보내기\n---\n기존 기록")
        self.write("abc/ABC-2.md", "---\nstate: completed\ntitle: 표 파일 생성\nparent: ABC-1\n---\n")
        nodes[0] = dict(key="export", id="ABC-1", level="epic")
        self.assertIn("ABC-2", self.plan(nodes, "all", fail=True))
        nodes[2].update(title="파일 형식 변환", depends_on=["export"])
        self.plan(nodes, "all", fail=True)
        nodes[2].update(depends_on=["ABC-2"])
        self.plan(nodes, "download", fail=True)
        self.assertEqual(self.ok("get", "ABC-1")["level"], None)
        self.assertEqual(len(self.ok("list", "--project", "abc")), 2)

    def test_plan_existing_custom_state_and_crlf(self):
        content = "---\r\ntitle: 상세 보기\r\nstate: 대기\r\n---\r\n설명\r\n## Comments\r\n기존 의견\r\n"
        path = self.path("abc", "ABC-1.md")
        with open(path, "wb") as fh:
            fh.write(content.encode())
        nodes = [dict(key="detail", id="ABC-1", level="task", steps=["패널 확인"])]
        self.plan(nodes, "all")
        self.plan(nodes, "all")
        with open(path, "rb") as fh:
            actual = fh.read().decode()
        self.assertEqual(actual.replace('plan_key: "detail"\r\nlevel: "task"\r\n', '').replace(
            '## 🧩 하위 작업\r\n- [ ] 패널 확인\r\n\r\n', ''), content)

    def test_plan_does_not_repair_or_duplicate_without_approval(self):
        nodes = self.export_plan()
        self.plan(nodes, "all")
        path = "abc/ABC-3.md"
        original = self.read(path).replace('state: "backlog"', 'state:')
        self.write(path, original)
        self.plan(nodes, "all")
        self.assertEqual(len(self.ok("board")["tickets"]), 4)
        edited = original.split("## 🧩 하위 작업")[0]
        self.write(path, edited)
        self.plan(nodes, "all", fail=True)
        self.assertEqual(self.read(path), edited)
        self.assertEqual(len(self.ok("board")["tickets"]), 4)

    def test_plan_reserves_annotation_key_and_fills_empty_properties(self):
        self.write("abc/ABC-1.md", "---\ntitle: 상세 보기\nstate: backlog\nlevel:\n---\n## 🧩 하위 작업\n\n## Comments\n의견")
        nodes = [dict(key="panel", id="ABC-1", level="task", steps=["닫기 확인"])]
        self.plan(nodes, "all")
        self.assertEqual(self.plan(nodes, "all")[0]["action"], "reuse")
        self.assertEqual(self.read("abc/ABC-1.md").count("## 🧩 하위 작업"), 1)
        row = self.ok("check", "ABC-1", "--step", "닫기 확인")
        self.assertEqual((row["level"], row["plan_key"]), ("task", "panel"))
        other = self.export_plan()[2]
        del other["parent"]
        other["key"] = "panel"
        self.plan([other], "all", fail=True)
        self.assertEqual(len(self.ok("board")["tickets"]), 1)

    def test_plan_completion_cycle_and_unusual_links(self):
        nodes = self.export_plan()
        nodes.append(dict(nodes[2], key="proof", title="검수", level="subtask", parent="csv", depends_on=["save"]))
        del nodes[-1]["steps"]
        self.plan(nodes, "all", fail=True)
        self.assertFalse(os.listdir(self.path("abc")))
        self.write("abc/ABC-1.md", "---\nstate: backlog\ntitle: 양식\n---\n")
        self.write("abc/ABC-2.md", '---\nstate: backlog\nparent: ["[[ABC-1]]"]\n---\n')
        self.write("abc/ABC-3.md", '---\nstate: backlog\nparent: ["ABC-1","ABC-2"]\n---\n')
        board = self.ok("board")
        self.assertEqual(board["tickets"][0]["children"], ["ABC-2"])
        self.assertEqual(len(board["skipped"]), 1)

    def test_plan_stale_approval_does_not_change_existing_work(self):
        nodes = self.export_plan()
        self.write("abc/ABC-1.md", "---\nstate: backlog\ntitle: 고객 내보내기\n---\n원문")
        nodes[0] = dict(key="export", id="ABC-1", level="epic")
        path = self.env.file("input.json", nodes)
        preview = self.env.file("preview.json", self.plan(nodes))
        args = ["plan", "--project", "abc", "--file", path, "--apply", "all", "--approved-preview", preview]
        self.ok("comment", "ABC-1", "--body-file", self.body)
        self.assertIn("preview changed", self.fail(*args))
        self.assertEqual(len(self.ok("board")["tickets"]), 1)
        self.assertIsNone(self.ok("get", "ABC-1")["level"])
        self.env.file("preview.json", self.plan(nodes))
        self.assertEqual(self.ok(*args)[-1]["id"], "ABC-4")

    def test_create_get_list_children(self):
        one = self.ok("create", "--project", "abc", "--title", "세션 만료", "--body-file", self.body, "--label", "auth")
        self.assertEqual((one["id"], one["state"], one["state_type"], one["labels"]), ("ABC-1", "backlog", "backlog", ["auth"]))
        self.assertEqual(one["description"], "## Done when\n- [ ] it works")
        self.assertTrue(one["url"].startswith("file://") and one["url"].endswith("/abc/ABC-1.md"))
        self.assertTrue(one["created_at"].endswith("Z"))
        two = self.ok("create", "--project", "abc", "--title", "child", "--body-file", self.body, "--parent", "ABC-1",
                      "--related", "ABC-9")
        self.assertEqual((two["id"], two["parent"]), ("ABC-2", "ABC-1"))
        self.assertIn('parent: "[[ABC-1]]"', self.read("abc", "ABC-2.md"))
        self.write("abc/index.md", "# not a ticket\n")
        # Only <FOLDER IN CAPITALS>-<n>.md is a ticket, the same set Board.base shows.
        for other in ("abc/notes-1.md", "abc/abc-4.md", "abc/ABC-x.md"):
            self.write(other, "---\nid: x\ntitle: t\nstate: todo\n---\n")
        self.assertEqual([i["id"] for i in self.ok("list", "--project", "abc")], ["ABC-1", "ABC-2"])
        self.assertEqual([i["id"] for i in self.ok("list", "--project", "abc", "--limit", "1")], ["ABC-2"])
        self.assertEqual([i["id"] for i in self.ok("children", "ABC-1")], ["ABC-2"])
        self.assertEqual([i["id"] for i in self.ok("children", "--project", "abc")], ["ABC-1"])
        self.assertEqual(self.ok("get", "ABC-2")["title"], "child")
        # A new project is a new folder; numbering continues after the highest file, gaps included.
        os.remove(self.path("abc", "ABC-1.md"))
        self.assertEqual(self.ok("create", "--project", "abc", "--title", "t", "--body-file", self.body)["id"], "ABC-3")
        self.assertEqual(self.ok("create", "--project", "acme", "--title", "t", "--body-file", self.body)["id"],
                         "ACME-1")

    def test_transition_label_comment(self):
        self.ok("create", "--project", "abc", "--title", "t", "--body-file", self.body)
        self.assertEqual(self.ok("transition", "ABC-1", "--to", "started")["state"], "started")
        self.assertEqual(self.ok("transition", "ABC-1", "--to", "review")["state_type"], "started")
        self.assertTrue(self.ok("transition", "ABC-1", "--to", "started")["unchanged"])
        done = self.ok("transition", "ABC-1", "--to", "completed")
        self.assertEqual(done["state"], "completed")
        self.assertTrue(self.ok("transition", "ABC-1", "--to", "canceled")["unchanged"])
        got = self.ok("get", "ABC-1")
        self.assertTrue(got["completed_at"] and not got["canceled_at"])
        self.ok("label", "ABC-1", "--add", "a", "--add", "b")
        self.ok("label", "ABC-1", "--add", "a")
        self.assertEqual(self.ok("get", "ABC-1")["labels"], ["a", "b"])
        note = self.env.file("note.md", "PR opened: acme/app#1\n")
        self.ok("comment", "ABC-1", "--body-file", note)
        self.ok("comment", "ABC-1", "--body-file", note)
        text = self.read("abc", "ABC-1.md")
        self.assertEqual(text.count("## Comments"), 1)
        self.assertEqual(text.count("PR opened: acme/app#1"), 2)
        self.assertEqual(self.ok("get", "ABC-1")["description"], "## Done when\n- [ ] it works")

    def test_reads_what_obsidian_writes_and_keeps_unknown_keys(self):
        self.write("abc/ABC-7.md", "---\nid: ABC-7\ntitle: 'It''s edited'\nstate: todo\nlabels:\n  - ui\n  - \"two words\"\n"
                   "parent: \"[[ABC-1]]\"\npriority: 2\ncreated_at: 2026-11-03T10:00:00Z\ncover: pic.png\n"
                   "tags: []\ndue date: 2026-11-10\n담당: 나\n---\nbody\n")
        got = self.ok("get", "ABC-7")
        self.assertEqual((got["title"], got["state_type"], got["labels"], got["parent"], got["priority"]),
                         ("It's edited", "unstarted", ["ui", "two words"], "ABC-1", 2))
        self.ok("transition", "ABC-7", "--to", "started")
        text = self.read("abc", "ABC-7.md")
        self.assertIn('cover: "pic.png"', text)
        self.assertIn("tags: []", text)
        self.assertIn('due date: "2026-11-10"', text)
        self.assertIn('담당: "나"', text)
        self.assertTrue(text.endswith("\nbody\n"))

    def test_scalar_types_empty_values_and_the_comments_heading(self):
        self.write("abc/ABC-1.md", "---\nid: ABC-1\ntitle: t\nstate: backlog\nparent:\nchecked: false\nestimate: 1.5\ntiny: 1e-07\ndue date:\n---\n"
                   "Write `## Comments` inline, keep it.\n### Comments\nstill description\n")
        self.assertEqual([i["id"] for i in self.ok("children", "--project", "abc")], ["ABC-1"])
        got = self.ok("get", "ABC-1")
        self.assertEqual(got["parent"], None)
        self.assertIn("still description", got["description"])
        note = self.env.file("note.md", "first\n")
        self.ok("comment", "ABC-1", "--body-file", note)
        text = self.read("abc", "ABC-1.md")
        self.assertIn("checked: false\n", text)
        self.assertIn("estimate: 1.5\n", text)
        self.assertIn("tiny: 1e-07\n", text)
        self.assertIn("due date:\n", text)
        self.assertEqual(text.count("\n## Comments\n"), 1)
        self.assertIn("still description", self.ok("get", "ABC-1")["description"])
        self.assertNotIn("first", self.ok("get", "ABC-1")["description"])

    def test_transition_decides_on_the_state_read_under_the_lock(self):
        self.ok("create", "--project", "abc", "--title", "t", "--body-file", self.body)
        adapter = tracker.MarkdownAdapter({"root": self.root})
        stale = adapter.get("ABC-1")  # backlog, read before another writer closed the ticket
        adapter.transition("ABC-1", "completed")
        adapter.get = lambda _id: stale
        self.assertTrue(adapter.transition("ABC-1", "started")["unchanged"])
        self.assertIn('state: "completed"', self.read("abc", "ABC-1.md"))

    def test_create_leaves_no_temp_file_and_refuses_a_shared_key(self):
        self.ok("create", "--project", "abc", "--title", "t", "--body-file", self.body)
        self.assertEqual(sorted(os.listdir(self.path("abc"))), ["ABC-1.md"])
        adapter = tracker.MarkdownAdapter({"root": self.root})
        for mask, mode in ((0o077, 0o600), (0o002, 0o664)):
            old = os.umask(mask)
            try:
                made = adapter.create("abc", "t", self.body)["id"]
            finally:
                os.umask(old)
            self.assertEqual(os.stat(self.path("abc", made + ".md")).st_mode & 0o777, mode)
        os.makedirs(self.path("ABC"), exist_ok=True)
        if len([p for p in os.listdir(self.root) if p.upper() == "ABC"]) < 2:
            # A case-insensitive disk: ABC is the abc folder, so it is the same project.
            self.assertEqual(self.ok("create", "--project", "ABC", "--title", "t", "--body-file", self.body)["id"], "ABC-4")
        # A case-sensitive disk holds abc and ABC as two folders; listdir stands in for one here.
        adapter, real = tracker.MarkdownAdapter({"root": self.root}), os.listdir
        with mock.patch.object(tracker.os, "listdir", lambda d: ["ABC", "abc"] if d == self.root else real(d)):
            for call in (lambda: adapter.get("ABC-1"), lambda: adapter._key_dir("ABC", "ABC")):
                with self.assertRaisesRegex(tracker.TrackerError, "abc share the key ABC"):
                    call()

    def test_link_opens_the_ticket_in_obsidian_when_configured(self):
        self.ok("create", "--project", "abc", "--title", "t", "--body-file", self.body)
        self.env.config({"tracker": {"adapter": "markdown", "markdown": {"root": self.root, "link": "obsidian"}}})
        url = self.ok("get", "ABC-1")["url"]
        self.assertTrue(url.startswith("obsidian://open?path="), url)
        self.assertTrue(url.endswith("%2Fabc%2FABC-1.md"), url)
        self.env.config({"tracker": {"adapter": "markdown", "markdown": {"root": self.root, "link": "web"}}})
        self.assertIn("tracker.markdown.link", self.fail("get", "ABC-1"))

    def test_projects_lists_folders_and_the_board(self):
        self.ok("create", "--project", "acme", "--title", "t", "--body-file", self.body)
        os.makedirs(self.path(".obsidian"))
        os.makedirs(self.path("bad name"))
        out = self.ok("projects")
        self.assertEqual(out, {"projects": [{"name": "abc", "key": "ABC"}, {"name": "acme", "key": "ACME"}], "board": None})
        self.write("Board.base", "views: []\n")
        self.assertTrue(self.ok("projects")["board"].endswith("/Board.base"))
        self.env.config({"tracker": {"adapter": "linear"}})
        self.assertIn("projects", self.fail("projects"))

    def test_detail_keeps_comment_examples_in_the_description(self):
        prose = "~~~~md\n## Comments\n~~~\n## Comments\n~~~~\n```\n## Comments\n```\nNotes\n"
        prose += "- ```md\n  example\n  ```\n1. ~~~\n   example\n   ~~~\n10. ```\n    example\n    ```\n"
        self.write("abc/ABC-1.md", "---\nstate: started\n---\n" + prose)
        self.assertEqual(self.ok("detail", "ABC-1"), dict(id="ABC-1", description=prose, comments=""))
        self.ok("comment", "ABC-1", "--body-file", self.body)
        detail = self.ok("detail", "ABC-1")
        self.assertEqual(detail["description"], prose + "\n")
        self.assertIn("it works", detail["comments"])
        self.assertEqual(self.ok("outline", "ABC-1")[0]["comments"], detail["comments"])
        self.assertEqual(self.ok("get", "ABC-1")["description"], prose.strip())

    def test_detail_reads_only_one_board_ticket(self):
        prose = "## Notes\n- [x] one\n- [ ] two\n\n"
        comments = "\n### First\n\nhello\n\n### Last\n\n끝\n"
        text = "---\nstate: blocked\n---\n" + prose + "## Comments" + comments
        self.write("abc/ABC-1.md", text)
        self.write("abc/ABC-2.md", "---\nstate:\n---\nsecond\n")
        self.write("abc/ABC-3.md", "---\ntitle: no state\n---\nprivate\n")
        self.write("abc/abc-4.md", text)
        self.write("abc/ABC-5.md", "---\nparent: [1,2]\nstate: todo\n---\n")
        self.write("abc/notes.md", text)
        board = json.dumps(self.ok("board"))
        for word in ("description", "comments", "Notes", "hello", "second"):
            self.assertNotIn(word, board)
        self.assertEqual(self.ok("detail", "ABC-1"), dict(id="ABC-1", description=prose, comments=comments))
        self.assertEqual(self.ok("detail", "ABC-2"), dict(id="ABC-2", description="second\n", comments=""))
        self.assertEqual(self.read("abc/ABC-1.md"), text)
        os.unlink(self.path("abc/ABC-1.md"))
        os.symlink("notes.md", self.path("abc/ABC-6.md"))
        os.symlink(self.path("abc"), self.path("xyz"))
        self.write("abc/XYZ-1.md", text)
        for name in ("ABC-1", "ABC-3", "ABC-4", "ABC-5", "ABC-6", "XYZ-1", "../abc/ABC-2", "notes.md", "ABC-2\n"):
            self.fail("detail", name)
        self.env.config({"tracker": {"adapter": "linear"}})
        self.assertIn("markdown", self.fail("detail", "ABC-2"))

    def test_board_lists_what_board_base_shows(self):
        for title in ("one", "two"):
            self.ok("create", "--project", "abc", "--title", title, "--body-file", self.body, "--label", "x")
        self.ok("create", "--project", "acme", "--title", "child", "--body-file", self.body, "--parent", "ABC-1")
        self.write("abc/ABC-10.md", "---\ntitle: ten\nstate: blocked\n---\n")  # a state this adapter does not know
        self.write("abc/ABC-3.md", "---\ntitle: no state\n---\n")  # Board.base: file.hasProperty("state")
        self.write("abc/ABC-7.md", "---\ntitle: empty state\nstate:\n---\n")  # has the property, with no value
        self.write("abc/ABC-4.md", "no frontmatter\n")
        for other in ("abc/notes-1.md", "abc/abc-5.md", "abc/ACME-6.md", "Board.base"):
            self.write(other, "---\ntitle: t\nstate: started\n---\n")
        out = self.ok("board")
        self.assertEqual([p["name"] for p in out["projects"]], ["abc", "acme"])
        self.assertTrue(out["board"].endswith("/Board.base"))
        # Board.base order: project folder, then the number (ABC-10 after ABC-2).
        self.assertEqual([(t["id"], t["project"], t["state"]) for t in out["tickets"]],
                         [("ABC-1", "abc", "backlog"), ("ABC-2", "abc", "backlog"), ("ABC-7", "abc", ""), ("ABC-10", "abc", "blocked"),
                          ("ACME-1", "acme", "backlog")])
        one, child = out["tickets"][0], out["tickets"][4]
        self.assertEqual((one["title"], one["labels"], one["parent"]), ("one", ["x"], None))
        self.assertTrue(one["updated_at"].endswith("Z") and one["url"].endswith("/abc/ABC-1.md"), one)
        self.assertEqual(child["parent"], "ABC-1")
        self.assertEqual([s["file"] for s in out["skipped"]], [os.path.join("abc", "ABC-4.md")])
        self.env.config({"tracker": {"adapter": "linear"}})
        self.assertIn("only the markdown adapter", self.fail("board"))

    def test_set_state_moves_any_way_only_from_the_state_seen(self):
        self.ok("create", "--project", "abc", "--title", "t", "--body-file", self.body, "--label", "x")
        self.ok("transition", "ABC-1", "--to", "completed")
        before = self.read("abc", "ABC-1.md")
        # The board's move: back out of a closed state too, unlike transition.
        out = self.ok("set-state", "ABC-1", "--from", "completed", "--to", "backlog")
        self.assertEqual(out, {"ok": True, "op": "set-state", "id": "ABC-1", "from": "completed", "state": "backlog"})
        after = self.read("abc", "ABC-1.md")
        changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
        # updated_at too, unless both writes fell in the same second
        self.assertIn([b.split(":")[0] for _, b in changed], (["state", "updated_at"], ["state"]), changed)
        self.assertIn('state: "backlog"', after)
        # Someone moved it meanwhile: refused, the file untouched, the message names what it is now.
        err = self.fail("set-state", "ABC-1", "--from", "completed", "--to", "started")
        self.assertIn("backlog", err)
        self.assertEqual(self.read("abc", "ABC-1.md"), after)
        # A state this adapter does not know, in and out (the board shows such columns).
        self.ok("set-state", "ABC-1", "--from", "backlog", "--to", "blocked")
        self.ok("set-state", "ABC-1", "--from", "blocked", "--to", "started")
        self.assertIn('state: "started"', self.read("abc", "ABC-1.md"))
        self.ok("set-state", "ABC-1", "--from", "started", "--to", "In Progress")  # a state Obsidian users type
        self.assertIn('state: "In Progress"', self.read("abc", "ABC-1.md"))
        self.ok("set-state", "ABC-1", "--from", "In Progress", "--to", "started")
        self.assertIn("bad", self.fail("set-state", "ABC-1", "--from", "started", "--to", "bad\nstate"))
        self.assertIn("state", self.fail("set-state", "ABC-1", "--from", "started", "--to", " started"))
        self.assertIn("ABC-9", self.fail("set-state", "ABC-9", "--from", "started", "--to", "backlog"))
        self.env.config({"tracker": {"adapter": "linear"}})
        self.assertIn("only the markdown adapter", self.fail("set-state", "ABC-1", "--from", "started", "--to", "backlog"))

    def test_errors_name_the_problem(self):
        self.assertIn("../x", self.fail("create", "--project", "../x", "--title", "t", "--body-file", self.body))
        self.assertIn("../ABC-1", self.fail("get", "../ABC-1"))
        self.assertIn("project folder not found", self.fail("list", "--project", "nope"))
        self.assertIn("ABC-5", self.fail("get", "ABC-5"))
        self.write("abc/ABC-1.md", "no frontmatter\n")
        self.assertIn("ABC-1.md", self.fail("list", "--project", "abc"))
        self.write("abc/ABC-1.md", "---\nid: ABC-1\ntitle: t\nstate: doing\n---\n")
        err = self.fail("get", "ABC-1")
        self.assertIn("ABC-1.md", err)
        self.assertIn("doing", err)
        self.env.config({"tracker": {"adapter": "markdown"}})
        self.assertIn("tracker.markdown.root", self.fail("list", "--project", "abc"))


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=0, stream=sys.stderr).run(suite)
    if not result.wasSuccessful():
        sys.exit(1)
    print(f"test_tracker: all {result.testsRun} tests passed")
