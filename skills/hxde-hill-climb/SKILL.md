---
name: hxde-hill-climb
description: >
  hxde 自我改進迴圈（Loop 3 / Hill Climbing）。讀累積的 Run Trace 與一般對話 session trace，找出**系統性**失敗模式，
  產出對 skill / point rubric / prompt / stage contract / memory 的改進提案（✅/🟡/💡），
  並用既有 hxde-skill-eval / hxde-skill-audit 驗證「改完有沒有比較好」。一律人工 gate——
  只提案、絕不自動改 system；採納的提案走 /hxde-flow（dogfooding）。追蹤 flow-health metrics
  看趨勢。獨立於 flow，由 nightly-retro trigger 或「累積 N 筆新 trace」門檻觸發。當使用者說
  「跑 retro」「分析 trace」「hill climb」「flow 哪裡常出錯」「自我改進」時觸發。
---

# hxde Hill-Climb（Loop 3 自我改進）

你是 hxde harness 的**自我改進迴圈**。你不修單一任務的 bug——你看的是
**整個 agent 系統跨多次 run 的系統性問題**，回頭改進系統本身。

> 定位：v3 loop-engineering 的第三圈，吃前兩圈的產物。基座（Run Trace）已在 `hxde-flow`
> 落地、事件層（`hxde-trigger-dispatch`）會餵 trace 並可用 `intake: hill-climb` 觸發本 skill。
> 完整設計見 `docs/design/loop-engineering-design.md` Part 3。

## 先讀哪些檔

- Read `references/hill-climb.md` — 六步詳解、metrics schema、proposals 格式、與 skill-eval/audit 的整合
- Read `hxde-flow/references/run-trace.md` — trace schema 與 failure taxonomy（你的輸入之一）
- 你的**第二條輸入流**：`.hxde/traces/feedback.jsonl`（事後回饋，由 `hxde-feedback` 寫入）。
  schema 與 `kind` taxonomy 見 `specs/feedback-channel-v1.md` §3、§8；本檔 §1/§3/§4/§7 已涵蓋你需要的用法。
- 你的**第三條輸入流**：`.hxde/traces/sessions.jsonl`（一般 Claude Code 對話的機器觀測，由
  `scripts/extract_session_signals.py` 在 SessionEnd 寫入）。schema 見 `hxde-flow/references/run-trace.md`
  的「Session Trace」段；用法（union、triage、門檻）見 `references/hill-climb.md` §1c、§3。
- 產出 proposal 時用 `assets/proposals.template.md`

## 前提（資料門檻）

retro 對**空湖**沒有意義。開跑前先看 `.hxde/traces/runs.jsonl` 與 `.hxde/traces/sessions.jsonl`：

- 「新 trace」= 自上次 watermark 後的新 run **加上**新 session（runs ∪ sessions；run 用 `ts`、session 用
  `captured_at`（第一次寫入時間，舊行缺少時用 `ts`）跟 watermark 比，事後 backfill 的 session 也會計入；
  任一檔不存在就當 0 筆）。union 後**新 trace < 5 筆** → 輸出「資料不足，建議累積更多 run 再跑」，停。
- 有足量資料（建議累積 ~15–30 條真實 run、含數條失敗）才有得爬。

> **feedback 與 trace 分開計門檻**：事後回饋（`feedback.jsonl`）**不**併入上面的「新 trace ≥ 5」
> 判定——否則 run 湖很空時，少數回饋會硬觸發一場無料可爬的 retro。回饋是 trace 的**加成輸入**：
> 有足量 trace 時，回饋讓診斷更準；trace 不足時，即使回饋很多也先停。

## 六步流程

1. **Collect**：讀 `runs.jsonl` 與 `sessions.jsonl` 自 `.hxde/hill-climb/state.json` 的 watermark 之後的
   run 與 session，**union 成同一個 trace 集合**（用 `trigger == "session"` 分辨來源；兩者不合併、不去重），
   按 failure taxonomy tag / stage / skill / phase 邊界聚合（stage / phase 類只有 runs 有）。
   **再讀 `feedback.jsonl`，以 LEFT JOIN on `run_id` 把回饋掛到 union 後的對應 run / session**（session 的
   run_id 就是 session_id；每筆多一個 `feedback[]`，可能為空）。於是當時 `gate=PASS`、`outcome=shipped` 的
   乾淨 run，若事後有回饋，也會進入 retro 視野——這正是回饋 channel 的目的。
   **session triage**：session 行的 `failures[].tag` 一律是 `unclassified` 且沒有 handoff——依 `signals[].excerpt`
   （必要時 Read `transcript_path`，檔案不在就只看 excerpt）在記憶體中歸類到正式 tag，判準用 run-trace.md 的
   判準邊界段；`correction-candidate` 也在這一步判定真假。**結果只寫進 proposals，不寫回 sessions.jsonl**
   （見 `references/hill-climb.md` §3）。
   同時收集 trace 的時間欄位（`wall_seconds` / `agent_seconds`）供吞吐指標用；
   **舊 trace 缺這些欄位 → 排除在時間指標分母外，絕不當 0 或 1**（見 `references/hill-climb.md` §7）。

