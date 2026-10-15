# 全域調度制度 × hxde flow 的邊界（2026-07-03）

使用者的環境在 `~/.claude/rules/` 有一套全域調度制度（dispatch / judgment /
delegation-templates / maintenance），由全域 CLAUDE.md 路由。本檔案定義它與
hxde flow 在**這個 repo 及 consumer 專案**裡的邊界，避免兩套規則打架。

## 分工

| 情境 | 誰管 |
|------|------|
| `/hxde-flow` 執行中的 stage 派工（spec/plan/build/verify/review/ship） | **flow 管**。stage agent 的選擇、tool scope、fresh-agent 紀律由 plugin 定義，全域 dispatch.md 不介入 |
| flow 之外的日常任務（回答問題、探索 repo、開發 plugin 本身） | **全域 dispatch.md 管**（指揮官不下場、派工三件套、驗證不自驗） |
| 要不要進 flow、走哪條 weight class | **hxde-point 管**（本 repo CLAUDE.md 非協商規則 1） |

## 本 repo 派工的特殊限制

`hooks/require-point.sh` 會擋所有缺 `points/*.md` 的
Edit / Write / MultiEdit / NotebookEdit（四種都擋，NotebookEdit 不是後門）——
**subagent 也一樣被擋**。所以在本 repo 委派任何會改 code 的任務前：

1. 先跑 `/hxde-point`（或確認命中 CLAUDE.md 的三條例外）
2. 派工 prompt 裡告知 subagent 對應的 `points/<slug>.md` 已存在

順序永遠是 point → 派工，不是反過來。

## 衝突裁決

若全域規則與本 repo CLAUDE.md 衝突：**本 repo CLAUDE.md 優先**
（全域 CLAUDE.md 的衝突裁決規則：離專案越近越優先）。
