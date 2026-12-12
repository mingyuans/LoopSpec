# 需求记录

跨 Plan 的背景、边界、重要决策与待解决问题；引擎在末尾追加 Plan 记录。
优先用 `loopspec state add` 追加；`loopspec change status` 原样输出全文，引擎不解析内容。

## 背景

<!-- 问题来源、现状与触发原因。用 `loopspec state add --section background` 追加。 -->
- 2026-12-12 registry apply 被进行中 change 阻塞：workspace-prod-af 执行 registry update 后 apply 报 registry_breaks_running_plan（6 个 open change 引用的 be-implement 5 个文件被上游删除）。根因：Plan/.workflow.yaml 不记录 registry 版本，运行时按当前 registry.lock.yaml 解析资源；apply 末尾 _broken_references 因此拦截。

## 目标与边界

<!-- 预期结果、范围与明确不做的事。用 `loopspec state add --section goals` 追加。 -->
- 2026-12-12 每个 change 记录创建时的 registry 版本（commit），其 Plan 的 fragment/template/assurance 从该版本快照解析；registry update/apply 只对新 change 生效，不再因进行中 change 拦截 apply。向后兼容 format_version 4 无 registry 字段的 change。含快照 GC 策略。不做：change repin 命令（后续）。

## 决策

<!-- 重要取舍与确认：`- YYYY-MM-DD [HUMAN: 用户] 内容` 或 `- YYYY-MM-DD [MODEL: BE] 内容`。主体是实际作出决策的人或 Agent 角色，不是代写者。用 `loopspec state add --section decision` 追加。 -->
- 2026-12-12 [HUMAN: xq.yan] 每个 change 记录创建时的 registry 版本，Plan 从该版本快照解析；registry update/apply 只对新 change 生效，不再拦截 apply（用户在需求中明确提出的设计）。
- 2026-12-12 [MODEL: BE] pin 只存 commit + files_digest（不存整张文件表）；无 pin 的旧 change 在 apply 写新 lock 前固定为旧 lock 版本，V1/无 lock 时回退为当前 lock；GC 本次只文档化保留规则（referenced_commits），不新增删除命令；change repin 留作后续。

## 待解决问题

<!-- 跨 Plan 仍需追踪的问题；解决或移交时追加新条目并引用原问题。用 `loopspec state add --section open-question --scope change` 追加。 -->

## 参考

<!-- 相关 issue / PR / 讨论 / 产物入口及用途。用 `loopspec state add --section reference` 追加。 -->
- 2026-12-12 源码 ~/pythonprojects/LoopSpec（main 41359aa，v1.3.1）；关键文件 registry_sync.py(_broken_references/apply)、registry_store.py(definition_bundle/materialize)、workflow_runtime.py、workflow_assurance.py、workflow_planning.py。memory: registry-definitions, dev-environment（用 uv run loopspec）。

## External conclusions

<!-- Know-how settled outside LoopSpec: the problem met and the solution a human gave. Append with `loopspec change note`; write a distilled problem and solution only, no raw conversation or customer sensitive data. -->

## Plan 记录

<!-- 引擎自动追加 Plan 沿革，请勿手工编辑，也勿在此段之后新增段落。 -->
- 2026-12-12T14:27:06+00:00 · Change registry-pinned-snapshot 归档前 memory 审阅 · 结论：updated · 变化的 topic：registry-definitions · 备注：registry-definitions 补充：按 change pin 读取定义、apply 前固定旧 change、快照保留规则
