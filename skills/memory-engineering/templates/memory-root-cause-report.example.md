# 記憶根因報告：部署記憶失準與重複教訓整理

## 範圍與來源

- 本次需求: 部署相關的記憶常讓 agent 去找不存在的回滾文件，而且「Edit 前未先 Read」的錯誤一再發生，請整理記憶並處理重複的教訓。
- 處理專案: `/tmp/hxde-fixture-project`
- knowledge-gap 提案: `.hxde/hill-climb/proposals/` 內 1 筆（agent 不知道部署腳本的回滾方式）

| 來源 | 類型 | 紅區? | 判定理由 |
|------|------|-------|---------|
| `~/.claude/projects/-tmp-hxde-fixture-project/memory/MEMORY.md` | memory_index | 否 | auto memory 索引檔，非 git 追蹤的團隊檔案 |
| `~/.claude/projects/-tmp-hxde-fixture-project/memory/*.md`（5 檔） | memory | 否 | auto memory 記憶檔，非 git 追蹤的團隊檔案 |
| `/tmp/hxde-fixture-project/CLAUDE.md` | claude_md | 是 | git ls-files --error-unmatch 命中：git 追蹤的團隊檔案 |
| `~/.claude/reference/lessons.md` | lessons | 是 | append-only 教訓檔：既有條目屬紅區，檔尾追加新條目不屬紅區 |

## 體檢摘要

- 執行指令: `uv run "${CLAUDE_PLUGIN_ROOT}/skills/memory-engineering/scripts/audit_memory.py" --memory-dir ~/.claude/projects/-tmp-hxde-fixture-project/memory --claude-md /tmp/hxde-fixture-project/CLAUDE.md --lessons ~/.claude/reference/lessons.md --project-root /tmp/hxde-fixture-project`
- 失效引用 `broken_refs`: 2（memory/deploy-flow.md 與 CLAUDE.md 都引用 `docs/rollback-guide.md`）
- 重複候選 `duplicate_candidates`: 1
- 過期候選 `stale_candidates`: 1
- 索引不一致 `index_mismatch`: 2（missing_file 1、unindexed_file 1）
- 可升級教訓群 `promote_candidates`: 1（3 條）
- 待處理教訓 `pending_lessons`: 4（超過門檻: 否，門檻 15）

## 預期 vs 現況

- 預期: 部署相關記憶只指向實際存在的腳本與文件；索引和記憶檔一一對應；重複發生 3 次以上的教訓已升級成強制機制，不再靠 agent 自己記得。
- 現況: 兩處記憶指向已刪除的 `docs/rollback-guide.md`；索引列了已移除的 `old-packaging.md`，卻漏列 `release-checklist.md`；「Edit 前未先 Read 目標檔」在教訓檔出現 3 次，都沒有升級。

## 落差與根因

- 落差: agent 照記憶去讀不存在的回滾文件，每次都要重新摸索；同一個操作失誤反覆出現，教訓只被記下，沒有轉成任何機制。
- 根因: 回滾文件在 2026 年重構時刪除並改寫進 `scripts/deploy.sh` 的說明，但記憶與 CLAUDE.md 沒有跟著更新；教訓檔沒有升級流程，出現次數再多也只停留在文字紀錄。

## 處置表

| # | 來源檔 | 條目 | 發現類型 | 處置 | 紅區? | 具體改動 | 證據 |
|---|--------|------|---------|------|-------|---------|------|
| 1 | `memory/deploy-flow.md` | 部署流程 | 失效引用 | `consolidate` | 否 | 把 `docs/rollback-guide.md` 改為 `scripts/deploy.sh --rollback` 的說明 | broken_refs[0] |
| 2 | `memory/MEMORY.md` | 舊版打包筆記 | 索引指向不存在的檔 | `prune` | 否 | 刪除 `old-packaging.md` 索引行 | index_mismatch[0] missing_file |
| 3 | `memory/MEMORY.md` | 發版檢查清單 | 檔案未列入索引 | `consolidate` | 否 | 補一行 `- [發版檢查清單](release-checklist.md) — 發版前的人工確認項目` | index_mismatch[1] unindexed_file |
| 4 | `memory/deploy-notes.md` | 部署指令備忘 | 重複候選（不成立） | `keep` | 否 | 無 | duplicate_candidates[0]（同一路徑: scripts/deploy.sh） |
| 5 | `memory/temp-test-account.md` | 測試帳號設定 | 過期候選 | `prune` | 否 | 刪除整個記憶檔與索引行 | stale_candidates[0]（2025-03-01、暫時） |
| 6 | `/tmp/hxde-fixture-project/CLAUDE.md` | 部署 | 失效引用 | `consolidate` | 是 | 第 12 行改為「回滾請執行 `scripts/deploy.sh --rollback`」 | broken_refs[1] |
| 7 | `~/.claude/reference/lessons.md` | Edit 前未先 Read 目標檔 | 可升級教訓群 | `promote` | 否（檔尾追加） | 檔尾追加「## 2027-01-01 已升級：Edit 前未先 Read 目標檔」 | promote_candidates[0]（size 3） |

### 候選判定理由

- 第 4 列: 不是真重複。`deploy-flow.md` 記的是部署步驟，`deploy-notes.md` 記的是腳本參數，只是都引用 `scripts/deploy.sh`；合併會讓參數說明埋進步驟裡，保留兩條。
- 第 5 列: 真過期。內文寫「暫時使用共用測試帳號」，最後更新日 2025-03-01 已超過 180 天，使用者確認正式帳號已在 2026 年開好。
- 第 7 列: 3 條的情境都是對既有檔直接 Edit 而失敗，屬同一教訓；次數達門檻 N = 3。

## 升級提案

| # | 教訓群 | 出現次數 | 缺陷類型 | 升級目標 | 交付對象 |
|---|--------|---------|---------|---------|---------|
| 7 | Edit 前未先 Read 目標檔 | 3 | skill-noncompliance（skill 已寫「先 Read 再 Write」但沒做到） | PreToolUse hook：Edit 目標檔未在本 session 讀過就擋下 | 使用者走 `/hxde-flow` |

## 待確認事項

- 第 5 列刪除前，請確認 qa-shared 帳號確實已停用。
- 第 6 列是紅區（git 追蹤的 CLAUDE.md），需要你逐列同意後才會修改。

## 確認欄

- [x] 根因與處置表成立，可以進入落地（未勾選前不修改任何記憶檔）
- 非紅區列勾選: 1、2、3、5、7（使用者回覆「全部照做」）
- 紅區列不適用概括同意；每一列都要先看過 diff，再點名列號或內容同意後才修改。

### 紅區逐列同意紀錄

| # | 目標檔 | 展示過的 diff | 使用者同意原文 | 狀態 |
|---|--------|--------------|---------------|------|
| 6 | `/tmp/hxde-fixture-project/CLAUDE.md` | 第 12 行「請看 `docs/rollback-guide.md`」→「回滾請執行 `scripts/deploy.sh --rollback`」 | 「第 6 列也同意，照這個 diff 改」 | 已修改 |
