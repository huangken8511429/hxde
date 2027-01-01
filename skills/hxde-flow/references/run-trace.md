# Run Trace（操作核心）

> v3 loop-engineering 的**共用基座**。事件驅動圈（2b）每跑一次寫一筆 trace；
> 自我改進圈（3）讀 trace 學習。設計脈絡見 `docs/design/loop-engineering-design.md`。
> 治理段、選填時間拓撲細則與 Metrics 蒐集細表在 `run-trace-extensions.md`（按需另讀）。

## 目的

把「整次 `/flow` run 作為一個結果」蒸餾成一筆持久紀錄，取代散落在 `points/`、`handoffs/`、
git log、agent 記憶裡的零碎證據。**Trace = durable**（機器對流程觀測的唯一真相，append-only）；
**Feedback = durable**（`.hxde/traces/feedback.jsonl`，由 `hxde-feedback` 寫入、同為
append-only，以 `run_id` 指回原 run，Loop 3 把兩者 JOIN 起來學習；`run_id` 也可以指向
`sessions.jsonl` 的某筆 session，此時 session 的 run_id 就是 session_id）；
**Session Trace = durable**（`.hxde/traces/sessions.jsonl`，一般 Claude Code 對話的機器觀測，
以 session 為單位覆寫（依 `run_id` upsert），唯一寫入者是 `scripts/extract_session_signals.py`，
見下方「Session Trace」段）；
**Handoff = ephemeral**（stage 間的交接草稿，run 結束即回收，見下方 Retention Policy）。

## 檔案位置

`.hxde/traces/runs.jsonl`——append-only，一行一個 run（JSON Lines）。runtime artifact，
gitignore，consumer 專案本地累積，不進 plugin repo；體積過大時按月 rotate（可選，Step 1 先單檔）。

## Session Trace（`sessions.jsonl`）

本段是 `sessions.jsonl` 的**唯一權威 schema**。它記錄一般 Claude Code 對話（沒有跑 `/hxde-flow`）
的機器觀測，讓 Loop 3 也看得到這類失敗。

**檔案**：`<cwd>/.hxde/traces/sessions.jsonl`，一行一個 Claude Code session（JSON Lines）。
runtime artifact，gitignore，consumer 專案本地累積，不做 rotate。
**唯一寫入者**是 `scripts/extract_session_signals.py`（由 SessionEnd hook 或 backfill 呼叫）。
flow、`hxde-feedback`、`hxde-hill-climb` 一律**不寫**這個檔。

**Schema**（runs.jsonl 的子集加上 session 專屬欄位）。下表沒列出的 runs 欄位——`slug`、`point`、
`weight`、`route`、`stages`——一律**不出現**在 session 行：

| 欄位 | 型別 | 說明 |
|------|------|------|
| `run_id` | string | = Claude Code 的 session_id（UUID）；和 runs.jsonl 的 `<date>-<slug>-<seq>` 格式不會撞 |
| `trigger` | const | 固定寫 `session`（只在本檔使用，**不**加進 runs.jsonl 的 trigger enum） |
| `ts` | string | ISO-8601 UTC；transcript 最後一行帶 `timestamp` 的時間，拿不到就用萃取當下時間 |
| `captured_at` | string | ISO-8601 UTC；這個 `run_id` **第一次**寫入 sessions.jsonl 的時間。重跑同一個 session 時沿用舊值，不更新。hill-climb 用它（不是 `ts`）跟 watermark 比，所以事後 backfill 的舊 session 也會被當成新 trace。extractor_version 1 的舊行沒有這個欄位，消費端改用 `ts` |
| `started_at` | string | 選填；transcript 第一行帶 `timestamp` 的時間 |
| `cwd` | string | 專案根目錄（hook stdin 的 `cwd`，或 backfill 的 `--cwd`） |
| `transcript_path` | string | 原始 transcript 路徑，給 triage 回查用（transcript 可能已經被使用者刪掉，消費端要容錯） |
| `failures[]` | array | `{tag, stage, note}`：每種失敗類訊號**彙整成一筆**；`tag` 固定 `unclassified`，`stage` 固定 `session`，`note` = `<kind> ×<count>: <第一筆 excerpt>`（≤200 字） |
| `human_interventions` | int | = `user-interrupt` 訊號數（只計機械上確定的；`correction-candidate` 要等 triage，不計入） |
| `outcome` | enum | `completed` / `interrupted` / `unknown`（判定規則見下） |
| `signals[]` | array | `{kind, uuid, ts, excerpt, candidate?}`；`excerpt` ≤200 字、已去敏；只有 `correction-candidate` 帶 `candidate: true` |
| `signals_truncated` | bool | 選填；signals 超過上限（每種 kind 50 筆）時寫 `true` |
| `extractor_version` | int | 目前是 `2`（`1` → `2`：新增 `captured_at`、擴充去敏樣式）；transcript 格式適配或 schema 改版時遞增 |

