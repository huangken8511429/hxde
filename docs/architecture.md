# hxde 架構與 Stage 契約

本文是 plugin 結構、stage 分類、weight class 與流程編排的完整工程說明
（原為 README 的「Plugin 結構」「Stage 分類」「Weight Class」「流程概覽」等節）。
門面版說明見 [README](../README.zh-TW.md)。

## Plugin 結構

Plugin 透過 Claude Code 的 manifest 入口（`skills` / `commands` / `agents` / `hooks`）發布功能。

### Skills（流程邏輯）

| Skill | 類型 | 可替換？ | 說明 |
|-------|------|---------|------|
| **hxde-flow** | 編排器 | 否 | 單一入口流程編排器，串接所有階段 |
| **hxde-point** | 閘門 | 否 | 需求評分與分流（決定是否需要走 spec） |
| **hxde-core** | 參考庫 | — | 共用參考庫（Reconciler Contract、Skill 模板等） |
| **hxde-spec-default** | standard-with-plugin-default | 是（有預設） | 專案未提供 `stage: spec` skill 時的 plugin 預設；薄殼，指向 hxde-core 的 spec pack。`user-invocable: false`——只由 flow 在 resolution 退回時載入，不供使用者直接呼叫 |
| **hxde-pre-build** | flow-inline | 是（有預設） | Build 前自動建立 Git 分支 |
| **hxde-post-build** | flow-inline | 是（有預設） | Build/Verify 通過後自動 Git commit |
| **hxde-skill-audit** | 輔導工具 | — | 使用者主動觸發的 skill 品質健檢（L1+L2 靜態，獨立於 flow） |
| **hxde-skill-eval** | 輔導工具 | — | L4 動態 eval runner — 對 skill 跑 case，捕捉真實行為（獨立於 flow） |
| **hxde-audit-requirement-backend** | 輔導工具 | — | PM 需求文件「後端視角」可譯性審計（獨立於 flow，PM/TL 主動觸發） |
| **hxde-audit-requirement-frontend** | 輔導工具 | — | PM 需求文件「前端視角」可譯性審計（獨立於 flow，PM/TL 主動觸發） |
| **hxde-trigger-dispatch** | 事件層（Loop 2b） | — | 事件驅動觸發層：輪詢 CI / PR review / cron / inbox，命中時製造 intake 呼叫 `/flow`（不繞過 point） |
| **hxde-hill-climb** | 自我改進（Loop 3） | — | 讀 Run Trace 找系統性失敗模式，產出改進提案（人工 gate，整合 skill-eval/audit 驗證） |
| **hxde-feedback** | 事後回饋 channel | — | 使用者在 flow 或一般對話 session 結束後補記問題，append 到 `.hxde/traces/feedback.jsonl` 接回原 run，供 hill-climb 讀取 |
| **git-conventions** | 參考庫 | — | Git 分支命名與 commit message 規範 |

### 使用者入口（Slash Commands）

以下入口是 user-invocable 的 plugin skills，由 harness 以 slash command 形式路由；
若與其他 plugin 衝突，可用 fully-qualified 形式 `/hxde:hxde-flow`。邏輯都在
`skills/<name>/SKILL.md`。

| 入口 | 對應 Skill | 用途 |
|---------|-----------|------|
| `/hxde-flow <request>` | `hxde-flow` | 單一入口流程編排器 |
| `/hxde-point <request>` | `hxde-point` | 需求評分與分流 |
| `/hxde-skill-audit [skill]` | `hxde-skill-audit` | Skill 靜態品質健檢 |
| `/hxde-skill-eval <skill> <case>` | `hxde-skill-eval` | Skill 動態行為評估 |
| `/hxde-trigger-dispatch [once]` | `hxde-trigger-dispatch` | 事件驅動觸發層（Loop 2b），建議搭 `/loop` 持續監看 |
| `/hxde-hill-climb` | `hxde-hill-climb` | 自我改進 retro（Loop 3），讀 trace 產出改進提案 |

`commands/` 目錄另提供一個獨立 command：`/codemap`——一鍵替專案生成 graphify
codemap（自動補齊安裝步驟後 delegate 給 `/graphify` skill）。

### Agents（per-stage tool-scope shells）

Flow agent 啟動 standard stage 時，會以 `Agent(subagent_type: "hxde-stage-<stage>")` 包裝 fresh agent，讓 harness 替每個 stage 強制工具邊界——專案 skill 仍是邏輯來源，subagent 只負責限縮工具範圍。

