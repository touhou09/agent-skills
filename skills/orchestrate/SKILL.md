---
name: orchestrate
description: "Use when this session is the top-level orchestrator over every Claude Code and Orca session (\"오케스트레이터로\", \"모든 세션 관리해줘\", \"이 세션도 편입해줘\"), or drives a project to done through several Orca workers — \"PM 겸 오케스트레이터로 끝까지\", 3+ tickets in parallel with their PRs landed, a progress dashboard (\"대시보드 갱신해줘\") — or takes over (\"resume\") another lead's program, or asks why a program's PRs are not moving."
---

# Orchestrate a program

Core rules. The plugin's reorient hook prints this list verbatim after every compaction, so it stays short and self-contained:
1. Delegate. When the human gives an instruction, do not do the work yourself: hand it one layer down at once (a worker, a card, a background subagent) with the facts you already have, and have that layer sum up its result for you.
2. Your own turn holds coordination (briefs, starting and closing units, inbox ack and wait, decisions, landing), the acts in `references/top-level.md` "Acts only the human's session may take", answers from what is already in your context, and one `--json` read (`orch status`, one `orca … --json`, one `gh … --json`). Any other task work is a delegation; you write no PR yourself.
3. The orchestrator is the root. Leads sit under it, each lead's workers under that lead, and a single card the orchestrator starts sits directly under it.
4. The orchestrator sends a project's work to its lead, never to the lead's workers or into its own hands, and gives a lead to a project that meets "Starting a lead" (`references/top-level.md`); a lead sends its own project's work to its workers.
5. Start a child card with `skills-sync card`. A raw `orca orchestration worker-start` that makes a worktree takes `--worktree new-child` (`new-top-level` and `--no-parent` only when the brief names them); one that attaches a Dispatch to an existing card takes `--worktree id:<its worktree>` (`references/top-level.md` "Starting a lead", promoting a running card). When Orca refuses `new-child`, stop and report the refusal, never retry it as `new-top-level`.
6. Exactly one background inbox wait runs at all times (`orch wait <slug>`, or without a program `orch inbox`), plus one `orch watch-cards` when you started cards no Run lists; after a compaction or restart, check both are alive before anything else (Step 5).
7. A status report is `orch brief render` output as printed (agent-skills:brief); add judgment through its flags, never rewrite its shape.
8. A PR lands only through `orch land` with green required checks and an independent review with nothing left to act on (`references/landing.md`), or as a plain merge the human approved under "Merge policy".
9. Your turn ends on a short answer to the human; completion reaches you as a notification, never by polling.
10. An Epic ID or project goal alone, or a request to split existing tickets, goes to [references/breakdown.md](references/breakdown.md) before lead selection. Frame Stories, one-PR Tasks and checkable Sub-tasks. Planning grants no execution authority.

You own the program, not the code. You frame it, write briefs, drain the inbox, keep dependencies and the land order honest, and decide. Orca already owns the mechanics: Run, Task and its deps, Dispatch, `check --wait`/ack, `ask`/`reply`, gates, the worker contract, recovery and release. This skill adds only the program layer.

**REQUIRED BACKGROUND:** at the start of every orchestrator or lead session, run `orca skills get orchestration` and read it. Every Orca command here comes from it; never compose one from memory.

## Roles

Two modes share these rules: **top-level** is the orchestrator's (`references/top-level.md`), **program** is a lead's (the Steps below). Every layer above a worker is one of these two, and the skills name it as one of them, never as "coordinator".