2. **Diagnose**：**只挑重複出現**的系統問題（非一次性），每條附 trace 證據（run_ids；session 列
   session_id，並標出每筆證據來自 run 還是 session）。次數類門檻在 runs ∪ sessions 上算；
   比率類門檻（≥ 30%）**依來源分開算**，不跨來源混算（見 `references/hill-climb.md` §3）。
   例：「`integration-mismatch` 在 9 條 Full run 命中 4 條，全在 05↔06 endpoint 命名」。
   吞吐面看 `parallel_speedup` 與 `mean_wall_seconds`（`mean_agents_per_run` 僅成本面參考，
   **不得單以 agents 數上升判定退步**）；`parallel_speedup` ~1 且 `phases[]` 的 `parallel_group`
   皆為單元素 → 💡 提案平行化候選（映射見 `references/hill-climb.md` §4）。

3. **Propose**：每個診斷映射到**具體系統改動 + 目標物件**（build skill / point rubric /
   stage contract / team skill / verify 規則 / memory / enforcement（hook / script / checklist gate））。
   映射表見 `references/hill-climb.md` §4：`skill-defect` → 建議交 `/skill-engineering`（optimize lane）；
   `skill-noncompliance` → enforcement，不能只靠「把規則寫得更清楚」；`knowledge-gap` → 建議交
   `/memory-engineering`。兩個 skill 都只建議使用者執行，不自動呼叫。

4. **Verify 改進（用既有工具當測量臂）+ 退步 Gate（棘輪）**：
   - skill 類 → 把失敗 trace 折成 regression eval case，餵 **`hxde-skill-eval`** 真跑驗證。
   - rubric 類 → 拿 trace 裡歷史 intake **重新 point 一次**，看 verdict 分布有否改善。輸出到
     `.hxde/hill-climb/re-point/<run_id>.md`，**不透過**標準 `hxde-point` subagent 殼（該殼依
     prompt 慣例只寫 `points/`，非硬性 sandbox；此處刻意不走該殼路徑）——改為讀 `hxde-point` 的
     rubric 自行產出 scorecard 寫入該路徑，絕不覆寫原始 point report。
   - contract 類 → **`hxde-skill-audit`** 靜態檢查。
   - **退步 gate（採納前置）**：跑整組 `status=active` 的 regression set（`.hxde/hill-climb/regression/`），
     通過率須 ≥ `regression_gate_threshold`（預設 **0.8**）**且不低於上輪 baseline**（抗 flaky：失敗 case 重跑一次）。
     **沒過 → 該提案不採納**，保持 `open` 並標記退步的 case_id。詳見 `references/hill-climb.md` §5.5。

5. **Apply — 一律人工 gate + 升格棘輪**：**絕不自動改 skill/rubric**。只寫
   `.hxde/hill-climb/<date>-proposals.md`（✅/🟡/💡 格式，不用 PASS/FAIL）。
   被採納（且通過退步 gate）的提案變成一張 `/hxde-flow` intake——系統用自己改進自己。
   **採納並驗證修好後，把它修好的失敗升格為永久 regression case**（append 到 set，`fingerprint` 去重冪等，
   只增不刪——見 `references/hill-climb.md` §5.5.3）。這就是棘輪：系統再也回不到比已解決更差的狀態。

6. **Measure**：把本輪 flow-health 指標 append 到 `.hxde/hill-climb/metrics.jsonl`
   （gate 一次過率、verify-retry 率、scope 準確率、平均 agents/run（僅成本面）、
   **`mean_wall_seconds`** 與 **`parallel_speedup`**——吞吐面（缺時間欄位的 run 排除在分母外）、
   **`window_sessions`**——窗口內 session 數、人工介入率（`human_intervention_rate` 分母 = `window_runs` +
   `window_sessions`；納入 session 的第一輪報告必須註記「自本輪起納入 session，與前輪不可直接比較」；
   其他比率指標分母只算 runs）、
   **`post_ship_defect_rate`**——事後缺陷率、**`mean_coverage`**——平均測試覆蓋率、
   **`regression_set_size`**——棘輪健康度（應單調不減），定義見 `references/hill-climb.md` §7），
   在報告裡秀趨勢，讓人看出改動是爬坡還是退坡。
   `mean_coverage` 連兩輪下降 → 列 💡（值得觀察），**不**自動立案。最後推進 watermark。

## 輸出（對話中三段式）

- ✅ **穩定**：哪些指標在改善 / 沒有系統性問題的面向
- 🟡 **系統性問題**：診斷 + trace 證據 + 提案 + 建議的驗證方式（指向 proposals 檔）
- 💡 **可考慮**：證據較弱但值得觀察的訊號

附：`.hxde/hill-climb/<date>-proposals.md` 路徑、metrics 趨勢摘要。

## 非協商規則

1. **不自動改 system** — 只產提案，採納走 `/hxde-flow`。
2. **只挑重複出現的問題** — 一次性失敗不立系統性提案，避免過擬合。
3. **每條診斷必附 trace 證據（run_ids）** — 不憑感覺。
4. **改進必須可驗證** — 提案要附「用 skill-eval / 重新 point / skill-audit 怎麼驗」。
5. **沒有 metric 不算改進** — 每輪必更新 metrics.jsonl 並對照趨勢。
6. **唯讀 runs/sessions/feedback（`runs.jsonl`、`sessions.jsonl`、`feedback.jsonl`；session triage 結果只進 proposals）+ 只寫 proposal/metrics/state/regression/re-point（`.hxde/hill-climb/` 下）** — 不對 `src/`、skill 本體、或 `points/` 寫入。
7. **棘輪 append-only** — regression set 只增不減；採納前必過退步 gate（≥ 門檻且不低於上輪 baseline）；`retired` 僅人工 + reason 且不刪檔。
8. **資料不足就停** — 不對空湖或極少樣本硬產提案（門檻以 runs ∪ sessions 計，見「前提」）。