**`signals[].kind` enum**（失敗類 = 會進 `failures[]`）：

| kind | 失敗類？ | 來源 |
|------|:---:|------|
| `user-interrupt` | 是 | 使用者中斷 |
| `hook-denial` | 是 | hook 拒絕 tool call |
| `tool-error` | 是 | tool_result 的 `is_error=true`，而且不屬於 hook-denial |
| `api-error` | 是 | API 錯誤 |
| `compaction` | 否 | 發生 context compaction（只是觀測值，不算失敗） |
| `correction-candidate` | 否 | 疑似使用者糾正，要等 LLM triage |

**`outcome` 判定**（三值 `completed` / `interrupted` / `unknown`）：

- `interrupted`：transcript 最後一則 user 或 assistant 訊息是一個 `user-interrupt` 訊號（session 停在使用者中斷上）。
- `completed`：transcript 可以解析，而且不符合 interrupted。
- `unknown`：transcript 不存在、是空的，或解析出來的行數是 0。

**寫入語意（runs.jsonl append-only 的明文例外）**：

- 每個 `run_id` 最多一行。重跑時以 `run_id` 為鍵**原地取代**那一行：讀全檔，移除同 run_id 的行，
  加入新行，寫到同目錄的暫存檔，再原子 rename。無法解析的既有行原樣保留。取代時沿用舊行的 `captured_at`。
- `.hxde/traces/` 沒有 `.gitignore` 時，extractor 第一次寫入會建立一份（內容 `*`），避免 trace 被 commit；已存在就不動。
- 這是下方非協商規則第 2 條（append-only）的例外——第 2 條只適用 runs.jsonl。
  非協商規則第 6 條（schema 向後相容、additive）對 sessions.jsonl 同樣適用。
- 目前進行中的對話還沒有 session 行：SessionEnd 才寫入。

**和其他流的關係**：

- session 行**沒有 `slug`**。trigger-dispatch 判斷 in_flight 的邏輯（「同 slug 較新 trace」）
  **只讀 runs.jsonl**，不受 sessions.jsonl 影響；dispatcher 不得拿 session 行判斷 in_flight。
- 跑 `/hxde-flow` 的 session，會同時在 runs.jsonl 有 run 行、在 sessions.jsonl 有 session 行。
  兩者**不合併、不去重**；hill-climb 以 `trigger`（`session` vs 其他）區分來源。
- `failures[].tag` 一律是 `unclassified`；hill-climb 的 session triage 在記憶體中把它歸類到正式 tag
  （判準見下方 Failure Taxonomy 的判準邊界段），triage 結果只寫進 proposals 報告，不寫回本檔。
- status 看板（`scripts/render_status.py`）不顯示 session。
- session 行範例見 `run-trace-extensions.md` 的「Trace 範例」段（緊接成功 run 範例之後）。

## 何時寫入

flow 在 run 結束前，以 **flow-inline 步驟**（不開 agent，因為這些資料此刻全在 flow context 裡）
序列化出一筆 trace 並 append。這個步驟同時是 handoff 的 **GC 點**（先 emit trace，再刪 handoff）。
依回報協議（`rules/回報協議與read-back綁定.md`），本步驟在 **run 最終訊息輸出之後**才執行。

無論結局是 `shipped` / `done` / `stopped@<stage>` / `handed-to-human`，**都要寫一筆 trace**。

## Trace Schema