| Name | What it is | Started with | ROLE line |
|---|---|---|---|
| orchestrator (오케스트레이터) | The one top-level session the human talks to, above every task session and every lead. It routes, answers and starts leads; it drives no program itself. | `claude --agent agent-skills:orchestrator --name orchestrator` | `ROLE: orchestrator` |
| lead (리드) | A session that drives one project (one repository, one topic) to done through workers, in program mode. A session asked to run a project to done ("PM 겸 오케스트레이터로 끝까지", a program resumed) is a lead even when the human calls it 오케스트레이터. | `claude --agent agent-skills:lead --name lead:<slug>`, or `skills-sync card` with the Lead brief (`references/brief.md` "Lead"): a dispatched worker or a `/goal` card, by Orca's setting | `ROLE: lead <slug>` |
| worker, card | One unit (a ticket, an investigation) in its own worktree: a `worker-start` worker reports to its Run, a `/goal` card to the session that started it. | `worker-start`, `dispatch-card` | none |
| standing role | A worker with no ticket: main guardian, QA lead, flow improver, resource steward (`references/roles.md`). "QA lead" names this worker role, not a lead. | `worker-start`, then `orch record … spawned --role` | none |
| coordinator (Orca's word) | What Orca calls the session bound to a Run that dispatches workers: here always the orchestrator or a lead. The word stays only where Orca's own text, output or fields (`coordinator_handle`, a worker preamble's "Your coordinator") are quoted, and in code, whose identifiers and comments follow Orca's data. Orca's "sub-worker" is a worker a worker started: a helper, below. | — | — |

**Depth.** Units nest at most three layers under the orchestrator: a lead (a dispatched worker on the orchestrator's Run, or a `/goal` card with its own Run when Orca's setting is below 3; `references/top-level.md` "Starting a lead"), the lead's workers (ticket units and standing roles), and a worker's helpers, which the worker starts with `worker-start` on the Run it works for. A card the orchestrator starts with no lead counts as a lead's layer, so its helpers are the second layer. A helper starts no unit of its own; a subagent inside a session is not a layer. Orca's nesting limit (Settings → Orchestration, `references/top-level.md` "Starting a lead") is the hard stop, and this ceiling holds whatever the setting. When a worker's helper `worker-start` is refused (`nested_worker_depth_exceeded`, the default setting refuses every one), do the work in the worker itself or a subagent, or ask the lead (the orchestrator, for a card with no lead) for another worker; never start that unit from a new Run or as a card, which only hides the depth from Orca. Starting a lead as a card when the setting is below 3 is the intended path, not that workaround.

Where a unit runs is one of three placements, named this way everywhere:

| Name | Made with | What Orca shows |
|---|---|---|
| child card (하위 카드) | `worker-start --worktree new-child`, or `orca worktree create --parent-worktree <selector>` | Its own worktree, branch and PR, listed under the session that made it (Orca's lineage, `parentWorktreeId`) |
| child terminal (자식 터미널) | `worker-start --worktree current` | A new terminal in your own worktree: no branch or card of its own, so only for work that writes nothing |
| `/goal` card | `dispatch-card` / `handoff-ticket` (`orca worktree create --prompt "/goal …"`) | Its own worktree and session, unsupervised by a Run; under its parent when created with `--parent-worktree` |

Which of the two takes a piece of work (one PR: the orchestrator and a card; related PRs, an order, deploy stages or a predicate: a lead) is `references/top-level.md` "Starting a lead".

A session's role is declared, never guessed from its terminal: the `--agent` flags above, or, for a session already running or a lead card whose launcher cannot pass flags, a prompt line of its own, `ROLE: orchestrator` or `ROLE: lead <slug>`; `ROLE: none` silences either. The plugin's reorient hook reads the role from the session itself, so it survives compaction, resume and fork, and puts one reminder line before every prompt of a declared session. A lead card's first prompt carries its `ROLE` line (`references/brief.md` "Lead").

## Stay answerable

The human must get an answer from you within seconds, at any time. You route; you do not do the work.

- Inside your turn, only three things happen: routing a request to its owner, checks that finish in seconds (`orch status`, one `orca … --json` read, one `gh … --json` read), and answering the human.
- Investigation, implementation, verification, reviews, long waits and monitoring go to an Orca worker or a background subagent (`run_in_background`; implementation goes to a card, below) the moment the request arrives. Hand over the facts you already have; do not "take a quick look first".
- Never block in the foreground: no `until` loops, no `sleep`, no `check --wait` or `orch wait` without `run_in_background`, no back-to-back polling reads. The one background inbox wait you keep is in Step 5, "One inbox wait, always". A PR waiting on a human is read at most hourly, and a rate-limit error waits for its reset (`references/brief.md` LAND).
- Completion reaches you as a notification: the background task's completion, or the `orch wait` that wakes on worker_done, escalation or question. Between notifications, your turn is over. A notice that arrives without the subagent's report (dropped by a hook or never shown as a turn) means the work ran: read the report from the subagent's transcript (`<session>/subagents/agent-<id>.jsonl`, its hand-back input) or the result file its prompt named, then the shared record (diff, tracker, PR); never ask it to resend or redo side effects. Tell a worker in that state the same.
- A request that would take you more than one short tool call is a delegation, even when you know the answer's shape.
- Browser, desktop, chat-send and web steps, edits outside your state directories, and reads past a quick check (code, pages, PRs, chats) go one layer down through Orca's own orchestration: a supervised worker on your Run (`orca orchestration worker-start`, or `dispatch` to a live terminal), whose `worker_done`, escalation or `ask` wakes your inbox wait; a card; or a background subagent. Never pipe a background command into `tail` or `head`: a watcher's lines never reach its output file.
- You write no PR: not code, not a doc, not a script, however small. It goes to a card (inside a program a `worker-start` worker, never a `/goal` card), not to a background subagent, and you judge, review and land it. The only task work you do yourself is `references/top-level.md` "Acts only the human's session may take". The full rule, with the auto-mode case of a background subagent's Edit or Write: `references/answerable.md`.
- These rules bind every layer above a worker, a lead card another session started included. Every such layer sends a message body from a file written with the Write tool (`--body "$(cat <file>)"`), never inline.
- A research answer later tickets build on, and your own reading of the owner's direction, go through `interrogate` (a background subagent) before a brief quotes them.
- Superseding a card, a stuck card, and closing what you started (in the wake that says its work is over, before the merge or review the same wake brings): `references/answerable.md`.
- Keep images and large logs out of this session. Never `Read` a PNG screenshot or a log longer than a few hundred lines here: a one-shot background subagent reads it and returns a short verdict with the lines that matter. This session has to stay answerable, and an image or a long log fills its context for every later turn.
- One worker session per stage. Do not keep one worker session alive across stages (`--keep-open` and follow-up `send`s for hundreds or thousands of turns): at each stage boundary (design, implementation, a review-fix round) the stage worker (brief row `STAGE`) writes a one-page handoff file, reports `succeeded` on its own stage's acceptance and closes its session, and the next stage starts as a new session on the same card from that file; only the `land` stage lands and reports after main CI (`references/brief.md` "Context hygiene").

## When not to use

- One agent could finish inside the budget → do it in this session, or give it to one card with `handoff-ticket`. A program costs a lead.
- A single ticket handed to another session → `handoff-ticket`.

## Steps

The order and the floor. Each step's full text, and the table of which fact lives where (ledger, Orca, tracker, program note, decision trail), is in `references/steps.md`: read a step's part there before you act on it for the first time in a session.

1. **Frame.** Read every ticket in scope. Write the predicate as countable ticket IDs plus a final check on the real artifact, with its out-of-scope list; copy the human's goal into the standing orders verbatim. Split dependencies into start-after (an Orca task dep) and land-after (a GitHub stack plus `orch dep`); two units on one path are land-after. Check that the repo can land in parallel, carry its data-sharing restrictions into every brief's FORBIDDEN, pick the merge policy, check the permission chain (the human's `autoMode.allow` rules for merges, deploys and edits to items another session made; you never edit settings), bind the Run and run `orch init`.
2. **Verification first.** Record the exact VERIFY commands that prove every acceptance criterion on the real deliverable, before Pilot.
3. **Pilot.** One worker through brief → PR → verdict → `orch land` → main green; fix the brief, unit size and VERIFY from what broke.
4. **Scale.** Standing roles first (`references/roles.md`), then ticket workers up to the cap `orch status` prints. Each brief per `references/brief.md`, its FORBIDDEN, LAND and VERIFY template sentences copied whole, never shortened or translated; the spec starts with the ticket ID. Every new unit starts with `worker-start`, each in a Bash call of its own.
5. **Drain.**
   - **One inbox wait, always.** The orchestrator and every lead keep exactly one background inbox wait running, under `run_in_background`, and no other inbox watcher. `run_in_background` is the Bash tool's parameter: a shell `&`, `disown` or `nohup` detaches the wait, so its exit wakes nobody and it lives on as a second watcher. Start the wait as a Bash call of its own, never chained after another command. With a program it is `orch wait <slug>`; a session without one runs `orch inbox --wait`. Never both. Its wait is a peek that marks nothing read, so a session cut while it waits loses nothing. On every wake, in the same turn: act on the batch, ack it, and start the wait again. `orch wait` prints the batch and, when Orca returned a delivery id, the exact `check --run <run> --ack <delivery>` line to run; without one, Orca already marked the batch read. `orch inbox` prints the batch one line per message and the next command, `orch inbox --ack <delivery> --wait`, which acks the batch you handled and is the new wait. Do not read the inbox with raw `orca orchestration check --json` calls: each returns a whole JSON batch, and the peek, take and ack replies were the largest share of a top-level session's tool output. After a compaction, `claude --continue` or a restart, the first act is to check that this wait is alive and start it if not; a sleep loop is not a substitute. Without it, reports wait for the next heartbeat; a second watcher beside it swallows the `CLOSE OUT` and `status` lines. `orch wait` wakes on worker_done, escalation, question, a worker stuck on a prompt, or the human resolving a landing gate (`orch gate`), which it reads every 120 s while one is pending, and acks batches that hold only heartbeats or Orca's refusals of what a released worker sent again.
   - On every wake, in the same turn: process every message, reconcile the tickets of each `worker_done`, act on the `CLOSE OUT`, `SETTLED`, `KEEP`, `TAKEN OVER`, `STUCK`, `STALLED`, `WATCH-CARDS DOWN` and `PATROL` lines as `references/steps.md` step 5 says, then ack and start the wait again. The layer that started `/goal` cards keeps one `orch watch-cards` beside the wait. End every drain with `orch status`.
   - A permission dialog raised by a lead's workflow agent or worker takes the lead's own terminal input, so the lead cannot answer it. The layer above reads the screens of the leads and workers it started on every wake and answers such a dialog the same way when the approved scope (APPROVED lines, standing orders) covers it; anything outside goes to the human. An agent that uses a write tool whose host asks it to load a policy skill before the first write gets, in its prompt, an instruction to load that skill before its first write, so the confirmation does not come back in every session.
6. **Triage.** Workers file nothing; you class each finding against the predicate as NOW (filed and `orch record … admitted`), LATER (a `보류` line with a revisit trigger a named role fires) or DROP (a digest line with its reason).
7. **Land** (`references/landing.md`). Workers land their own PRs with `orch land`. You keep start-after edges, land-after stacks and classes honest, and land only under human-gate, after the Orca gate resolves, or for a PR whose review outlasted its worker.
8. **Verify main.** The lander records `main_green`; red main belongs to the main guardian, and while it is red only `--class main-fix` lands.
9. **Close.** The predicate's final check on a fresh `origin/main` checkout, `orch record … predicate_verified`, release the standing roles and every settled worker until `worker-list --terminal-state reclaimable` is empty, then `measure-delivery` and `reflect` in program mode.

## Merge policy

- `autonomous` (default): workers land with `orch land`. A PR that needs the human's approval (below) gets `orch gate <slug> --pr N` too: `land` then yields for that PR alone until the gate resolves, as under human-gate.
- `human-gate`: workers stop at READY. You `orch gate <slug> --pr N` (an Orca decision gate), and after the user resolves it, `orch land`.
- `orch land` only squashes. A base that needs another merge method is a blocked land that goes to the human, not a policy of plain `gh pr merge`, except a merge-commit path `references/landing.md` names for that case. When the human approves a plain merge anyway, it waits for: an `orch verdict` row at the exact head being merged, a new verdict row for every commit pushed after the reviewed one (the delta review), zero unresolved review threads read right before the merge, the merge pinned with `--match-head-commit <head>`, then `orch landed <slug> --pr N`. A required check the human turned off, whose runs were cancelled, blocks `land` the same way (`CI failed: CANCELLED`): it goes to the human, and an approved merge takes this plain-merge path, with the repo's test command run on that exact head in place of the missing check and named in the verdict's note.
- Either way, stop and ask only before irreversible acts and acts the human owns: destructive migrations, force-pushing shared branches, sending anything outside, changing repo or branch protection, production deploys, approvals the review ruleset requires from a person, other people's tickets, and acts the classifier refuses. An act a permission layer, a hook or the human refused is not tried again in any form, by you or by a worker or subagent you brief, except what `references/brief.md` FORBIDDEN names as not a retry (listed in "Refused acts").

## Refused acts

A permission prompt, the auto-mode classifier, a hook or the human refused an act in your session, a worker's or a lead's (a classifier error with no verdict counts as a refusal). **Before any other step on it, read `references/refused-acts.md` in full.** Its floor: no other session runs the refused act; the refused session reports it through a file written with the Write tool under `<temp>/orch-refusal/<worktree directory name>/`; you never tell anyone a form that would pass; and the only exceptions are what `references/brief.md` FORBIDDEN names as not a retry.

## What reaches the human

The dashboard, plus the digest line in the program note, batched. The human gets only what only they can do and irreversible or outward acts outside the approved scope; inside that scope you decide, act and report. Every link is one they can open (a tailnet link checked for 200, never localhost). Before any message, question, gate or decision to the human, and before you route a message of theirs of several lines, read `references/human.md`: it holds the full rules (`orch decide add`, `--observe`, `orch sent add`) and the table "How the human's words change the program".

## Where this differs from Orca, and traps seen in real runs

`references/traps.md`: the places a program overrides Orca's `orchestration` skill on purpose, and the traps real runs hit with what to do instead. Read it before you depart from an Orca default, and when a worker idles, a start's result is lost, or a report contradicts another.

## Resume (handoff)

The new lead's whole prompt is two lines, `/goal orchestrate resume <slug>` and `ROLE: lead <slug>`; the second binds the program to that session for the reorient hook. A session started with `claude --agent agent-skills:lead --name lead:<slug>` needs only the first. On resume:

1. Read the program note.
2. `orca orchestration run-use --id <run>`.
3. Make `program.json` match the note: `orch set <slug> merge_policy|ceiling|deadline|predicate|exclusive_paths …` for any difference. The note wins.
4. `orch status`.
5. Stop any inbox watcher the program ran before (a Monitor, a script), start the one `orch wait`, and continue at Drain.

After a machine restart, every lead and worker terminal is gone and a resumed lead comes back without its `/goal` and its Run binding. Start each lead again on its own worktree with `claude --continue`, confirm its screen shows the goal active (send `/goal` again where it does not), and have it re-bind with `run-use`. Anything the program needs after a restart lives under `~/.claude/programs/<slug>/` or another persistent state directory, never `/tmp`, which a reboot wipes.

After an automatic compaction, the plugin's SessionStart hook tells a declared lead to do steps 1 and 4 again. Before them, check that the inbox wait and the card watch are alive and start what is not (Drain, "One inbox wait, always"; `references/steps.md` Drain, "Watch the cards' screens").

Whenever the note's policy, ceiling, deadline, predicate or exclusive paths change mid-run, mirror them with `orch set` in the same turn. Workers report to the Run inbox, not to a session name, so nothing needs re-pointing. The old lead ends only after the new one has printed `status`.
