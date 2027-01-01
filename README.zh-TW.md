<p align="center">
  <img src="https://img.shields.io/badge/Claude_Code-Plugin-purple.svg" alt="Claude Code Plugin">
  <img src="https://img.shields.io/badge/Pipeline_Stages-9-brightgreen.svg" alt="9 個 pipeline stage">
  <img src="https://img.shields.io/badge/Weight_Classes-3-teal.svg" alt="3 層 weight class">
  <img src="https://img.shields.io/badge/Point_Gate-hook_enforced-orange.svg" alt="Hook 強制的 point gate">
</p>

# hxde — Claude Code harness workflow

[English](README.md) | **繁體中文**

> hxde 是一套為 Claude Code 設計的開發工作流 Plugin。只要透過一個指令 —— /hxde-flow <需求> —— Plugin 就會自動評估任務、決定 Weight Class，並沿著 point → spec → plan → build → verify → review → ship 的流水線推進，每個階段（Stage）皆由全新的 Subagent 獨立執行。

## 核心理念

- **介面與實作分離**：Plugin 僅規範流水線的流程契約（各階段的輸入與輸出定義）。具體的 Stage Skill 需由專案自行實作於 `.hxde/skills/`；當缺乏標準 Stage Skill 時會直接中斷並提示引導（僅 `spec` 例外，會自動回退至 Plugin 預設）。
- **先分流，後動手**：透過 `/hxde-point` 依據客觀 Rubric 評估複雜度、風險、知識相依性與影響範圍，精準決定任務路由。小修改不用浪費成本跑全套流程，高風險任務也無法繞過 Spec 直接動工。
- **以 Hook 為底層閘門，不依賴 AI 自律**：藉由 `PreToolUse` Hook，在 `points/*.md` 產出前強制阻擋 `Edit` 與 `Write` 動作。這道防線是實作在底層 Harness 上，而不是靠寄望模型會乖乖遵守的 Prompt。
- **階段獨立隔離，工具權限白名單化**：每個標準階段都在全新的 Subagent 中執行，並嚴格限縮工具清單（例如 verify 與 review 無權修改檔案，僅 ship 具備 push 權限）。階段交接一律透過 `handoffs/` 的 Artifact 傳遞。
- **原生內建 Git 生命週期**：Flow-inline 的 `pre-build` 與 `post-build` 會自動建立對應分支，並在 Gate 驗證通過後自動完成 Commit，全程對齊 `git-conventions` 規範。
- **運行足跡追蹤與自我演進**：每次執行皆會寫入 Trace 紀錄至 `.hxde/traces/runs.jsonl`；一般對話結束時也會寫 session trace 到 `.hxde/traces/sessions.jsonl`（由 `hooks/capture-session.sh` 負責）。結合 `/hxde-trigger-dispatch` 將 CI/PR 事件轉為 Flow Intake，透過 `/hxde-hill-climb` 從 Trace 中反思並萃取出系統性缺陷與改進提案，知識缺口則交給 `/memory-engineering` 處理——所有變更一律由人工把關。
- **資料驅動的即時狀態看板**：`.hxde/status.html` 以互動式 DAG 與看板呈現當前所有的 Flow，並在每個 Subagent 結束時由 Hook 自動刷新渲染。這是磁碟真實狀態的機械化投影，絕不允許手動編輯。

## 工作流程

```
/hxde-flow
  │
  ├─ Skill Discovery：掃描 .hxde/skills/，建立 stage → skill 對應表
  │    standard stage：專案必須提供——缺少 → 停止＋引導
  │      （spec 例外：退回 plugin 預設，不停止）
  │    flow-inline stage：專案有就用，沒有就用 plugin 預設
  │
  ├─ /hxde-point（scoring gate）
  │     ↓
  │  PASS-TRIVIAL ──────────────────→ [pre-build] → build(minimal) → [post-build] → done
  │  PASS-DIRECT-BUILD ─────────────→ [pre-build] → build → [post-build] → review-ship
  │  PASS-BUILD-WITH-VERIFY ────────→ [pre-build] → build → [post-build] → verify → [post-build] → review-ship
  │  PASS-SPEC-FIRST → spec → plan → [pre-build] → build(phases) → [post-build] → verify → [post-build] → review → ship
  │
  │  [括號] = flow-inline stage（flow agent 內聯執行）
  │  其餘   = standard stage（每個一個 fresh agent）
  │
  └─ Git 生命週期：
       [pre-build]  — 建立分支，遵循 git-conventions 命名規範
       [post-build] — gate PASS 後自動 commit，遵循 git-conventions 格式
```

## 安裝

### 透過 marketplace

```bash
claude plugin marketplace add https://github.com/huangken8511429/hxde.git
claude plugin install hxde
claude plugin list   # 確認安裝
```

### 本地載入（單次 session）

```bash
claude --plugin-dir /path/to/hxde
```

不需要任何環境變數——閘門、subagent 殼與 hooks 全部隨 plugin 發布（`HXDE_SKIP_POINT_GATE` 與 `HXDE_SKIP_SESSION_CAPTURE` 只作為 escape hatch 存在）。

## 使用方式

```
/hxde-flow  替上傳 API 加上 rate limiting    # 評分、分流、跑完整條流水線
/hxde-point 重整 CSV 匯出的錯誤處理          # 只評分，拿 verdict
```

Ship 之後：

```
/hxde-feedback <你發現的問題>   # 事後回饋，接回原本那次 run
/hxde-hill-climb               # retro：讀累積的 trace，產出改進提案
```

### Weight Class 怎麼選