| Subagent | Stage | 工具範圍 |
|----------|-------|---------|
| `hxde-point` | point | Read / Grep / Glob / Write(`points/`) |
| `hxde-stage-spec` | spec | Read / Grep / Glob / Bash(唯讀 git, diagram CLI) / Write(`specs/` + `handoffs/`) |
| `hxde-stage-plan` | plan | 同 spec，Write 改為 `plans/` + `handoffs/` |
| `hxde-stage-build` | build | 完整 Read / Edit / Write / MultiEdit / Bash / Grep / Glob（commit/push 仍禁） |
| `hxde-stage-verify` | verify | Read / Grep / Glob / Bash(測試) / Write(`handoffs/`)；**禁 Edit** |
| `hxde-stage-review` | review | Read / Grep / Glob / Bash(靜態分析) / Write(`handoffs/`)；**禁 Edit** |
| `hxde-stage-ship` | ship | Read / Grep / Glob / Bash(`git push` / `gh`) / Write(`handoffs/`)；唯一可 push 的 stage |

Subagent description 標註「only via hxde-flow」以避免 main agent 繞過 flow 直接觸發。

### Hooks（harness 強制行為）

| Hook 事件 | 檔案 | 行為 |
|----------|------|------|
| `PreToolUse` (Edit / Write / MultiEdit / NotebookEdit) | `hooks/require-point.sh` | 沒有 `points/*.md` 就 block 編輯——強制執行「先跑 /hxde-point」 |
| `SubagentStop` | `hooks/auto-commit.sh` | 看 `.hxde/.flow-context.json`；`mode: hook` 才接管 commit，否則由 flow-inline post-build skill 處理 |
| `SubagentStop` | `hooks/render-status.sh` | 重新產生 `.hxde/status.html` 狀態看板（機械投影，非強制 hook；無 `.hxde/` 或 `plans/` 時靜默 no-op） |
| `SessionEnd` | `hooks/capture-session.sh` | 一般對話結束時萃取失敗訊號，upsert 一行到 `.hxde/traces/sessions.jsonl`（非強制 hook；只認 `.hxde/`、不認 `points/`；永遠 exit 0；逃生口 `HXDE_SKIP_SESSION_CAPTURE=1` / `.hxde/skip-session-capture`） |

詳細觸發範圍、自我保護路徑與 escape hatch 見 [hooks.md](hooks.md)。

### Loop 資料流

三種 trace 來源都寫進 `.hxde/traces/`，由 `/hxde-hill-climb` 統一讀取，再依失敗的 taxonomy tag 分流到不同的改進管道：

```
flow run ──────────────────────────────→ runs.jsonl     ─┐
一般對話 ──→ SessionEnd hook ──────────→ sessions.jsonl ─┼─→ /hxde-hill-climb
/hxde-feedback（事後補記）─────────────→ feedback.jsonl ─┘        │
                                                                  ├─ skill-defect        → /skill-engineering（修 skill 文字）
                                                                  ├─ skill-noncompliance → enforcement 提案（hook／script／gate）
                                                                  └─ knowledge-gap       → /memory-engineering（寫入或整併記憶）
```

SessionEnd hook 即 `hooks/capture-session.sh`；`runs.jsonl` 與 `sessions.jsonl` 的 schema 見 `skills/hxde-flow/references/run-trace.md`，`feedback.jsonl` 見 `skills/hxde-feedback/SKILL.md`；
分流規則見 `skills/hxde-hill-climb/references/hill-climb.md`。所有提案都只是建議，由使用者決定是否執行。

## Stage 分類

Stage 分**三類**：**Standard Stage**（fresh agent 執行，專案必須提供，缺少 → 停止＋引導）、
**Standard Stage with Plugin Default**（fresh agent 執行，專案優先，缺少 → 退回 plugin 預設、
不停止——**目前只有 `spec`**）與 **Flow-Inline Stage**（flow agent 內聯執行，專案優先，
缺少 → 用 plugin 預設、不停止）。分類的逐字來源是
`skills/hxde-core/references/skill-metadata-spec.md`「Stage 分類」。

### Standard Stage（專案必須提供）

| Stage | 職責 | 執行方式 |
|-------|------|----------|
| **plan** | 將規格轉換為可執行工程計畫 | Fresh agent |
| **build** | 根據計畫執行實作 | Fresh agent |
| **verify** | 驗證 build 產出的正確性 | Fresh agent |
| **review** | 程式碼審查、品質把關 | Fresh agent |
| **ship** | 部署、發布、收尾 | Fresh agent |