| 欄位 | 型別 | 說明 |
|------|------|------|
| `run_id` | string | 全域唯一，建議 `<date>-<slug>-<seq>` |
| `slug` | string | 對應 point-report 的 slug |
| `ts` | string | ISO-8601 完成時間 |
| `started_at` | string | **選填**。ISO-8601 UTC run 開始時間（flow 建 flow-context marker 時寫入，emit-trace 讀取；見 `flow-context.md`。缺失即略） |
| `trigger` | enum | `manual` / `ci` / `pr-review` / `cron` / `inbox`（**source 類別**；手動跑為 `manual`。具體 trigger name 記在 dispatcher state，不進此欄位，以利 Loop 3 聚合） |
| `point` | object | `{ verdict, score, dimensions{} }` |
| `weight` | enum | `Minimal` / `Lightweight` / `Full` |
| `route` | string | 實走路線（如 `point -> build -> verify -> review-ship`） |
| `stages[]` | array | 每個 stage：`{ stage, skill, gate, retries, agents, started_at?, ended_at?, metrics?, phases?, conflicts? }`（`started_at` 之後全部**選填**；細則見 `run-trace-extensions.md`）|
| `failures[]` | array | 每筆：`{ tag, stage, affected_phase?, note }`（`tag` 見 Failure Taxonomy） |
| `human_interventions` | int | 使用者中途修正 / 否決次數 |
| `outcome` | enum | `shipped` / `done` / `stopped@<stage>` / `handed-to-human` |

### 範例（失敗 run，帶 taxonomy + affected_phase；成功 run 範例見 `run-trace-extensions.md`）

```json
{"run_id":"2026-06-25-approval-01","slug":"approval-workflow","ts":"2026-06-25T16:10:00Z","trigger":"manual","point":{"verdict":"PASS-SPEC-FIRST","score":19,"dimensions":{}},"weight":"Full","route":"point -> spec -> plan -> build -> verify","stages":[{"stage":"build","skill":"team-build","gate":"PASS","retries":1,"agents":3},{"stage":"verify","skill":"team-verify","gate":"FAIL","retries":2,"agents":1}],"failures":[{"tag":"integration-mismatch","stage":"verify","affected_phase":"06","note":"frontend calls /api/approval, backend exposes /api/approvals"}],"human_interventions":1,"outcome":"handed-to-human"}
```

## 選填欄位（時間拓撲、Metrics）的降級原則

**選填欄位缺就略、解析失敗安靜降級、絕不擋 emit**——run 期真正需要的判斷只有
「要不要略過」。`stages[].started_at/ended_at`、build stage 的 `phases`/`conflicts`、
`stages[].metrics` 的欄位細則、蒐集程序與 phase 拓撲彙整表，全部見
`run-trace-extensions.md`（有該類資料要彙整時才讀）。

## Failure Taxonomy

`failures[].tag` 必須是以下 enum 之一（讓 Loop 3 能跑統計，而非讀自由文字）：

| Tag | 意義 |
|-----|------|
| `spec-gap` | 規格模糊 / 缺漏，導致 build 或 verify 失敗 |
| `plan-gap` | phase 拆解錯誤（缺依賴、邊界劃錯、漏 phase） |
| `skill-defect` | team skill 對清楚的輸入產出錯誤 |
| `contract-violation` | handoff 缺必填欄位 / 格式不符契約 |
| `integration-mismatch` | 跨 phase 介面不符（endpoint 命名、payload 形狀等） |
| `flaky` | smoke / verify 非確定性，重跑結果不同 |
| `scope-underestimate` | point 低估（如 trivial 路由但實際需要 spec） |
| `scope-overestimate` | point 高估（如 full 路由給一行改動） |
| `review-finding` | review 階段提出需修正的品質/正確性問題（handoff 顯示為 `request-changes`）；與 verify FAIL 的區別靠 `stages[].stage` 而非 tag |
| `rule-conflict` | 兩條**各自有效**的規則互斥，agent 無法同時遵守（遵守任一邊必然違反另一邊）。來源可能跨層：harness 內建行為、flow 規則、stage 或團隊 skill 規則 |
| `env` | 環境 / 工具失敗，非邏輯問題 |
| `skill-noncompliance` | skill 文字明確涵蓋這個情況而且是對的，agent 卻跳步、漂移或忘了規則（判準見下方判準邊界段） |
| `knowledge-gap` | 失敗的原因是缺專案或個人背景知識（慣例、既有決策、環境事實），而且這些知識不屬於任何 skill 的職責範圍（需求模糊仍用 `spec-gap`） |
| `unclassified` | **保留 fallback**：FAIL 未帶 tag 時由 emit-trace 補登。非正式分類，代表「待 triage」，Loop 3 應優先回頭補標 |

