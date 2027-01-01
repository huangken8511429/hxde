<p align="center">
  <img src="https://img.shields.io/badge/Claude_Code-Plugin-purple.svg" alt="Claude Code Plugin">
  <img src="https://img.shields.io/badge/Pipeline_Stages-9-brightgreen.svg" alt="9 Pipeline Stages">
  <img src="https://img.shields.io/badge/Weight_Classes-3-teal.svg" alt="3 Weight Classes">
  <img src="https://img.shields.io/badge/Point_Gate-hook_enforced-orange.svg" alt="Hook-enforced point gate">
</p>

# hxde — Claude Code harness workflow

**English** | [繁體中文](README.zh-TW.md)

> hxde is a development workflow plugin built for Claude Code. With a single command — `/hxde-flow <request>` — the plugin automatically evaluates the task, decides its Weight Class, and advances it along the point → spec → plan → build → verify → review → ship pipeline, with every stage executed independently by a fresh subagent.

## Core ideas

- **Interface separated from implementation**: the plugin only defines the pipeline's process contract (each stage's input/output definitions). Projects implement the actual stage skills in `.hxde/skills/`; a missing standard stage skill stops the flow with guidance (only `spec` falls back to the plugin default).
- **Triage first, code later**: `/hxde-point` scores complexity, risk, knowledge dependency, and blast radius against an objective rubric and routes the task precisely — small fixes don't pay for the full ceremony, and high-risk work can't bypass the spec and start coding.
- **Hooks as the underlying gate, not AI self-discipline**: a `PreToolUse` hook hard-blocks `Edit`/`Write` until a `points/*.md` report exists. The defense is implemented in the harness layer, not in a prompt you hope the model obeys.
- **Isolated stages, allowlisted tools**: every standard stage runs in a fresh subagent with a strictly scoped tool list (e.g. verify and review cannot modify files; only ship may push). Stages hand off exclusively through `handoffs/` artifacts.
- **Git lifecycle built in**: flow-inline `pre-build`/`post-build` create the branch automatically and commit once the gate passes, all following the bundled `git-conventions`.
- **Run tracing and self-evolution**: every run writes a trace to `.hxde/traces/runs.jsonl`, and ordinary conversations also write a session trace to `.hxde/traces/sessions.jsonl` when they end (via `hooks/capture-session.sh`). `/hxde-trigger-dispatch` turns CI/PR events into flow intakes, `/hxde-hill-climb` mines the traces for systemic defects and improvement proposals, and knowledge gaps are routed to `/memory-engineering` — every change stays human-gated.
- **Data-driven live status board**: `.hxde/status.html` renders all current flows as an interactive DAG + kanban, re-rendered by a hook whenever a subagent finishes — a mechanical projection of on-disk state, never hand-edited.

## Workflow

```
/hxde-flow
  │
  ├─ Skill discovery: scan .hxde/skills/, map each stage to a skill
  │    standard stages: the project must provide them — missing → stop + guide
  │      (spec is the exception: falls back to the plugin default, no stop)
  │    flow-inline stages: project version if present, else plugin default
  │
  ├─ /hxde-point (scoring gate)
  │     ↓
  │  PASS-TRIVIAL ──────────────────→ [pre-build] → build(minimal) → [post-build] → done
  │  PASS-DIRECT-BUILD ─────────────→ [pre-build] → build → [post-build] → review-ship
  │  PASS-BUILD-WITH-VERIFY ────────→ [pre-build] → build → [post-build] → verify → [post-build] → review-ship
  │  PASS-SPEC-FIRST → spec → plan → [pre-build] → build(phases) → [post-build] → verify → [post-build] → review → ship
  │
  │  [brackets] = flow-inline stage (runs inline in the flow agent)
  │  everything else = standard stage (one fresh agent each)
  │
  └─ Git lifecycle:
       [pre-build]  — creates the branch, per git-conventions naming
       [post-build] — auto-commits after a PASS gate, per git-conventions format
```

## Install

### Via marketplace

```bash
claude plugin marketplace add https://github.com/huangken8511429/hxde.git
claude plugin install hxde
claude plugin list   # confirm
```

### Local, single session

```bash
claude --plugin-dir /path/to/hxde
```

No environment variables required — the gate, subagent shells, and hooks all ship inside the plugin (`HXDE_SKIP_POINT_GATE` and `HXDE_SKIP_SESSION_CAPTURE` exist only as escape hatches).

## Usage

```
/hxde-flow  add rate limiting to the upload API   # score, route, run the pipeline
/hxde-point rework the CSV export error handling  # just score it, get the verdict
```

After a run ships:

```
/hxde-feedback <what you found>   # post-ship feedback, linked back to that run
/hxde-hill-climb                  # retro: mine accumulated traces, propose fixes
```

### Choosing a weight class

| Verdict | Weight | Score | Agents | Route |
|---------|--------|-------|--------|-------|
| `PASS-TRIVIAL` | **Minimal** | 0-4 | 2 | point → build(+self-review) → commit → done |
| `PASS-DIRECT-BUILD` | **Lightweight** | 5-7 | 3 | point → build → review-ship |
| `PASS-BUILD-WITH-VERIFY` | **Lightweight** | 8-14 | 4 | point → build → verify → review-ship |
| `PASS-SPEC-FIRST` | **Full** | 15-30 | 7+N | point → spec → plan → build(phases) → verify → review → ship |

