---
name: memory-engineering
description: 為長期記憶建立工程化的盤點、體檢、整併與升級流程。會先收斂範圍並盤點 auto memory、專案 CLAUDE.md、episodic 教訓紀錄與 hill-climb 的 knowledge-gap 提案，再用唯讀 script 機械體檢失效引用、重複、過期、索引不一致與可升級的教訓群，接著提交根因報告並等待使用者確認；確認後才依確認版整併、刪除或升級，紅區需逐列明確同意，最後重跑體檢驗證。
disable-model-invocation: true
---

# 記憶工程化

盤點、體檢、整併與升級長期記憶時，先用機械體檢取得證據，再由本 skill 判定真偽並寫成根因報告。**未收到使用者對根因報告的確認前，不得修改任何記憶檔**；確認後，紅區列也只有在使用者逐列明確同意、且已看過該列 diff 之後才可以修改，否則只輸出建議改動文字。本 skill 不自行修改任何 skill、hook 或 script 本體，升級只交付提案。

# SOP

## Phase 1 -- 收斂範圍與盤點記憶來源

1. READ 讀取使用者需求，以及（若有）hill-climb proposals 中標為 `knowledge-gap` 的提案，確認本次要處理的專案、記憶範圍與預期產物；若沒有任何 knowledge-gap 提案，就只以使用者需求收斂範圍。
2. THINK 先讀取 `rules/記憶來源盤點與範圍判準.md`，再依四類來源（auto memory 目錄 `~/.claude/projects/<encoded-cwd>/memory/` 的 `MEMORY.md` 索引與各記憶檔、專案 `CLAUDE.md` 與上層目錄的 `CLAUDE.md`、episodic 教訓紀錄例如 `~/.claude/reference/lessons.md`、hill-climb 的 knowledge-gap 提案）列出本次實際存在的記憶來源與對應的 script 參數，替每個來源初判是否紅區；若來源目錄附有自己的維護規則檔（例如 `maintenance.md`），先讀取並沿用它的分級；不存在的來源標為「不存在」並從參數中略過。

## Phase 2 -- 機械體檢

1. DELEGATE 執行 `uv run "${CLAUDE_PLUGIN_ROOT}/skills/memory-engineering/scripts/audit_memory.py" --memory-dir <dir> [--claude-md <file> ...] [--lessons <file>] --project-root <dir>`，取得 JSON 體檢結果並保留原始輸出供 Phase 5 比對；若環境缺少 `uv`，先提示使用者安裝 `uv` 後重跑同一指令；若暫時無法安裝且 `pip` 支援 `--requirements-from-script`，改執行 `python -m pip install --requirements-from-script <script.py>` 後再以 `python <script.py>` 帶同樣參數執行；script 以 exit code 2 結束時，依 stderr 修正參數或路徑後重跑。
2. THINK 依體檢結果的 `sources[].red_zone` 定案紅區清單：script 判為紅區的來源一律是紅區，Phase 1 初判為紅區但 script 判為非紅區的來源仍保守視為紅區；同時記下每個紅區檔目前的修改時間或 git 狀態，作為 Phase 5 回查的基準；`append_allowed: true` 的教訓檔另外保留該列的 `entry_fingerprints` 與 `preamble_sha256`，作為舊條目原文的逐條比對基準。
3. THINK 逐項判讀 `broken_refs`、`duplicate_candidates`、`stale_candidates`、`index_mismatch`、`promote_candidates` 與 `pending_lessons`：script 只列候選，是否為真重複、真過期、真可升級，由本步判定並逐條記錄判定理由與對應的體檢證據。

## Phase 3 -- 根因報告與確認閘門

