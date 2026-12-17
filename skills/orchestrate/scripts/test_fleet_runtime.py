"""Runtime alerts use native receipts and current owners, never a quota guess."""
import datetime as dt
import json
import pathlib
import shutil
import subprocess
import os
import tempfile
import unittest
from unittest import mock

import fleet


class RuntimeAlerts(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 1, 2, 12, tzinfo=dt.timezone.utc)
        self.old = fleet.iso(self.now - dt.timedelta(minutes=3))
        self.term = {"handle": "term_worker", "pane": "tab:pane", "connected": True, "writable": True}
        self.session = {"id": "wt_worker", "name": "Worker", "dispatch": "ctx_current", "dispatch_live": True,
                        "terminal": "term_worker", "terminals": [self.term],
                        "agents": [{"pane": "tab:pane", "state": "done"}], "last_activity": self.old}
        self.sessions = {self.session["id"]: self.session}
        self.worker = {"dispatchId": "ctx_current", "taskId": "task_current", "dispatchStatus": "dispatched",
                       "agentTerminalHandle": "term_worker", "projection": {"attention": {"requiresAction": False}}}
        self.runs = {"runs": [], "workers": [self.worker], "tasks": [{"id": "task_current", "status": "dispatched"}]}
        self.message = {"id": "msg_queued", "type": "handoff", "to_handle": "dispatch:ctx_current",
                        "created_at": self.old, "read": 0, "delivered_at": None}
        self.fast = {"messages": [self.message], "terminals": [
            {**self.term, "lastOutputAt": self.now.timestamp() * 1000, "preview": "Ready for input"}]}
        self.observations = {}

    def alerts(self):
        return fleet.runtime_items(self.sessions, self.fast, self.runs, self.now, self.observations)

    def test_pending_delivery_groups_by_exact_recipient(self):
        self.fast["messages"].append({**self.message, "id": "msg_other"})
        alerts = self.alerts()
        self.assertEqual([(a["type"], a["session"], a["at"]) for a in alerts],
                         [("delivery_stalled", "wt_worker", self.old)])
        self.assertIn("2 unread messages", alerts[0]["detail"])
        self.assertIn("not confirmed", alerts[0]["detail"])
        self.assertEqual(self.fast["messages"][0]["read"], 0)  # collection never consumes mail

    def test_normal_work_and_receipts_are_not_delivery_failures(self):
        for field, value in (("read", 1), ("delivered_at", self.old),
                             ("created_at", fleet.iso(self.now - dt.timedelta(seconds=30))),
                             ("created_at", "invalid"), ("created_at", fleet.iso(self.now + dt.timedelta(minutes=5))),
                             ("type", "heartbeat"), ("to_handle", "dispatch:ctx_old")):
            with self.subTest(field=field, value=value):
                self.fast["messages"] = [{**self.message, field: value}]
                self.assertEqual(self.alerts(), [])
        self.fast["messages"] = [self.message]
        for state in ("working", "waiting"):
            self.session["agents"][0]["state"] = state
            self.assertEqual(self.alerts(), [])

    def test_legacy_missing_receipt_and_unknown_pane_are_not_proof(self):
        del self.message["delivered_at"]
        self.assertEqual(self.alerts(), [])
        self.message["delivered_at"] = None
        self.session["agents"] = []
        self.assertEqual(self.alerts(), [])

    def test_current_coordinator_and_terminal_address(self):
        self.runs["runs"] = [{"id": "run_lead", "coordinator_handle": "term_worker"}]
        self.message["to_handle"] = "run:run_lead"
        self.assertEqual(len(self.alerts()), 1)
        self.message["to_handle"] = "term_worker"
        self.assertEqual(len(self.alerts()), 1)
        self.runs["runs"][0]["coordinator_handle"] = "term_replaced"
        self.message["to_handle"] = "run:run_lead"
        self.assertEqual(self.alerts(), [])

    def test_exact_pane_not_an_old_idle_tab(self):
        self.session["agents"].append({"pane": "old:tab", "state": "done"})
        self.session["agents"][0]["state"] = "working"
        self.assertEqual(self.alerts(), [])

    def test_silent_working_native_evidence_is_not_idle(self):
        self.fast["worktrees"] = [{"agents": [{"paneKey": "tab:pane", "state": "working"}]}]
        self.assertEqual(self.alerts(), [])
        self.fast.pop("worktrees")
        for status in ("fresh", "live"):
            self.worker["projection"].update(stage={"activity": "working"}, evidence={"liveStatus": status})
            self.assertEqual(self.alerts(), [])

    def test_nullable_native_agent_arrays(self):
        self.fast["worktrees"] = [{"agents": None}]
        self.assertEqual([a["type"] for a in self.alerts()], ["delivery_stalled"])

    def test_native_timestamp_formats_are_normalized_to_utc(self):
        for stamp in ("2026-01-02 11:57:00", "2026-01-02T20:57:00+09:00"):
            self.message["created_at"] = stamp
            self.assertEqual(self.alerts()[0]["at"], self.old)

    def test_coordinator_and_live_worker_both_remain_current(self):
        coordinator = {**self.term, "handle": "term_coord", "pane": "coord:pane"}
        self.session["terminals"].append(coordinator)
        self.session["agents"].append({"pane": "coord:pane", "state": "working"})
        self.runs["runs"] = [{"id": "run_lead", "coordinator_handle": "term_coord"}]
        self.message["to_handle"] = "term_worker"
        self.assertEqual([a["type"] for a in self.alerts()], ["delivery_stalled"])
        self.fast["messages"] = []
        self.fast["terminals"][0]["preview"] = "■ unexpected status 429 Too Many Requests"
        self.assertEqual([a["type"] for a in self.alerts()], ["agent_error"])

    def test_new_delivery_gap_and_failure_have_new_dismiss_keys(self):
        first = self.alerts()[0]["key"]
        self.message["id"] = "msg_new_gap"
        self.assertNotEqual(self.alerts()[0]["key"], first)
        self.fast["messages"] = []
        self.worker["projection"]["attention"] = {"requiresAction": True, "categories": ["stale_status"]}
        uncertain = self.alerts()[0]["key"]
        self.worker["dispatchStatus"] = "failed"
        self.assertNotEqual(self.alerts()[0]["key"], uncertain)

    def test_native_failure_and_replacement(self):
        self.fast["messages"] = []
        self.worker["dispatchStatus"] = "failed"
        self.worker["projection"]["attention"] = {"requiresAction": True, "categories": ["failure"]}
        self.assertEqual([a["type"] for a in self.alerts()], ["worker_failed"])
        self.session["dispatch"] = "ctx_replacement"
        self.assertEqual(self.alerts(), [])
        self.session["dispatch"] = "ctx_current"
        self.runs["tasks"][0]["status"] = "completed"
        self.assertEqual(self.alerts(), [])

    def test_uncertain_status_is_not_a_confirmed_failure(self):
        self.fast["messages"] = []
        self.worker["projection"]["attention"] = {"requiresAction": True, "categories": ["stale_status"]}
        self.assertEqual([a["type"] for a in self.alerts()], ["runtime_unverified"])
        self.worker["projection"]["attention"]["requiresAction"] = False
        self.assertEqual(self.alerts(), [])

    def test_provider_error_is_literal_masked_and_clears_on_resume(self):
        self.fast["messages"] = []
        self.fast["terminals"][0]["preview"] = "■ unexpected status 429 Too Many Requests: token=example-secret\nReady"
        alerts = self.alerts()
        self.assertEqual([a["type"] for a in alerts], ["agent_error"])
        self.assertIn("429 Too Many Requests", alerts[0]["detail"])
        self.assertNotIn("example-secret", json.dumps(alerts))
        self.assertNotIn("quota", json.dumps(alerts).lower())
        self.session["agents"][0]["state"] = "working"
        self.assertEqual(self.alerts(), [])

    def test_capacity_error_is_reported_literally_without_quota_inference(self):
        self.fast["messages"] = []
        self.fast["terminals"][0]["preview"] = "■ Selected model is at capacity. Please try a different model."
        alert = next(a for a in self.alerts() if a["type"] == "agent_error")
        self.assertIn("at capacity", alert["detail"])
        self.assertNotIn("quota", alert["detail"])

    def test_old_error_stays_cleared_after_a_successful_turn(self):
        self.fast["messages"] = []
        terminal = self.fast["terminals"][0]
        terminal["preview"] = "■ unexpected status 429 Too Many Requests"
        first = self.alerts()[0]
        terminal["lastOutputAt"] += 1000
        self.assertEqual(self.alerts()[0]["key"], first["key"])
        self.assertEqual(self.alerts()[0]["at"], first["at"])
        self.session["agents"][0]["state"] = "working"
        self.assertEqual(self.alerts(), [])
        self.session["agents"][0]["state"] = "done"
        terminal["preview"] += "\nOperation completed successfully."
        self.assertEqual(self.alerts(), [])
        terminal["preview"] = "Ready"
        self.assertEqual(self.alerts(), [])
        terminal["preview"] = "■ unexpected status 429 Too Many Requests"
        terminal["lastOutputAt"] += 1000
        self.assertNotEqual(self.alerts()[0]["key"], first["key"])
        self.session["agents"][0]["state"] = "done"
        self.fast["terminals"][0]["preview"] = "The old 429 Too Many Requests error is resolved.\nReady"
        self.assertEqual(self.alerts(), [])

    def test_new_error_first_seen_while_working_alerts_when_turn_stops(self):
        self.fast["messages"] = []
        self.fast["terminals"][0]["preview"] = "■ unexpected status 429 Too Many Requests"
        self.session["agents"][0]["state"] = "working"
        self.assertEqual(self.alerts(), [])
        self.session["agents"][0]["state"] = "done"
        self.assertEqual([a["type"] for a in self.alerts()], ["agent_error"])

    def test_distinct_later_error_is_not_hidden_by_a_resolved_line(self):
        self.fast["messages"] = []
        terminal = self.fast["terminals"][0]
        terminal["preview"] = "■ unexpected status 429 Too Many Requests"
        self.alerts()
        self.session["agents"][0]["state"] = "working"
        self.alerts()
        self.session["agents"][0]["state"] = "done"
        terminal["preview"] += "\n■ unexpected status 503 Service Unavailable"
        alerts = self.alerts()
        self.assertEqual([a["type"] for a in alerts], ["agent_error"])
        self.assertIn("503 Service Unavailable", alerts[0]["detail"])

    def test_inactive_coordinator_tab_is_not_current_error(self):
        self.fast["messages"] = []
        self.runs["runs"] = [{"id": "run_lead", "coordinator_handle": "term_worker"}]
        old = {**self.term, "handle": "term_old", "pane": "old:tab"}
        self.session["terminals"].append(old)
        self.session["agents"].append({"pane": "old:tab", "state": "done"})
        self.fast["terminals"].append({**old, "preview": "■ unexpected status 429 Too Many Requests"})
        self.assertEqual(self.alerts(), [])

    def test_composed_state_badges_clear_and_failed_reads_do_not_age_mail(self):
        import dash_demo
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, dash_demo.build(pathlib.Path(tmp))):
            world = dash_demo.FakeFleetWorld(self.now)
            agent = next(w for w in world.worktrees if w["worktreeId"] == "wt-login")["agents"][0]
            agent["paneKey"] = "tab:pane"
            term = next(t for t in world.terminals if t["handle"] == "term_login")
            term.update(tabId="tab", leafId="pane")
            message = {**self.message, "to_handle": "dispatch:ctx_login",
                       "created_at": fleet.iso(self.now - dt.timedelta(seconds=90))}
            world.messages.append(message)
            clock = [self.now]
            app = world.fleet(clock=lambda: clock[0])
            state = app.tick(force=True)
            self.assertFalse(any(i["type"] == "delivery_stalled" for i in state["items"]))
            clock[0] += dt.timedelta(minutes=1)
            app.fetch_fast = mock.Mock(side_effect=fleet.SourceError("offline"))
            state = app.tick()
            self.assertFalse(any(i["type"] == "delivery_stalled" for i in state["items"]))
            app.fetch_fast = world.fetch_fast
            state = app.tick()
            warning = next(i for i in state["items"] if i["type"] == "delivery_stalled")
            self.assertEqual(warning["session"], "wt-login")
            session = next(s for s in state["sessions"] if s["id"] == "wt-login")
            self.assertEqual(session["unread"], sum(i.get("session") == "wt-login" for i in state["items"]))
            message["read"] = 1
            self.assertFalse(any(i["type"] == "delivery_stalled" for i in app.tick()["items"]))

    @unittest.skipUnless(shutil.which("node"), "Node is required for the UI rendering check")
    def test_ticket_return_after_redraw_and_card_controls(self):
        source = (pathlib.Path(__file__).parents[1] / "assets/dashboard/fleet.js").read_text()
        script = """
const assert = require("node:assert/strict"), handlers = {}, CSS = {escape: String};
const main = {scrollTop: 730}, S = {section: "tickets", filters: {tickets_project: "abc"}};
let board = {scrollLeft: 123}, focused, opened, selection = "";
const isFleet = () => true, getSelection = () => selection;
const innerHeight = 844;
const visible = () => ({top: 220, bottom: 264, left: 16, right: 350});
const bounds = () => ({left: 16, right: 374});
board.getBoundingClientRect = bounds;
const title = {getBoundingClientRect: visible, focus(opts) { focused = opts; }};
let movedTo, redraws = 0;
const renderView = () => redraws++;
const move = {getBoundingClientRect: () => ({...visible(), top: 1020, bottom: 1064}), dataset: {kbFrom: "completed"}, focus() {}, scrollIntoView(opts) { movedTo = opts; }};
const document = {addEventListener(name, fn) { handlers[name] = fn; },
  querySelectorAll() { return []; },
  querySelector(sel) {
    if (sel === ".topbar") return {getBoundingClientRect: () => ({bottom: 94})};
    if (sel === ".main") return main;
    if (sel === ".kb") return board;
    if (sel.includes("ABC-2") && sel.includes(".kb-title")) return title;
    if (sel.includes("ABC-2") && sel.includes(".kb-move")) return move;
    return null;
  }};
""" + source + """
const restore = rememberTicketBoard("ABC-2");
board = {scrollLeft: 0, getBoundingClientRect: bounds};
main.scrollTop = 0;
restore();
assert.deepEqual(focused, {preventScroll: true});
assert.equal(main.scrollTop, 730);
assert.equal(board.scrollLeft, 123);
assert.equal(S.filters.tickets_project, "abc");
S.section = "overview";
focused = null;
restore();
assert.equal(focused, null);
S.section = "tickets";
openTicket = id => { opened = id; };
const card = {dataset: {kbId: "ABC-2"}};
async function click(tag, detail = 1) {
  opened = null;
  const target = {closest(sel) {
    if (sel === "[data-kb-id]") return card;
    return sel.split(",").includes(tag) ? this : null;
  }};
  await handlers.click({target, detail});
  return opened;
}
(async () => {
  for (const tag of ["a", "select", "option"]) assert.equal(await click(tag), null);
  assert.equal(await click("span"), "ABC-2");
  selection = "selected";
  assert.equal(await click("span"), null);
  assert.equal(await click(".kb-title", 0), "ABC-2");
  selection = "";
  F.kbDrag = {id: "ABC-2", from: "started"};
  assert.equal(await click("span"), null);
  handlers.drop({target: {closest: () => ({dataset: {kbCol: "started"}})}, preventDefault() {}});
  assert.equal(redraws, 1);
  F.kbDrag = {id: "ABC-2", from: "started"};
  F.tickets = {columns: []};
  handlers.drop({target: {closest: () => ({dataset: {kbCol: "completed"}})}, preventDefault() {}});
  assert.equal(redraws, 2);
  const menu = {getBoundingClientRect: visible, closest: () => card, matches: sel => sel === "select", dataset: {kbFrom: "started"}};
  document.activeElement = {closest: () => menu};
  rememberTicketBoard()();
  assert.deepEqual(movedTo, {block: "nearest", inline: "nearest"});
  menu.dataset.kbFrom = "completed";
  movedTo = null;
  rememberTicketBoard()();
  assert.deepEqual(movedTo, {block: "nearest", inline: "nearest"});
})();
"""
        run = subprocess.run(["node"], input=script, text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node is required for the UI rendering check")
    def test_ticket_markdown_and_delayed_detail(self):
        assets = pathlib.Path(__file__).parents[1] / "assets/dashboard"
        helpers = [line for line in (assets / "app.js").read_text().splitlines()
                   if line.startswith(("const ESC =", "const esc ="))]
        script = "\n".join(helpers) + """
const document = {addEventListener() {}};
const assert = require("node:assert/strict");
""" + (assets / "fleet.js").read_text() + r"""
const md = ticketMarkdown('## Notes\n- [x] one\n- [ ] two\n1. item\n> note\n```md\n## example\n```');
for (const token of ['<h', 'Notes', '<ul>', '<ol>', '<blockquote>', '<pre><code>## example', 'disabled checked'])
  assert.ok(md.includes(token), md);
assert.equal(md.match(/type="checkbox" disabled/g).length, 2);
const nested = ticketMarkdown('3. parent\n   - child\n4. sibling\n\n5. next');
assert.match(nested, /<ol start="3"><li>parent<ul><li>child<\/li><\/ul><\/li><li>sibling<\/li><\/ol><ol start="5">/);
assert.doesNotMatch(ticketMarkdown('![photo](https://example.test/image)'), /<a |<img/);
assert.doesNotMatch(ticketMarkdown('![see [link](https://example.test)](https://example.test/image)'), /<a |<img/);
assert.match(ticketMarkdown('1. first\n1. next'), /<ol><li>first<\/li><li>next<\/li><\/ol>/);
const unsafe = ticketMarkdown('<img src=x onerror=alert(1)>\n<script>alert(1)</script>\n' +
  '[x](javascript:alert(1)) [x](data:text/html,no) [x](file:///tmp/demo) [x](obsidian://open?a) ' +
  '[x](//example.test) [x](https://example.test/"onclick="x) [ok](https://example.test/a?b=1&c=2)');
assert.doesNotMatch(unsafe, /<img|<script|href="(?!https:\/\/example.test\/a\?b=1&amp;c=2")/);
assert.match(unsafe, /href="https:\/\/example.test\/a\?b=1&amp;c=2"/);
assert.match(unsafe, /rel="noopener noreferrer"/);
const pending = [];
F.token = "demo";
const fetch = (url, options) => new Promise(resolve => {
  assert.equal(options.headers["X-Dash-Token"], "demo");
  pending.push({url, resolve});
});
(async () => {
  const first = {open: true}, second = {open: true}, area = {innerHTML: ""};
  const late = loadTicketDetail(first, area, "ABC-1");
  first.open = false;
  const current = loadTicketDetail(second, area, "ABC-2");
  await Promise.resolve();
  assert.deepEqual(pending.map(r => r.url), ["/api/fleet/tickets/ABC-1", "/api/fleet/tickets/ABC-2"]);
  pending[1].resolve({ok: false, status: 404});
  await current;
  assert.match(area.innerHTML, /role="alert"/);
  const error = area.innerHTML;
  pending[0].resolve({ok: true, json: async () => ({id: "ABC-1", description: "old text", comments: ""})});
  await late;
  assert.equal(area.innerHTML, error);
  const read = loadTicketDetail(second, area, "ABC-3");
  await Promise.resolve();
  pending[2].resolve({ok: true, json: async () => ({
    id: "ABC-3", description: "**Body**", comments: "### Last\n<script>bad</script>"
  })});
  await read;
  assert.match(area.innerHTML, /<strong>Body<\/strong>/);
  assert.match(area.innerHTML, /Last/);
  assert.doesNotMatch(area.innerHTML, /<script>/);
  second.dataset = {ticket: "ABC-3"};
  second.querySelector = () => area;
  checkOpenTicket(second, [{tickets: [{id: "ABC-3"}]}]);
  assert.match(area.innerHTML, /Last/);
  checkOpenTicket(second, [{tickets: []}], [{file: "abc/ABC-3.md"}]);
  assert.match(area.innerHTML, /Last/);
  checkOpenTicket(second, [{tickets: []}], [{file: "abc/ABC-1.md"}]);
  assert.match(area.innerHTML, /role="alert"/);
  assert.doesNotMatch(area.innerHTML, /Last/);
})();
"""
        run = subprocess.run(["node"], input=script, text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node is required for the UI rendering check")
    def test_ticket_card_relationships_and_progress(self):
        assets = pathlib.Path(__file__).parents[1] / "assets/dashboard"
        script = """
const document = {addEventListener() {}};
const esc = s => String(s ?? '').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
const tag = esc, link = (url, label) => url ? url + label : label;
""" + (assets / "fleet.js").read_text() + """
const t = {id: "ABC-2", title: "<test>", state: "started", level: "task", parent: "ABC-1",
  children: ["ABC-3"], depends_on: ["ABC-4"], related: ["<bad>"], progress: {done: 1, total: 2},
  step_done: 1, step_total: 3, labels: ["Bug"]};
process.stdout.write(ticketCard(t, {"ABC-1":"obsidian://open"}, ["started", "completed"]));
"""
        run = subprocess.run(["node"], input=script, text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        for value in ("작업", "Bug", "1/2", "1/3", "진행 중", "선행", "ABC-3", "ABC-4", "&lt;bad&gt;",
                      'aria-haspopup="dialog"', 'class="kb-title"', "obsidian://open", "data-kb-move", 'draggable="true"'):
            self.assertIn(value, run.stdout)
        self.assertNotIn("<bad>", run.stdout)

    @unittest.skipUnless(shutil.which("node"), "Node is required for the UI rendering check")
    def test_alert_card_escapes_details_and_names_the_session(self):
        source = (pathlib.Path(__file__).parents[1] / "assets/dashboard/fleet.js").read_text()
        alert = {"type": "agent_error", "key": "runtime:test", "title": "<error>", "detail": "<script>bad</script>",
                 "session": "wt_worker", "at": self.old, "source": "orca-runtime"}
        st = {"sessions": [{**self.session, "name": "<Worker>"}], "items": [alert]}
        script = """
const esc = s => String(s ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const icon = () => '', relSpan = () => '3m', safeUrl = () => false;
const S = {filters: {}};
const document = {addEventListener() {}};
""" + source + "\nprocess.stdout.write(runtimeCard(" + json.dumps(st) + "));"
        run = subprocess.run(["node"], input=script, text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = run.stdout
        self.assertIn("Runtime alerts", result)
        self.assertIn("&lt;Worker&gt;", result)
        self.assertIn("&lt;script&gt;", result)
        self.assertNotIn("<script>", result)


if __name__ == "__main__":
    unittest.main()
