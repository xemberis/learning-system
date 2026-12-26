---
name: verify-learning-system
description: >-
  针对编程学习平台（learning-system）的项目级自证闭环技能。在修改题库内容、学习路径、
  核心判题/进度逻辑或 API/界面后，按隔离测试库与只读/日间边界完成健康检查、内容校验与回归自证。
---

# Verify Learning System

面向 `d:\code\learning-system` 的本地隔离自证闭环。**绝不直连生产 `data/progress.db`，绝不误删留存证据。**

## 1. 隔离环境约定

所有命令统一在 `d:\code\learning-system` 目录下使用 `.venv\Scripts\python.exe`：
- 跑 `pytest` 时，`tests/conftest.py` 已内置隔离，仅设 `$env:LS_TEST_MODE = "1"`（不要全局注入 `LS_AI_OFFLINE=1` 或 `LS_PROGRESS_DB`，以免干扰 mock AI 子进程与生产库守卫测试）。
- 起服务或做实机冒烟时，必须显式设置：
  ```powershell
  $env:LS_TEST_MODE = "1"
  $env:LS_AI_OFFLINE = "1"
  $env:LS_PROGRESS_DB = "$env:TEMP\ls_verify_isolated.db"
  ```

## 2. Doctor（只读健康探针，零写盘）

遇到异常或改动后第一步先跑只读健康与结构校验：

```powershell
.venv\Scripts\python.exe scripts/health_check.py
.venv\Scripts\python.exe scripts/validate_content.py
.venv\Scripts\python.exe scripts/audit_content.py
```

判定标准：三条命令退出码均为 `0`，`validate_content.py` 无 ERROR 级字段缺失或 YAML 解析错误。

## 3. Launch & Drive（隔离驱动与定向/全量回归）

- **内容/路径/API 离线回归（默认主路径，零写生产库）**：
  ```powershell
  .venv\Scripts\python.exe -m pytest tests/test_content_census.py tests/test_content_census_agent_dev.py tests/test_content_parity.py tests/test_content_difficulty_pins.py tests/test_paths_coverage.py tests/test_paths_order_consistency.py tests/test_paths_reconcile.py tests/test_readme_reconcile.py tests/test_api_routes.py tests/test_scripts.py -q
  ```
- **全量测试套件**：
  ```powershell
  .venv\Scripts\python.exe -m pytest tests -q
  ```
- **Web/UI 实机冒烟（仅日间按需）**：使用临时端口与上述隔离 `LS_PROGRESS_DB` 启动 FastAPI/Streamlit，轮询 `/api/health` 或 `/_stcore/health` 返回 HTTP 200 后再用内置浏览器驱动真实页面，记录启动 PID。

## 4. Evidence（证据留存）

记录以下客观证据（独立于临时 DB 路径，避免被清理误删）：
- `health_check.py`、`validate_content.py`、`audit_content.py` 的真实退出码与关键计数输出；
- `pytest` 通过/跳过/失败数及关键用例输出；
- 若启动了 UI，保存关键页面截图与 API 状态码到独立证据目录（不放在将被删除的临时目录）。

## 5. Cleanup（精确清理，绝不误删证据）

- 仅关闭本次启动并记录的 PID（绝不按 `python.exe` 全杀）；
- 仅删除临时隔离库 `$env:TEMP\ls_verify_isolated.db`（及 `-wal`/`-shm` 侧车）；
- 清理后确认证据记录仍在、生产 `data/progress.db` 未被改动。