1. THINK 先讀取 `rules/整併刪除與升級判準.md`，再替 Phase 2 判定成立的每個發現決定處置：`consolidate`、`merge`、`prune`、`promote` 或 `keep`；`promote` 列同時決定升級目標與交付對象。
2. WRITE 先讀取 `templates/memory-root-cause-report.md` 與 `templates/memory-root-cause-report.example.md`，再依骨架複製根因報告結構、參考範例改寫填位符號與具體內容，向使用者提交一份包含範圍與來源、體檢摘要、預期與現況、落差與根因、逐條處置表（每列標出紅區或非紅區、目標檔、具體改動與體檢證據）、升級提案與待確認事項的報告；報告的章節標題、欄位名稱與說明文字皆必須以繁體中文為主。
3. READ 讀取使用者對根因報告的確認或修正意見；未收到確認前停止，不進入 Phase 4，也不修改任何記憶檔；若使用者要求修正，回到本 phase 第 1 步依意見重寫報告後再次等待確認。

## Phase 4 -- 依確認版落地

1. READ 讀取 `rules/紅區需逐列明確同意.md`，確認紅區列的同意條件、概括同意的涵蓋範圍、教訓檔只能追加與備份目錄不刪的限制。
2. THINK 動手前逐列核對：把確認版處置表中每一列要寫入的目標檔，比對 Phase 2 由 `audit_memory.py` 的 `red_zone` 欄位定案的紅區清單；不在清單內的既有檔一律視為紅區，只有在非紅區的 auto memory 目錄內新增檔案才視為非紅區；`append_allowed: true` 的教訓檔，只有「在檔尾追加新條目」的列視為非紅區改動，其餘改動仍屬紅區；核對結果與報告標記不一致時，以紅區清單為準並更新該列標記。
3. WRITE 對確認版中標為非紅區且使用者已勾選的列直接動手；紅區列先逐列展示「目標檔＋具體 diff」，只有使用者針對該列明確同意（點名列號或內容）後才修改該列，並把同意內容記入報告的逐列同意紀錄；使用者只說「全部照做」這類概括同意時，紅區列仍只輸出建議改動文字並逐列詢問。
4. DELEGATE `promote` 列交給對應的工具：升級成 skill 規則時，建議使用者執行 `/skill-engineering`；升級成強制機制時，產出 hook、script 或 checklist gate 的 enforcement 提案寫進報告，由使用者走 `/hxde-flow`；本 skill 不自行修改任何 skill 或 hook。

## Phase 5 -- 驗證

1. DELEGATE 以 Phase 2 的同一組參數重跑 `uv run "${CLAUDE_PLUGIN_ROOT}/skills/memory-engineering/scripts/audit_memory.py" ...`，比對 Phase 2 的保留輸出：已處置的發現必須消失，且沒有新增的 `broken_refs` 或 `index_mismatch`；使用者已明確拒絕或選擇只保留建議文字的紅區列標為已處置（`declined`），其發現仍存在屬預期，不算未消失，也不再重新詢問；若不符合，回到 Phase 4 修正對應的非紅區列，尚未取得使用者答覆的紅區列則重新逐列詢問。
2. DELEGATE 若本次的 promote 或修正有對應的 regression case（位於 `.hxde/hill-climb/regression/` 或 `.hxde/evals/`），執行 `/hxde-skill-eval` 跑那些 case；沒有對應 case 時，在報告中註明「無對應 regression case」。
3. READ 回頭檢查最終結果是否符合本次已載入規則與確認版報告：被修改的紅區檔，每一處改動都對應到一筆使用者逐列明確同意的紀錄；其餘紅區檔與 Phase 2 記下的修改時間或 git 狀態相同，唯一例外是 `append_allowed: true` 的教訓檔：它不以修改時間或 git 狀態判定，改為重跑結果的 `entry_fingerprints` 前 N 筆與 Phase 2 基準逐條相同、`preamble_sha256` 相同、新條目只出現在檔尾，符合即為合法追加、不算違規；備份目錄沒有被刪改；所有報告與樣板衍生內容皆以繁體中文為主；若不符合，立即修正或向使用者回報。
