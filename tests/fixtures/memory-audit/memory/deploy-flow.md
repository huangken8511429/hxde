---
name: 部署流程
description: 正式環境部署步驟與腳本位置
type: project
metadata:
  modified: 2026-12-10
---

正式環境部署一律執行 `scripts/deploy.sh`，腳本裡的 `deploy_app()` 會先跑健康檢查。
需要回滾時，照 `docs/rollback-guide.md` 的步驟操作。
