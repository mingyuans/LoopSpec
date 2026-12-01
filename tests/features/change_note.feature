# language: zh-CN
@change_note
功能: 用 loopspec change note 记录 LoopSpec 之外得到的 know-how
  命令把「遇到的问题」和「Human 给出的方案」作为一行记录追加到 Change 的
  state.md「External conclusions」小节，只追加、不覆盖，归档审阅时读取它并沉淀到 memory。

  背景:
    假如 隔离项目中有一个已批准的缺陷修复 Plan

  场景: 记录问题与方案后 Change 状态中可见
    当 用户记录 know-how，问题为 "套餐升级后账单口径不一致"，方案为 "以账单生成日的套餐为准，2.0 之后适用"，提供者为 "张三"
    那么 命令成功
    并且 外部结论中有一条记录包含 "problem: 套餐升级后账单口径不一致" 和 "solution: 以账单生成日的套餐为准，2.0 之后适用"
    并且 该记录的来源标记为 "[source: 张三]"

  场景: 提供链接时来源带链接
    当 用户记录带链接 "https://example.com/thread/1" 的 know-how
    那么 命令成功
    并且 该记录的来源标记为 "[source: 李四 (https://example.com/thread/1)]"

  场景: 更正以追加方式记录，原记录保留
    假如 已记录一条 know-how，问题为 "第一版问题"
    当 用户记录 know-how，问题为 "更正：第一版问题", 方案为 "改按订阅开始日", 提供者为 "张三"
    那么 命令成功
    并且 外部结论中两条记录都在且顺序不变

  场景: 缺少必填内容或链接不合法时失败且不改动文件
    当 用户记录 know-how，问题为 "   "，方案为 "有方案"，提供者为 "张三"
    那么 命令失败，错误码为 "workflow_invalid"
    并且 外部结论所在的状态文件没有变化
    当 用户记录带链接 "ftp://example.com/x" 的 know-how
    那么 命令失败，错误码为 "workflow_invalid"
    并且 外部结论所在的状态文件没有变化

  场景: Change 不存在时报错
    当 用户向不存在的 Change "NOPE" 记录 know-how
    那么 命令失败，错误码为 "change_not_found"

  场景: 已归档的 Change 不能再追加
    假如 该 Change 已被移入归档目录
    当 用户记录 know-how，问题为 "归档后补充"，方案为 "不应写入"，提供者为 "张三"
    那么 命令失败，错误码为 "change_archived"

  场景: 旧模板缺少外部结论小节时自动补在 Plan 记录之前
    假如 Change 状态是缺少外部结论小节的旧模板
    当 用户记录 know-how，问题为 "旧模板问题"，方案为 "旧模板方案"，提供者为 "张三"
    那么 命令成功
    并且 外部结论小节位于 Plan 记录小节之前且含有这条记录

  场景: 不能用 state add 写入外部结论
    当 用户用 state add 写入外部结论小节
    那么 命令失败，错误码为 "workflow_invalid"
