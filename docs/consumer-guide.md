# Consumer 專案指南

安裝 hxde 的專案（consumer）如何提供 stage skill、組織知識庫、使用輔導工具。
Stage 分類與契約的完整定義見 [architecture.md](architecture.md)。

## 提供 Stage Skill

### 1. 建立目錄

在專案根目錄建立 `.hxde/skills/<skill-name>/` 目錄。

### 2. 撰寫 SKILL.md

複製模板（`skills/hxde-core/assets/skill-template/SKILL.md`），填入 frontmatter：

```yaml
---
name: my-team-build
description: 我們專案的 build skill
stage: build
---
```

`stage` 欄位告訴 flow 這個 skill 對應哪個 pipeline stage。

### 3. 遵守 Stage 契約

每個 stage 有定義好的輸入/輸出契約（見 `skills/hxde-flow/references/stage-contracts.md`）。Skill 必須：

- 讀取前一個 stage 的 handoff artifact
- 產出該 stage 要求的 artifact
- 寫入 handoff artifact 到 `handoffs/` 目錄

### 4. 同一 Stage 多流程？

如果一個 stage 有多種流程，建立一個 **index skill** 作為路由：

```
.hxde/skills/
├── my-team-build-index/SKILL.md    ← stage: build（路由器）
├── my-team-build-backend/SKILL.md  ← 無 stage（子 skill）
└── my-team-build-frontend/SKILL.md ← 無 stage（子 skill）
```

詳見 `skills/hxde-flow/references/index-skill-pattern.md`。

### 5. 替換 Flow-Inline 預設（可選）

專案可替換 plugin 預設的 pre-build / post-build 行為。在 `.hxde/skills/` 中建立對應 skill：

```yaml
---
name: my-team-pre-build
description: 我們專案的 pre-build skill（使用 Jira ticket 整合）
stage: pre-build
---
```

若未提供，flow 會自動使用 plugin 的 `hxde-pre-build` / `hxde-post-build` 預設。

## 專案知識庫

hxde-point 在評分時會自動掃描 `.hxde/knowledge/` 目錄，讀取專案的業務規則、產品規格等知識文件來輔助判斷。

```
.hxde/knowledge/
├── domain-rules/        # 業務規則、政策、SOP
├── product-specs/       # 產品規格、PRD、功能定義
├── api-contracts/       # API 規格、schema 定義
└── ...                  # 自由組織
```

目錄結構由專案自行組織，沒有強制規範。若目錄不存在，不影響評分流程。

## 輔導工具（獨立於 flow，使用者主動觸發）

Plugin 內建三個與 `/flow` 完全解耦的輔導工具，**都不寫機器 verdict、不阻擋任何流程**。每個工具的完整說明在獨立檔案：

| 工具 | 看什麼 | 觸發者 | 完整文件 |
|------|--------|--------|----------|
| `/hxde-skill-audit` | SKILL.md 靜態結構（L1+L2） | RD | [tools/skill-audit.md](tools/skill-audit.md) |
| `/hxde-skill-eval` | Skill 真實執行行為（L4） | RD | [tools/skill-eval.md](tools/skill-eval.md) |
| `/hxde-audit-requirement-{backend,frontend}` | PM 需求單可譯性 | PM / TL | [tools/audit-requirement.md](tools/audit-requirement.md) |

三者全部走 ✅ / 🟡 / 💡 三段式建議格式，**不使用 PASS / FAIL**，避免被誤用為 CI gate。

> **與 `hxde-point` 的劃線**：point 是 flow 閘門（決定要不要走 spec），輔導工具不影響 flow。其中 audit-requirement 與 point 的 Requirement Clarity 看似重疊，但 point 服務 RD 工程分流（低分 → 走 spec 重寫），audit-requirement 服務 PM 需求驗收（低分 → 退回 PM 補資訊，可重跑）。同一需求週期可同時用兩個工具。
