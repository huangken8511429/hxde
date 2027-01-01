# 記憶根因報告：{{REPORT_TITLE}}

## 範圍與來源

- 本次需求: {{USER_REQUEST}}
- 處理專案: `{{PROJECT_PATH}}`
- knowledge-gap 提案: {{KNOWLEDGE_GAP_PROPOSALS}}

| 來源 | 類型 | 紅區? | 判定理由 |
|------|------|-------|---------|
| `{{SOURCE_PATH}}` | {{SOURCE_TYPE}} | {{SOURCE_RED_ZONE}} | {{SOURCE_RED_ZONE_REASON}} |

## 體檢摘要

- 執行指令: `{{AUDIT_COMMAND}}`
- 失效引用 `broken_refs`: {{BROKEN_REFS_COUNT}}
- 重複候選 `duplicate_candidates`: {{DUPLICATE_CANDIDATES_COUNT}}
- 過期候選 `stale_candidates`: {{STALE_CANDIDATES_COUNT}}
- 索引不一致 `index_mismatch`: {{INDEX_MISMATCH_COUNT}}
- 可升級教訓群 `promote_candidates`: {{PROMOTE_CANDIDATES_COUNT}}
- 待處理教訓 `pending_lessons`: {{PENDING_LESSONS_COUNT}}（超過門檻: {{PENDING_THRESHOLD_EXCEEDED}}）

## 預期 vs 現況

- 預期: {{EXPECTED_STATE}}
- 現況: {{CURRENT_STATE}}

## 落差與根因

- 落差: {{GAP_ANALYSIS}}
- 根因: {{ROOT_CAUSE}}

## 處置表

| # | 來源檔 | 條目 | 發現類型 | 處置 | 紅區? | 具體改動 | 證據 |
|---|--------|------|---------|------|-------|---------|------|
| {{ROW_NUMBER}} | `{{ROW_SOURCE_FILE}}` | {{ROW_ENTRY}} | {{ROW_FINDING_TYPE}} | `{{ROW_ACTION}}` | {{ROW_RED_ZONE}} | {{ROW_CHANGE}} | {{ROW_EVIDENCE}} |

### 候選判定理由

- 第 {{ROW_NUMBER}} 列: {{ROW_JUDGEMENT_REASON}}

## 升級提案

| # | 教訓群 | 出現次數 | 缺陷類型 | 升級目標 | 交付對象 |
|---|--------|---------|---------|---------|---------|
| {{ROW_NUMBER}} | {{PROMOTE_LESSON_TITLE}} | {{PROMOTE_COUNT}} | {{PROMOTE_DEFECT_TYPE}} | {{PROMOTE_TARGET}} | {{PROMOTE_HANDOFF}} |

## 待確認事項

- {{OPEN_QUESTION}}

## 確認欄

- [ ] 根因與處置表成立，可以進入落地（未勾選前不修改任何記憶檔）
- 非紅區列勾選: {{APPROVED_NON_RED_ROWS}}
- 紅區列不適用概括同意；每一列都要先看過 diff，再點名列號或內容同意後才修改。

### 紅區逐列同意紀錄

| # | 目標檔 | 展示過的 diff | 使用者同意原文 | 狀態 |
|---|--------|--------------|---------------|------|
| {{ROW_NUMBER}} | `{{ROW_SOURCE_FILE}}` | {{RED_ZONE_DIFF}} | {{RED_ZONE_APPROVAL_TEXT}} | {{RED_ZONE_STATUS}} |