> gate verdict 在 FAIL 時必須帶上對應的 taxonomy tag，契約見 `agent-handoff.md`。
> trace 的 `failures[]` 直接彙整自各 stage handoff 的 FAIL tag；缺 tag 時補 `unclassified`（向後相容）。
> enum 只增不改；擴充治理與向後相容宣告見 `run-trace-extensions.md`。

### `rule-conflict` 的判準邊界

這個 tag 最容易被誤用成「什麼都塞得下」的第二個 fallback。用下列**決定性問句**
與相鄰 tag 區分，每題答案唯一：

| 對照 | 決定性問句 | 答案 → tag |
|------|-----------|-----------|
| vs `env` | 「**把互斥的兩條規則之一移除**後，agent 用當前工具就能完成嗎？」 | 能 → `rule-conflict`（是規則打架，工具沒壞）；不能（工具／環境根本不允許） → `env` |
| vs `contract-violation` | 「沒被遵守的是**一條**契約，還是**兩條都有效**的規則互相不容？」 | 一條 → `contract-violation`；兩條 → `rule-conflict` |
| vs `spec-gap` | 「規則是**缺**（沒說這種情況怎麼辦），還是**多且互斥**（兩邊都說了、而且說反了）？」 | 缺 → `spec-gap`；互斥 → `rule-conflict` |

**使用義務**（沿用既有 gate 契約，不新增 handoff 欄位）：FAIL 時 Gate Verdict 帶
`#rule-conflict`，並在**同一則 Gate Verdict 的原因文字**中列出互斥的兩條規則來源，
各自附上 `檔案:行號`。tag 欄位只放 tag，兩個來源寫在原因裡（例：
`FAIL — X 要求 A、Y 要求非 A，無法同時遵守（foo.md:12 / bar.md:34） #rule-conflict`）。
**舉不出兩個來源就不該用這個 tag**——只有一條規則沒被遵守是 `contract-violation`，
規則沒說怎麼辦是 `spec-gap`。

### `skill-defect` / `skill-noncompliance` / `knowledge-gap` 的判準邊界

> 來源：依 memory-engineering 設計（使用者確認，2027-01-01）由 plugin 流程新增
> （`run-trace-extensions.md` 分層治理的 plugin 核心契約層），不是 hill-climb 補標推導出的擴充提案。

**適用範圍聲明**：在 flow run 裡，`skill-defect` 的語意維持上表原文「team skill 對清楚的輸入產出錯誤」，
不變；在 session trace（`sessions.jsonl`）裡，下列問句中的「skill」指的是該 session **實際載入**的
任何 skill（plugin、團隊或使用者個人的 skill）。這是替新來源補定義，不是改舊定義。

用下列**決定性問句**區分，每題答案唯一。**判定順序**（避免同一情境在不同問句得出不同答案）：

1. 先問第二列（vs `knowledge-gap`）：失敗是不是缺了某些內容，而且那些內容**不屬於任何 skill 的職責**？
   是 → 不是 skill 類，改用第三列分 `spec-gap` / `knowledge-gap`，到此結束。
2. 否（涉及的情況屬於 skill 職責範圍，或根本不缺內容）→ 用第一列分 `skill-defect` / `skill-noncompliance`。
   第一列的「文字沒涵蓋」只指**屬於 skill 職責**卻沒寫到的情況。

| 對照 | 決定性問句 | 答案 → tag |
|------|-----------|-----------|
| `skill-defect` vs `skill-noncompliance` | 「**一字不差照 skill 文字做**，結果還是錯嗎？或是 skill 文字根本沒涵蓋這個情況？」 | 是（照做仍錯，或文字沒涵蓋） → `skill-defect`；否（文字明確涵蓋而且是對的，agent 卻跳步、漂移、忘規則） → `skill-noncompliance` |
| `skill-defect` vs `knowledge-gap` | 「缺的東西**應該寫在某個 skill 裡**嗎？」 | 是（屬於 skill 職責，只是沒寫） → `skill-defect`；否（屬於專案或個人背景，不是 skill 職責） → `knowledge-gap` |
| `knowledge-gap` vs `spec-gap` | 「缺的是**這次需求／規格產物**的內容，還是可以跨任務重用的背景知識？」 | 這次需求 → `spec-gap`；跨任務背景 → `knowledge-gap` |