### Standard Stage with Plugin Default（專案優先，缺少 → 退回 plugin 預設、不停止）

**目前只有 `spec`**。執行模型與 Standard Stage **完全相同**（fresh agent、產出 handoff
artifact、完整 agent 隔離）——「有 plugin 預設」只改 resolution，不改執行方式、輸入輸出
或 gate 契約。`.hxde/skills/` 有宣告 `stage: spec` 的 skill → 用它，plugin 預設**完全
不被載入**。

| Stage | 職責 | 執行方式 | 缺專案 skill 時 |
|-------|------|----------|----------------|
| **spec** | 需求分析，產出結構化規格 | Fresh agent | 退回 plugin 預設 `hxde-spec-default`，不停止、不引導 |

### Flow-Inline Stage（Plugin 提供預設，專案可選擇性替換）

| Stage | 職責 | 執行方式 |
|-------|------|----------|
| **pre-build** | Build 前建立 Git 分支 | Flow agent 內聯 |
| **post-build** | Gate PASS 後自動 Git commit | Flow agent 內聯 |

| | Standard Stage | Standard with Plugin Default（`spec`） | Flow-Inline Stage |
|---|---|---|---|
| 適用 stage | `plan` / `build` / `verify` / `review` / `ship` | `spec` | `pre-build` / `post-build` |
| 缺少 skill 時 | 停止流程 + 引導 | 使用 plugin 預設（不停止、不引導） | 使用 plugin 預設 |
| 執行方式 | Fresh agent | Fresh agent | Flow agent 內聯 |
| 交接方式 | Handoff artifact | Handoff artifact | Flow context |
| 專案是否必須提供 | 是 | 否（可選替換） | 否（可選替換） |

所有 stage 的契約定義見 `skills/hxde-flow/references/stage-contracts.md`。

## Weight Class（三層分流）

Flow 根據 point 評分自動決定流程重量，避免小任務走過重的儀式：

| Verdict | Weight | 分數 | Agent 數 | 路線 |
|---------|--------|------|---------|------|
| `PASS-TRIVIAL` | **Minimal** | 0-4 | 2 | point → build(+self-review) → commit → done |
| `PASS-DIRECT-BUILD` | **Lightweight** | 5-7 | 3 | point → build → review-ship |
| `PASS-BUILD-WITH-VERIFY` | **Lightweight** | 8-14 | 4 | point → build → verify → review-ship |
| `PASS-SPEC-FIRST` | **Full** | 15-30 | 7+N | point → spec → plan → build(phases) → verify → review → ship |

- **Minimal**：build agent 結束前自帶 self-review checklist，不開 review/ship agent，由使用者自行 push
- **Lightweight**：review + ship 合併為一個 agent
- **Full**：完整流程，build 內部依 plan.md 拆分 phase loop

> **平行 phase 的 worktree 隔離**：Full Weight 平行集 ≥ 2 時，flow spawn phase agent
> 一律帶 `isolation: "worktree"`——每個 phase 在獨立 git worktree 中物理隔離（artifact
> 如 handoff/plans 仍走主樹絕對路徑），收尾無論 gate 結果都 commit 到自己的 worktree
> 分支（FAIL 用 `wip:` 前綴、絕不 merge）並在 mini-handoff 回報 `Worktree Branch:`，
> flow 在主樹按拓撲序 `git merge --no-ff` 合回、成功後 `git branch -d`。安全網共三層：第一層
> ownership violation（對照 touches 宣告）、第二層跨 phase Files Changed 重疊比對、
> 第三層 merge conflict（立即停止、交使用者）。isolation 選項不可用時 fallback 到手動
> `git worktree add .hxde/worktrees/<slug>-<NN> -b hxde/phase/<slug>-<NN>` 協議；
> 連 worktree 都不可用則退回 shared-tree 模式（touches 分區 + conflict detection）。
> 詳見 `skills/hxde-flow/references/phase-orchestration.md`「Worktree 隔離」。

## 流程概覽

