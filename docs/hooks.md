# Hooks 機制

Plugin 透過兩條 harness hook 把流程契約落到 runtime 強制：一條檢查事前（point gate），一條接管事後（auto-commit）。另有一條非強制的 `SubagentStop` hook（`hooks/render-status.sh`）負責重渲染狀態看板，見下方「狀態看板」一節。三者都列在 `hooks/hooks.json`。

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
