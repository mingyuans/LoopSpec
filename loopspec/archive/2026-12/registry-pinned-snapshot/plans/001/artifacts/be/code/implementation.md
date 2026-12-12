## 完成的任务

1. `ChangeRegistryPin` + `ChangeState.registry`（可选；写回时 None 不落盘，旧文件与旧版 CLI 写出的格式不变）。
2. `registry_store`：`files_digest`、`pin_from_lock`、`current_pin`、`materialize_pinned`（快照存在则按 manifest 摘要+逐文件校验；缺失则按 commit 重新 fetch 并校验摘要）、`definition_bundle(home, change)`、`referenced_commits`。
3. `change new` 在 registry 模式写 pin。
4. `workflow_runtime`、`workflow_assurance`、`compile_request`（plan validate/create/approve/revise）都按 change 的 pin 取 bundle。
5. `registry_sync`：删除 `_plan_references/_broken_references` 与 `registry_breaks_running_plan`；apply 写 lock 前把无 pin 的 change 固定为旧 lock，返回 `pinnedChanges/unpinnedChanges`；update 对无 pin change 给 warning；`brokenReferences` 恒为 []。
6. 文本渲染、文档（en/zh：plan-reference、cli-reference、agent-protocol）、update-registry skill 文本（及同步副本）。
7. 测试：`tests/test_registry_sync.py`（改写旧拦截用例，新增 pin/迁移/回退/重新拉取/摘要篡改/无字段兼容 6 个用例）、`test_registry_store.py`/`test_workflow_models.py` 适配、`registry.feature` 新增 BDD 场景。

## 改动文件

- src/loopspec: workflow_models.py, workflow_state.py, registry_store.py, registry_sync.py, workflow_changes.py, workflow_planning.py, workflow_plans.py, workflow_runtime.py, workflow_assurance.py, text_reports/registry.py
- builtin/skills/update-registry.md 及 `.claude`/`.codex` 同步副本
- docs/en|zh: plan-reference.md, cli-reference.md, agent-protocol.md
- tests: test_registry_sync.py, test_registry_store.py, test_workflow_models.py, features/registry.feature, steps/registry_steps.py

## 执行的检查

- `uv run ruff check src tests`: 通过
- `uv run pytest -n 2`: 见 be/tests 节点（全量）

## 与设计的偏差

- 无 `registry update` 的 JSON 契约变更；`unpinned` warning 只在计划有文件变化时给出。
- `referenced_commits` 已实现但暂无调用方（供后续 `registry gc`）。

## 后续事项

- `change repin`、`registry gc` 命令。
- skill 文本有改动，按 tests/README 需跑 `make test-llm`（真实模型），见测试节点说明。