```
/flow
  │
  ├─ Skill Discovery：掃描 .hxde/skills/，建立 stage → skill 對應表
  │    Standard stage：專案必須提供，缺少則停止
  │      （spec 例外：缺專案版退回 plugin 預設 hxde-spec-default，不停止）
  │    Flow-inline stage：專案有就用，沒有就用 plugin 預設
  │
  ├─ /point（plugin 內建）
  │     ↓
  │  (scoring gate)
  │     ↓
  │  PASS-TRIVIAL ──────────────────→ [pre-build] → build(minimal) → [post-build] → done
  │  PASS-DIRECT-BUILD ─────────────→ [pre-build] → build → [post-build] → review-ship
  │  PASS-BUILD-WITH-VERIFY ────────→ [pre-build] → build → [post-build] → verify → [post-build] → review-ship
  │  PASS-SPEC-FIRST → spec → plan → [pre-build] → build(phases) → [post-build] → verify → [post-build] → review → ship
  │
  │  [括號] = flow-inline stage（flow agent 內聯執行）
  │  其餘 = standard stage（fresh agent 執行）
  │
  └─ Git Lifecycle:
       [pre-build]  — 建立分支，遵循 git-conventions 命名規範
       [post-build] — gate PASS 後自動 commit，遵循 git-conventions 格式
```

## 內建參考 Skills

本 repo 也包含以下 skills 作為**參考實作範例**。這些不會被 flow 自動使用——專案應將它們作為建立自己 stage skill 的參考：

| Skill | 對應 Stage | 說明 |
|-------|-----------|------|
| **hxde-discovery** | spec | 需求分析（8 步流程，產出 Activity + Feature Files **含 Examples、可執行**）。Step 8 自動 DELEGATE `hxde-form-bdd-analysis` 將 Rules 骨架展開為含 Examples 的 .feature。從 PRD 到 cucumber-ready 一個指令完成。 |
| **hxde-specformula** | plan | 工程計畫產生器（產出 plan.md + Phase 卡片） |
| **hxde-carry-on-engineering-plan** | build | 計畫執行器（human-in-the-loop 逐 Phase 推進） |

另外，repo 還隨附 `hxde-discovery` 的子 skills（`hxde-composition-analysis`、
`hxde-form-activity`、`hxde-form-bdd-analysis`、`hxde-form-feature-spec`），以及一組
獨立的 Skill Engineering 工具（`skill-engineering`、`skill-form-*`、`skill-derive-*`、
`artifact-to-skill-engineering`）——後者的完整說明見 [`skills/README.md`](../skills/README.md)。
另隨附 `memory-engineering`：長期記憶（auto memory、CLAUDE.md、教訓紀錄與 hill-climb 的
knowledge-gap 提案）的盤點、體檢、整併與升級流程，見 `skills/memory-engineering/SKILL.md`。

## 參考文件

> 以下路徑皆相對於 plugin 的 `skills/` 目錄。

| 文件 | 位置 | 說明 |
|------|------|------|
| Stage 編排 | `hxde-flow/references/stage-orchestration.md` | Weight Class 路由與 stage 順序定義 |
| Stage 契約 | `hxde-flow/references/stage-contracts.md` | 每個 stage 的輸入/輸出規格 |
| Phase 編排 | `hxde-flow/references/phase-orchestration.md` | Full Weight 內的 phase loop、平行模式、conflict detection |
| Flow Context | `hxde-flow/references/flow-context.md` | Auto-commit hook 的 `.hxde/.flow-context.json` schema 與 mode 選擇建議 |
| Run Trace 基座 | `hxde-flow/references/run-trace.md` | Run Trace schema + Failure Taxonomy + Handoff GC（v3 Loop Engineering 基座） |
| 事件觸發契約 | `hxde-trigger-dispatch/references/event-triggers.md` | `triggers.yml` schema / source adapter / dedup / autonomy / 輪詢節奏（Loop 2b） |
| 自我改進契約 | `hxde-hill-climb/references/hill-climb.md` | 六步流程 / systemic 判定 / 失敗模式映射 / metrics schema（Loop 3） |
| Skill 元資料規格 | `hxde-core/references/skill-metadata-spec.md` | SKILL.md frontmatter 欄位定義 |
| Index Skill 模式 | `hxde-flow/references/index-skill-pattern.md` | 同 stage 多 skill 的路由規範 |
| Agent Handoff 契約 | `hxde-flow/references/agent-handoff.md` | stage 間的交接格式 |
| Git Lifecycle Hooks | `hxde-flow/references/git-lifecycle-hooks.md` | Git 操作的觸發時機定義 |
| Git 規範 | `git-conventions/SKILL.md` | 分支命名與 commit message 規範 |
| Skill 模板 | `hxde-core/assets/skill-template/SKILL.md` | 一般 skill 起手模板 |
| Index Skill 模板 | `hxde-core/assets/index-skill-template/SKILL.md` | Index skill 起手模板 |
