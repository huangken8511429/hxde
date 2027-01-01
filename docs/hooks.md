# Hooks 機制

Plugin 透過兩條 harness hook 把流程契約落到 runtime 強制：一條檢查事前（point gate），一條接管事後（auto-commit）。另有兩條非強制 hook：`SubagentStop` hook（`hooks/render-status.sh`）負責重渲染狀態看板，見下方「狀態看板」一節；`SessionEnd` hook（`hooks/capture-session.sh`）在一般對話結束時記錄 session trace，見下方「Session Capture」一節。四條都列在 `hooks/hooks.json`。

## 1. Point Gate（強制，always-on）

安裝本 plugin 後，**任何程式碼變更都必須先跑 `/hxde-point`**。
這條規則由 `PreToolUse` hook `hooks/require-point.sh` 執行：
找不到 `points/*.md` 時，hook 會 block `Edit` / `Write` / `MultiEdit` / `NotebookEdit` tool。

**觸發範圍**：只在 cwd 是 hxde 專案（有 `.hxde/` 或 `points/`）時生效，不會干擾未啟用 hxde 流程的其他專案。

**自我保護路徑（永遠放行，避免使用者在 hook 出狀況時被鎖死）**：

- `hooks/**`（gate 機制本身）
- `.claude-plugin/**`（plugin manifest）
- `commands/**`（slash command 入口）
- `.claude/**`（harness settings）
- `.hxde/**`（專案設定、escape marker、knowledge、evals）
- `points/**`、`handoffs/**`（評分與交接 artifact）

> v1 known gap：`agents/**` 與 `scripts/**` 尚未列入自我保護清單。修改這兩處時若沒 point report 仍會被 block，請走 escape hatch 暫時繞過。下個 minor revision 會補上。

**Escape Hatch**：

```bash
# 方式 A：env var（單一 session）
export HXDE_SKIP_POINT_GATE=1

# 方式 B：marker file（持久於專案）
mkdir -p .hxde && touch .hxde/skip-point-gate
```

濫用 escape hatch 等於放棄 point gate；建議只在已明確判斷不需要分流時使用。

## 2. Auto-Commit（選用，opt-in via marker）

`SubagentStop` hook `hooks/auto-commit.sh` 是 `hxde-post-build` skill 的替代路徑——對於想要「subagent 結束 → 自動 commit」嚴格綁定的專案，可以改走 hook 模式。**預設不啟用**：flow agent 沒寫 marker，hook 就 no-op，由 flow-inline post-build skill 處理。

啟用方式：flow agent 在 spawn standard stage subagent **之前**寫入 `.hxde/.flow-context.json`：

```json
{
  "mode": "hook",
  "triggering_stage": "build-phase-05",
  "slug": "<slug>",
  "branch_name": "feature/...",
  "ticket": "",
  "phase_number": "05",
  "parallel_phases": 3,
  "expires_at": "2026-05-13T15:00:00Z"
}
```

（`parallel_phases` 為選填，僅在平行 phase 情境寫入，見下方說明。）

Hook 行為：

1. 讀 marker → `mode != "hook"` 或 marker 不存在 → no-op
2. `expires_at` 過期 → 清除 marker，no-op
3. `parallel_phases` > 1 → no-op（commit 讓位給 flow 層，見下方說明）
4. 找對應 handoff（`handoffs/<slug>-build.md` 等）
5. handoff 的 `## Gate Verdict` 不是 PASS → no-op
6. PASS → `git add -A && git commit`（不 push、不 amend、不 rebase）
7. 刪掉 marker（避免重複觸發）

Marker schema 與 mode 選擇建議詳見 `skills/hxde-flow/references/flow-context.md`。

> 平行 phase：marker 有選填欄位 `parallel_phases`（flow 在同時 spawn >1 個 phase agent 前寫入）。值 >1 時 hook 不 commit，log「parallel phase mode — commit deferred to flow」後讓位給 flow 層「全部 phase 完成 → conflict check → 依序 commit」；序列情境（欄位不存在、0 或 1）行為不變。worktree 平行模式下主樹 marker 照寫 `parallel_phases` 當保險；worktree 內沒有 marker（untracked 不跟隨 worktree），hook 自然 no-op，per-phase commit 由 phase agent 在 worktree 分支自己做。

## 3. 狀態看板（Status Dashboard）

打開 **`.hxde/status.html`** 就能看到目前所有 flow 的進行狀況：每個
`plans/<slug>/` 一個 section（DAG 依賴圖 SVG、todo/doing/done 三欄看板、
gate verdict 表），加上最近 10 筆歷史 run。頁面每 5 秒自動重新載入
（inline JS），支援亮／暗主題，完全 self-contained（無任何外部資源，
`file://` 直開即可用）。

看板是互動式的：點任一 DAG 節點或看板卡片（滑鼠或 Tab + Enter）會開啟
側邊詳情面板——狀態、depends_on／被依賴（可點跳轉）、claim owner、gate
verdict、phase 卡原文與對應 mini-handoff 的 Files Changed / Risks 摘要；
同時該節點的上下游邊與相鄰節點會高亮、其餘淡化。Esc 或點遮罩關閉；
面板開啟期間自動重載暫停（頁角顯示 auto-refresh paused），關閉後恢復。
所有詳情資料都在渲染時嵌入頁面（JSON blob），開啟面板不會讀任何檔案。

