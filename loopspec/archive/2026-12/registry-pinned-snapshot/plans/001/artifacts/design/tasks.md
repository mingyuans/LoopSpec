## 任务

1. [BE] `workflow_models.py`：新增 `ChangeRegistryPin`（url/path/commit/tag/files_digest，校验 commit 与 digest 格式）与 `ChangeState.registry`（可选）；确认无该字段的旧 `.workflow.yaml` 仍可读。
2. [BE] `registry_store.py`：`files_digest(files)`、`materialize_pinned(spec, commit, digest)`、`pin_from_lock(lock)`、`definition_bundle(home, change=None)`、`referenced_commits(home)`。
3. [BE] `workflow_changes.py`：`change new` 在 registry 模式写 pin。
4. [BE] 调用点改造：`workflow_runtime`（status/instructions）、`workflow_assurance`、`workflow_plans`/`workflow_planning`（`compile_request(..., change)`）传入 change state。
5. [BE] `registry_sync.py`：删除 `_plan_references/_broken_references` 与 `registry_breaks_running_plan`；apply 在写 lock 前固定无 pin 的 open change；返回 `pinnedChanges/unpinnedChanges`；`brokenReferences` 保留为空；update 对无 pin change 给 warning。
6. [BE] `text_reports/` 与 JSON 契约同步。
7. [BE] 测试：改写 `test_breaking_an_active_plan_is_refused`，新增设计「验证方案」1-6 的用例；`registry.feature` 补 BDD 场景。
8. [BE] 文档与记忆：`docs/en|zh` registry 章节、`memory/registry-definitions.md`。
9. [BE] 跑 `uv run pytest -n 2`、`uv run ruff check`，只格式化改动文件。
