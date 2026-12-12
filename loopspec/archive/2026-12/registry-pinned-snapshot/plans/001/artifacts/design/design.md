## 背景与现状

- registry 模式下 fragment/profile 不在项目里，由 `registry.lock.yaml` 指向一个 commit，内容物化在全局存储 `~/.loopspec/registry/<source-id>/<commit>/`（不可变、按 commit 保留、带 `.snapshot.json` 清单）。
- Plan 节点只存相对 home 的路径（`fragments/x/y.md`）。运行时 `definition_bundle(home)` 读**当前** lock，lock 一变，进行中的 Plan 就换了内容，被删的文件直接读不到。
- `registry apply` 末尾 `_broken_references` 因此拒绝会让进行中 Plan 失效的同步（`registry_breaks_running_plan`）：registry 一旦删除/改名文件，只要有 open change 就无法升级。
- `ChangeState`（`.workflow.yaml`）只有 `format_version=4 / change_name / created / baseline / repository`，不记录 registry 版本。
- 现状代码没有任何快照删除逻辑（只清理临时目录），快照只增不减。

## 目标 / 非目标

**目标：**
1. 每个 change 创建时固定所用 registry 版本；该 change 的 Plan 编译（plan validate/create/revise）、`node instructions`、assurance 规则都从该版本快照解析。
2. `registry update/apply` 只影响之后新建的 change；不再因进行中 change 拦截 apply。
3. 兼容已有 format_version 4 且无 registry 字段的 change：apply 时自动固定到旧 lock 版本；未被固定的退回现有行为。
4. 说明快照保留/GC 策略。

**非目标：**
- 不做 `change repin`（把进行中 change 升级到新版本），留作后续。
- 不实现自动删除快照（现状无删除逻辑），只定义保留规则并保证不破坏 pin。
- 不改 format_version（新增字段可选）；旧版 CLI 读带 pin 的 `.workflow.yaml` 会报 workflow_invalid（StrictModel），属单向升级，在发布说明里写明。

## 方案

### 1. 数据：change 的 registry pin
`ChangeState` 新增可选字段 `registry: ChangeRegistryPin | None`：
```yaml
registry:
  url: git@github.com:org/repo.git
  path: loopspec          # 可选，同 RegistrySpec.path
  commit: <40/64 hex>
  tag: v1.2.0             # 可选，仅展示，不参与解析
  files_digest: <sha256>  # sha256(canonical(lock.files))
```
不存整张文件表（70+ 个 hash 污染 diff）；`files_digest` 是对 lock 文件表的摘要。

### 2. 解析：definition_bundle 按 change 取 pin
- `definition_bundle(home, change: ChangeState | None = None)`：`change.registry` 存在时，用 pin 的 spec（url/path）和 commit 取快照；`DefinitionBundle` 其余逻辑（registry 定义读快照并按文件表校验，其它路径读 home）不变。无 pin 或非 registry 项目：行为与现在相同（读当前 lock）。
- 新增 `materialize_pinned(spec, commit, files_digest)`：
  - 快照已存在：读 `.snapshot.json`，校验 url/path/commit，`sha256(canonical(manifest.files)) == files_digest`，再用现有 `_verify` 逐文件校验；
  - 快照不存在（别的机器/被清理）：`fetch_commit` 取内容，计算文件表摘要必须等于 `files_digest`，通过后发布快照；
  - 不检查 tag（仅展示）；摘要不符报 `registry_store_corrupt` / `registry_lock_mismatch`。
- 调用点：`workflow_runtime`（status、instructions）、`workflow_assurance`、`workflow_plans`/`workflow_planning`（`compile_request` 增加 change 参数，经 `WorkflowCatalog(home, bundle)` 使用 pinned bundle）统一传入 change state。无 change 上下文的命令（`fragment/profile list|show` 等）仍用当前 lock（面向新 change）。
- `pinned()` 对 lock 与 `config.yaml registry.version` 一致性的检查只针对「当前 lock」，不适用于 change pin。

### 3. 写入：何时记录 pin
- `change new`：registry 模式且 lock 可用时，写入当前 lock 的 `(registry, commit, tag, files_digest)`。lock 缺失则不写，保持现有错误路径。
- 已存在的 change（reuse）不改写。

### 4. 迁移：apply 时固定旧 change
`registry apply`（在 `registry_write_lock` 内、写新 lock **之前**）：对所有 open change 且 `registry is None` 的，按**旧 lock**（plan.base 对应、已校验）写入 pin。
- 旧 lock 是 V1（held/多 commit）或不存在：跳过，这些 change 保持回退行为；apply 结果列出 `pinnedChanges` 与 `unpinnedChanges`。
- 幂等：先写各 change 的 pin，再原子写 lock；中途失败重跑时 base 仍是旧 lock，写入同样的 pin。
- archived change 不需要 pin；读不了的 change（`open_change` 抛 WorkflowError）跳过。
- `registry update` 对无 pin 的 open change 给 warning：apply 时将固定到当前版本。