- **產生時機**：`SubagentStop` hook（`hooks/render-status.sh`）在每個
  subagent 結束後自動重渲染；渲染失敗不會中斷 hook chain。
- **手動產生**：
  ```bash
  python3 scripts/render_status.py .   # 輸出到 .hxde/status.html
  ```
- **核心原則——機械投影，勿手編**：看板是
  `plans/*/plan.md` frontmatter（DAG）、`plans/*/todo|doing|done/`
  （phase 狀態唯一真相）、`handoffs/<slug>-*.md`（gate verdict）、
  `.hxde/.flow-context.json`（當前 stage）、`.hxde/traces/runs.jsonl`
  （歷史 run）的**純函數**，由 `scripts/render_status.py` 唯讀產生。
  任何手動編輯都會在下次渲染被整頁覆蓋；看板不對就修狀態或修 script，
  不准改 HTML。

## 4. Session Capture（自動，always-on）

`SessionEnd` hook `hooks/capture-session.sh` 在每個 Claude Code session 結束時，
從 transcript 萃取失敗訊號（user interrupt、hook denial、tool error、compaction、
API error，以及標 `candidate: true` 的糾正候選句），寫成一行 session trace。
這讓沒有跑 `/hxde-flow` 的一般對話也能被 `/hxde-hill-climb` 看見，
knowledge-gap 類的結論再交給 `/memory-engineering` 處理。
Hook 本身是薄殼，萃取邏輯都在 `scripts/extract_session_signals.py`。

**觸發範圍**：只在 cwd 有 `.hxde/` 目錄時寫入，其他專案完全不受影響。
這點和 §1 point gate 不同：point gate 認 `.hxde/` **或** `points/`，
session capture **只認 `.hxde/`**，不認 `points/`。理由是 capture 要寫進
`.hxde/traces/`，不應該替只有 `points/` 的專案憑空建立 `.hxde/` 目錄。

**寫入位置**：`.hxde/traces/sessions.jsonl`，一個 session 一行，以 `run_id`
（= session id）upsert——同一個 session 重跑只會留一行。欄位 schema 見
`skills/hxde-flow/references/run-trace.md` 的「Session Trace」段。

**Escape Hatch**（照評估順序）：

```bash
# 方式 A：env var（單一 session）
export HXDE_SKIP_SESSION_CAPTURE=1

# 方式 B：marker file（持久於專案）
mkdir -p .hxde && touch .hxde/skip-session-capture
```

萃取器寫入前會再檢查一次 `.hxde/skip-session-capture`，
所以手動跑 backfill 時 marker 一樣有效。

**安全降級**：hook 永遠 exit 0，也不輸出 stdout，不會卡住或弄髒 session 結束畫面。

- 沒有 `python3` → exit 0，本次不記錄。
- 沒有 `jq` → cwd 改用 `$PWD`（萃取器會再從 stdin 讀 cwd）。
- 找不到萃取器 script → exit 0，本次不記錄。
- 萃取失敗 → stderr 印一行 `hxde capture-session: extraction failed (non-fatal)`，仍然 exit 0。
- 萃取器有自己的時間預算（`--deadline-seconds`，預設 8 秒），超時就放棄本次寫入。

**Backfill（補登既有 transcript）**：

```bash
uv run scripts/extract_session_signals.py --backfill ~/.claude/projects/<encoded-cwd> --cwd .
```

只處理該目錄**第一層**的 `*.jsonl`（不遞迴進 subagent 子目錄），最後在 stdout 印一行摘要
`{"processed":N,"written":M,"skipped":K}`。其他選項：`--transcript <path> --cwd <dir> [--session-id <id>]`
處理單一檔案；`--dry-run` 只印出會寫的行，不寫檔。完整說明見 `--help`。

backfill 可以在任何時候跑：每一行帶 `captured_at`（該 session 第一次寫入的時間），hill-climb 用它
跟 watermark 比，所以 retro 之後才補登的舊 session 也會進下一輪的窗口；同一個 session 重跑時
`captured_at` 不變，不會被重複計入。

**隱私**：trace 只存訊號的 excerpt，每段最多 200 字元，先去敏再截斷。會換成 `[REDACTED]` 的樣式：
`password` / `secret` / `token` / `api_key` / `access_key` / `private_key` / `credential` 這類 key 的值
（`key=value`、`key: value`、JSON 的 `"key": "value"`，含 `AWS_SECRET_ACCESS_KEY`、`AWS_ACCESS_KEY_ID`）、
`Authorization:` 標頭與 `Bearer <token>`、PEM 私鑰區塊（`-----BEGIN … PRIVATE KEY-----`）、
`github_pat_…`、`ghp_…` / `gho_…`、`xox[baprs]-…`、`sk-…`、`AKIA…`。這只是基本防護，不保證抓到所有機敏資料。

**gitignore 提示**：session trace 可能含對話片段，consumer 專案請在 `.gitignore` 加 `/.hxde/traces/`，不要把 trace commit 進 repo。
extractor 第一次寫入時，若 `.hxde/traces/.gitignore` 不存在，會自動建立一份（內容 `*`）作為保底；已存在就不動。