| Verdict | Weight | 分數 | Agent 數 | 路線 |
|---------|--------|------|---------|------|
| `PASS-TRIVIAL` | **Minimal** | 0-4 | 2 | point → build(+self-review) → commit → done |
| `PASS-DIRECT-BUILD` | **Lightweight** | 5-7 | 3 | point → build → review-ship |
| `PASS-BUILD-WITH-VERIFY` | **Lightweight** | 8-14 | 4 | point → build → verify → review-ship |
| `PASS-SPEC-FIRST` | **Full** | 15-30 | 7+N | point → spec → plan → build(phases) → verify → review → ship |

Weight class 由 point rubric 的分數決定——不靠任何人的直覺。Minimal 從頭到尾只有兩個 agent，小任務跑 point 幾乎沒有成本；Full 則把 build 依 plan 拆成 phase，平行 phase 以 worktree 隔離。

## 架構

```
hxde（本 repo）                               consumer 專案
┌────────────────────────────────────┐     ┌──────────────────────────────┐
│ skills/   流程 skill——同時是       │     │ .hxde/skills/                │
│   使用者入口：                     │     │   ├── my-team-spec/SKILL.md  │
│   /hxde-flow /hxde-point ...       │     │   ├── my-team-plan/SKILL.md  │
│                                    │     │   ├── my-team-build/SKILL.md │
│ agents/   per-stage subagent 殼    │     │   ├── my-team-verify/...     │
│   spec / plan / build / verify /   │     │   ├── my-team-review/...     │
│   review / ship——各附工具範圍      │     │   └── my-team-ship/...       │
│                                    │     │                              │
│ hooks/    PreToolUse, SubagentStop,│     │   # 可選：替換 flow-inline   │
│           SessionEnd               │     │   # 預設                     │
│   require-point.sh  (gate)         │     │                              │
│   auto-commit.sh    (opt-in)       │     │   ├── my-team-pre-build/     │
│   render-status.sh  (看板)         │     │   └── my-team-post-build/    │
│   capture-session.sh (session)     │     │                              │
│                                    │     │                              │
│ scripts/  lint-plugin.sh、         │     │ .hxde/knowledge/   (可選)    │
│           render_status.py         │     │ .hxde/evals/       (可選)    │
│ .github/workflows/  CI lint        │     │ points/    /flow runtime     │
│ .hxde/evals/  dogfood eval cases   │     │ handoffs/  /flow runtime     │
└────────────────────────────────────┘     └──────────────────────────────┘
  流程骨架 + 契約 + harness 強制              consumer 的 stage skill +
                                             工作檔
```

Stage 分類（standard / plugin-default / flow-inline）、各 stage 工具範圍與完整契約索引見 [docs/architecture.md](docs/architecture.md)。專案如何撰寫自己的 stage skill 見 [docs/consumer-guide.md](docs/consumer-guide.md)。

## 強制機制

安裝 hxde 後，流程契約在 runtime 是強制的，不是建議性的：

- **Point gate**（`PreToolUse`）——`hooks/require-point.sh` 在 `points/*.md` 報告存在前 block `Edit` / `Write` / `MultiEdit` / `NotebookEdit`。只在已啟用 hxde 的專案（存在 `.hxde/` 或 `points/` 目錄）生效；內建自我保護路徑與 escape hatch。
- **Auto-commit**（`SubagentStop`，opt-in）——`hooks/auto-commit.sh` 只在 flow 寫入 `mode: "hook"` marker 時接管 post-build commit；否則由 flow-inline skill 處理。
- **狀態看板**（`SubagentStop`）——`hooks/render-status.sh` 在每個 subagent 結束後重渲染 `.hxde/status.html`；非 hxde 專案靜默 no-op。
- **Session capture**（`SessionEnd`）——`hooks/capture-session.sh` 在每個 session 結束時把失敗訊號記到 `.hxde/traces/sessions.jsonl`；只在存在 `.hxde/` 目錄時生效、永遠 exit 0，可用 `HXDE_SKIP_SESSION_CAPTURE=1` 或 `.hxde/skip-session-capture` 跳過。

觸發範圍、自我保護路徑、escape hatch 與 auto-commit marker schema：[docs/hooks.md](docs/hooks.md)。

## 輔導工具

三個輔導工具與 `/hxde-flow` 完全解耦——只輸出 ✅ / 🟡 / 💡 三段式建議、不寫機器 verdict、不阻擋任何流程：

| 工具 | 看什麼 | 觸發者 | 文件 |
|------|--------|--------|------|
| `/hxde-skill-audit` | SKILL.md 靜態結構（L1+L2） | RD | [docs/tools/skill-audit.md](docs/tools/skill-audit.md) |
| `/hxde-skill-eval` | Skill 真實執行行為（L4） | RD | [docs/tools/skill-eval.md](docs/tools/skill-eval.md) |
| `/hxde-audit-requirement-{backend,frontend}` | PM 需求單可譯性 | PM / TL | [docs/tools/audit-requirement.md](docs/tools/audit-requirement.md) |

## 文件

| 文件 | 內容 |
|------|------|
| [docs/architecture.md](docs/architecture.md) | Plugin 結構、stage 分類、weight class 詳解、flow 路由、參考文件索引 |
| [docs/consumer-guide.md](docs/consumer-guide.md) | 提供 stage skill、專案知識庫、輔導工具 |
| [docs/hooks.md](docs/hooks.md) | Point gate、auto-commit marker schema、狀態看板、Session Capture |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 修改 plugin 本體：設定分層、本地 lint、CI、dogfood evals |
| [skills/README.md](skills/README.md) | 隨附的 Skill Engineering 工具組 |

## License

MIT——宣告於 [`.claude-plugin/plugin.json`](.claude-plugin/plugin.json)。