短例：

- **noncompliance**：skill 寫了「先 Read 再 Write」，agent 直接 Write 而失敗——文字明確涵蓋而且是對的，
  是 agent 跳步 → `skill-noncompliance`。
- **defect**：skill 沒說目標檔不存在時怎麼辦，agent 照字面做出錯誤結果——文字沒涵蓋，而處理這個情況
  屬於該 skill 的職責 → `skill-defect`。

修法方向不同（見 `hill-climb.md` §4）：`skill-defect` 改 skill 文字，`skill-noncompliance` 加強制
（enforcement），`knowledge-gap` 補記憶。

## Handoff Retention Policy

handoff 不是歷史紀錄，是 ephemeral scratch。emit-trace 後依結局回收：

| run 結局 | handoffs 處置 | 理由 |
|---|---|---|
| `shipped` / `done`（乾淨完成） | **emit trace → 刪除該 slug 的 handoffs** | 乾淨 run **在當下**無已知學習價值，trace 的 `gate=PASS` 已足夠（但見下方 ⚠️）|
| `stopped@<stage>` / `handed-to-human`（未解） | **保留** | (a) 下次靠它 resume；(b) Loop 3 學失敗的原料 |
| 失敗已解（重跑後 ship，或 hill-climb 已折成 regression case） | 刪除 **handoff** | 折成**持久 regression case** 後 handoff 回收；**case 本身留存於 `.hxde/hill-climb/regression/`（棘輪，只增不刪，見 hill-climb.md §5.5）**，不隨 handoff 消失 |

> ⚠️ 事後回饋與此政策存在張力（v1 已知限制：shipped run 照舊立即刪，回饋到達時
> 深度證據已不在）——完整說明與 v2 補救方向見 `run-trace-extensions.md`。

### GC 規則（非協商）

1. **先 emit trace，再刪 handoff** — 確保該留的已蒸餾進 trace，刪檔才安全。
2. **只刪「已有對應 `shipped`/`done` trace」的 run** — 絕不刪 in-flight 或未解 run 的 handoff。
3. **以 slug 為刪除單位** — 一次刪一個 run 的所有 handoff（含 mini-handoff），不誤觸其他 run。
4. **保留目錄** — 刪檔不刪 `handoffs/` 目錄本身，flow 後續還要寫入。

### 可選團隊 knob

`.hxde/` 設定（Step 1 預設 `keep-failures-only`）：

- `keep-failures-only`（預設）：乾淨完成即刪，失敗 / 未解保留
- `keep-last-N`：保留最近 N 個 run 的 handoff，其餘刪
- `keep-all`：不自動 GC（回到舊行為）

### 掃尾保險

crash / 使用者放棄的 run，handoff 會殘留。由 Trigger Dispatcher（Loop 2b）的 housekeeping tick
回收：「刪掉已有 `shipped` trace 且超過 X 天的 handoff」。Step 1 尚無 dispatcher 時，由下一次
同 slug 的 run 或人工清理。

## 非協商規則

1. **每次 run 都寫一筆 trace** — 不論成敗，emit-trace 是 flow 的強制收尾步驟（在 run 最終訊息之後執行）。
2. **trace 是 append-only** — 不回頭改寫既有行；修正以新行表示。（僅適用 `runs.jsonl`；`sessions.jsonl` 依 Session Trace 段以 `run_id` upsert。）
3. **failures[].tag 必須是 enum 值** — 自由文字放 `note`，不放 `tag`。
4. **先 emit trace 再 GC handoff** — 順序不可顛倒。
5. **GC 絕不刪 in-flight / 未解 run** — 見上方 GC 規則第 2 條。
6. **schema 向後相容** — 新增欄位用 additive 方式；既有欄位語意一旦被 2b/3 依賴就不改名。