### 5. 取消拦截
- 删除 apply 里 `registry_breaks_running_plan` 抛出，以及 `_broken_references` / `_plan_references`。`update` 输出的 `brokenReferences` 字段保留为空列表以稳定 JSON 契约；新增 apply 结果 `pinnedChanges` / `unpinnedChanges`。
- apply 对新 registry 的内部一致性校验（`_definition_errors`、`_project_error`）保持不变：新 change 要用新版本，它自身必须有效。

### 6. 快照保留 / GC
- 保留规则：当前 lock commit ∪ 所有 open change pin 的 commit；其余可删。新增纯函数 `referenced_commits(home)` 供将来 `registry gc` 使用。
- 本次不新增删除命令，现状也不会自动删除，因此行为安全；即使快照被手动删除，按 pin 重新 fetch（需网络与仓库权限）并通过 `files_digest` 校验即可恢复。

### 7. 兼容矩阵
| 场景 | 行为 |
|---|---|
| 旧 change，无 pin，apply 之前 | 读当前 lock（同现状） |
| 旧 change，apply 时 | 固定为旧 lock 版本，之后不随 registry 变化 |
| 新 change | 创建时固定当前 lock 版本 |
| 非 registry 项目 | 无 pin，行为不变 |
| registry 源（url）切换 | 新 change 用新源；旧 change 仍从各自 pin 的源取快照 |
| 旧版 CLI 读带 pin 的 `.workflow.yaml` | 报 workflow_invalid，需升级 CLI |

## 归属与路径

均为 BE / Python：
- `src/loopspec/workflow_models.py`：`ChangeRegistryPin`、`ChangeState.registry`
- `src/loopspec/registry_store.py`：`files_digest`、`materialize_pinned`、`definition_bundle(home, change)`、`referenced_commits`
- `src/loopspec/workflow_changes.py`：`change new` 写 pin
- `src/loopspec/workflow_runtime.py`、`workflow_assurance.py`、`workflow_plans.py`、`workflow_planning.py`：按 change 取 bundle
- `src/loopspec/registry_sync.py`、`text_reports/`：移除拦截，apply 迁移，渲染新字段
- `tests/test_registry_sync.py`、`tests/test_registry_store.py`、`tests/features/registry.feature` + steps
- `docs/en|zh` registry 说明；`memory/registry-definitions.md`

## 安全边界

- 快照内容继续经 sha256 文件表校验；`files_digest` 使「按 commit 重新拉取」不依赖 `.workflow.yaml` 之外的信任。
- pin 的 url/path 来自项目文件（受版本库审阅），不来自 Plan；仍走 `RegistrySpec` 校验与存储目录安全检查。
- 路径解析仍经 `owning_key` / `relative_path`，不引入新的路径拼接。
- 恶意 pin 最多让 CLI fetch 指定 url 的 commit，与恶意 `config.yaml registry.url` 同级风险。

## 验证方案

BDD + 单测：
1. 新 change 带 pin；lock 更新并 apply 后，该 change 的 `node instructions` 仍读旧版本内容，新 change 读新版本。
2. 上游删除进行中 Plan 引用的文件后 apply 成功（原 `test_breaking_an_active_plan_is_refused` 改为通过，并断言内容仍可读）。
3. 无 pin 的旧 change：apply 时被固定；V1 lock 时跳过并报告 `unpinnedChanges`。
4. 快照被删除后按 commit 重新拉取并通过 `files_digest` 校验；摘要被篡改时报错。
5. 非 registry 项目、无 lock 项目、无 registry 字段的 format_version 4 `.workflow.yaml` 行为不变。
6. apply 迁移幂等。
7. `test_text_reports.py` 与 JSON 契约；`uv run pytest -n 2`、`ruff check`；按 tests/README 评估是否需要 LLM E2E（不改 skill 文本）。

## 风险与取舍

- 旧 change 永远用旧版本，长期不收尾的 change 拿不到 registry 修复，需要未来的 `repin`；这是用户明确期望的语义。
- 备选 A（在 Plan 里记 commit）放弃：Plan 可修订，易出现同 change 内多版本。
- 备选 B（把引用文件拷进 change 目录）放弃：体积大，与 registry 单一来源冲突。
- 备选 C（存整张文件表）放弃：diff 噪音大，digest 足够。
- 旧 change 内新建/修订 Plan 也用旧 pin，保证 Plan 与运行时解析一致；代价是不能在旧 change 里用新 fragment（需 repin）。