The class comes from the point rubric's score — not from anyone's gut feeling. A Minimal run is two agents end to end, so scoring a trivial task costs almost nothing; a Full run splits build into plan-driven phases, with worktree isolation when phases run in parallel.

## Architecture

```
hxde (this repo)                             consumer project
┌────────────────────────────────────┐     ┌──────────────────────────────┐
│ skills/   process skills — also    │     │ .hxde/skills/                │
│   the user entry points:           │     │   ├── my-team-spec/SKILL.md  │
│   /hxde-flow /hxde-point ...       │     │   ├── my-team-plan/SKILL.md  │
│                                    │     │   ├── my-team-build/SKILL.md │
│ agents/   per-stage subagent shells│     │   ├── my-team-verify/...     │
│   spec / plan / build / verify /   │     │   ├── my-team-review/...     │
│   review / ship — each tool-scoped │     │   └── my-team-ship/...       │
│                                    │     │                              │
│ hooks/    PreToolUse, SubagentStop,│     │   # optional: replace the    │
│           SessionEnd               │     │   # flow-inline defaults     │
│   require-point.sh  (gate)         │     │                              │
│   auto-commit.sh    (opt-in)       │     │   ├── my-team-pre-build/     │
│   render-status.sh  (dashboard)    │     │   └── my-team-post-build/    │
│   capture-session.sh (sessions)    │     │                              │
│                                    │     │                              │
│ scripts/  lint-plugin.sh,          │     │ .hxde/knowledge/  (optional) │
│           render_status.py         │     │ .hxde/evals/      (optional) │
│ .github/workflows/  CI lint        │     │ points/    /flow runtime     │
│ .hxde/evals/  dogfood eval cases   │     │ handoffs/  /flow runtime     │
└────────────────────────────────────┘     └──────────────────────────────┘
  pipeline skeleton + contracts +            your stage skills +
  harness enforcement                        working artifacts
```

Stage taxonomy (standard / plugin-default / flow-inline), per-stage tool scopes, and the full contract index live in [docs/architecture.md](docs/architecture.md). How to write your project's stage skills: [docs/consumer-guide.md](docs/consumer-guide.md).

## Enforcement

Installing hxde makes the contract enforceable at runtime, not advisory:

- **Point gate** (`PreToolUse`) — `hooks/require-point.sh` blocks `Edit` / `Write` / `MultiEdit` / `NotebookEdit` until a `points/*.md` report exists. Active only in projects that opted in (a `.hxde/` or `points/` directory exists); self-protection paths and escape hatches are built in.
- **Auto-commit** (`SubagentStop`, opt-in) — `hooks/auto-commit.sh` takes over the post-build commit only when the flow writes a `mode: "hook"` marker; otherwise the flow-inline skill handles it.
- **Status dashboard** (`SubagentStop`) — `hooks/render-status.sh` re-renders `.hxde/status.html` after every subagent; silent no-op outside hxde projects.
- **Session capture** (`SessionEnd`) — `hooks/capture-session.sh` records failure signals from every session into `.hxde/traces/sessions.jsonl`; active only when a `.hxde/` directory exists, always exits 0, and can be skipped with `HXDE_SKIP_SESSION_CAPTURE=1` or `.hxde/skip-session-capture`.

Scope rules, self-protection paths, escape hatches, and the auto-commit marker schema: [docs/hooks.md](docs/hooks.md).

## Advisory tools

Three coaching tools ship fully decoupled from `/hxde-flow` — they emit ✅ / 🟡 / 💡 suggestions, never a machine verdict, and block nothing:

| Tool | Looks at | For | Docs |
|------|----------|-----|------|
| `/hxde-skill-audit` | SKILL.md static structure (L1+L2) | RD | [docs/tools/skill-audit.md](docs/tools/skill-audit.md) |
| `/hxde-skill-eval` | real skill execution behavior (L4) | RD | [docs/tools/skill-eval.md](docs/tools/skill-eval.md) |
| `/hxde-audit-requirement-{backend,frontend}` | PM requirement translatability | PM / TL | [docs/tools/audit-requirement.md](docs/tools/audit-requirement.md) |

## Documentation

| Doc | What's inside |
|-----|---------------|
| [docs/architecture.md](docs/architecture.md) | Plugin structure, stage taxonomy, weight classes in depth, flow routing, reference index (zh-TW) |
| [docs/consumer-guide.md](docs/consumer-guide.md) | Providing stage skills, project knowledge base, advisory tools (zh-TW) |
| [docs/hooks.md](docs/hooks.md) | Point gate, auto-commit marker schema, status dashboard, Session Capture (zh-TW) |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Working on the plugin itself: settings layering, local lint, CI, dogfood evals (zh-TW) |
| [skills/README.md](skills/README.md) | The bundled Skill Engineering toolkit (zh-TW) |

## License

MIT — declared in [`.claude-plugin/plugin.json`](.claude-plugin/plugin.json).
