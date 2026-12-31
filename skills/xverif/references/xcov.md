# xcov coverage 查询

xcov 查询 VCS/Verdi coverage database（`simv.vdb`、`merged.vdb`）。它负责 coverage evidence，不负责自动解释 hole 根因或生成补测策略。

## 何时使用

- 查询 line/toggle/branch/condition/fsm/assert/function coverage。
- 用 `scope.*` 和 `code_coverage.*` 按 hierarchy scope 查看覆盖率概览。
- 按源码 file/line/window 反查 coverage item。
- 输出源码窗口和 coverage annotation。
- 输出 assert/cover property/cover sequence 的结构化 report。
- 通过 `export.code_coverage` 导出分 instance、分 metric 的 JSON/XOUT bundle。
  `export.functional_coverage` 与 `export.assert` 导出结构化 JSON/XOUT gap。显式 `urg` 另保留原始报告。

## CLI 入口

```bash
tools/xcov --json -
tools/xcov --stdio-loop
tools/xcov_lsf --json -  # 仅无 MCP 且必须经 LSF 时
```

## 后端

`tools/xcov` 由 `XVERIF_XCOV_BACKEND` 选择实现，公共 `xcov.v1` envelope/schema/XOUT 不变：

| 取值 | 实现 | 读取 | exclusion | 依赖 |
| --- | --- | --- | --- | --- |
| `ucapi`（默认） | C++ `xcov/bin/xcov` | UCAPI 直接读 VDB | UCAPI `covdb_*` | Verdi UCAPI runtime/license |
| `urg`（显式旧路径） | Python `xcov/xcov` | 固定 URG summary/text report | 独立 C++ NPI worker | URG，排除操作另需 Verdi NPI/license |

默认 `ucapi` 需要自行构建 C++ 二进制并安装 Verdi/UCAPI，仓库不分发 UCAPI 源码或库。
`ucapi` 二进制不存在时 `tools/xcov` 直接报错，不自动切 Python。构建：`make -C xcov`。
C++/UCAPI 不启动 URG 子进程、不 import pynpi；显式 `urg` 路径使用 URG，详细 URG/NPI
说明仅适用 `XVERIF_XCOV_BACKEND=urg`。固定 URG summary 只把 `session.xml`/`tests.txt`
作为必需输入，纯代码或纯功能 VDB 缺少的 `groups.txt`/`asserts.txt` 等可选 artifact 不会
阻止读取；两类后端都支持 merged selection。

一个 native stdio-loop 最多一个 live xcov session；需要多个 VDB session 时，由 MCP 或
`xcov_lsf` 内部 manager 为每个 session 启动独立 loop（LSF 下即独立 `bsub -I` job）。

stdio-loop 每条请求必须提供非空 `request_id`，不能写成 `id`。在该 loop 内查询 `schema`
得到的 request schema 也将它列为必填；一次性 CLI 仍允许省略，MCP 则由 manager 管理。
下面的原生示例统一显式提供 `request_id`，批量脚本应为各条请求分配可区分的值。

本文件只讲原生 `xcov.v1` JSON envelope。MCP tool 参数和 MCP session 请查看
[MCP 入口](surfaces/mcp.md)；SDK-free LSF 的同 envelope 入口见 `xverif-admin`。

显式 `urg` 后端使用固定 URG summary/text report 读取 coverage，并仅在 exclusion 时惰性
启动独立的 NPI worker、打开 VDB；受限沙箱内 license 可能不可达。默认 `ucapi` 后端
（`XVERIF_XCOV_BACKEND=ucapi`）直接打开 VDB 读取 coverage 并处理 exclusion，不启动 URG、
不加载 pynpi，但任何 coverage 或 exclusion 操作都需要可用的 Verdi UCAPI runtime/license。

`urg` 路径下，`exclusion_policy:"strict"` 直接使用 C++ NPI strict 接口，拒绝排除已覆盖对象。
先用配置的 `VERDI_HOME` 执行 `make xcov`；启动核验编译 SDK 身份，不匹配明确
报 `NPI_SDK_MISMATCH`，不降级策略、不加载 vendor Python binding。
每个 VDB 的 NPI 状态放在独立 worker 中，`session.close` 释放句柄并退出 worker；
同一 native loop 可再打开 session，新 session 使用新 worker，避免旧版库重开崩溃。

离线 Python 自定义 coverage 报告（无论 xcov 后端）可使用 x-npi 的 `x_npi.urg`：固定命令为
`$VCS_HOME/bin/urg -full64 -dir <vdb> -report <staging> -xml_verbose -format text -show summary`，
已有 exclusion 时只追加 `-elfile <el>`。Python NPI coverage wrapper 没有 bulk summary，必须按
instance/metric/object/bin 全树遍历且容易重复计入 aggregate/leaf，因此不再用于 coverage read。
x-npi 的 NPI coverage helper 只保留 exclusion target 遍历和 EL load/set/save/unload；CSV→EL
内建 indexed resolver，使用 `xcov.native` worker。code/assertion 按 scope+metric 裁剪，functional
受 NPI 限制扫描该类全树；每个非空 kind 固定预检、应用两遍，不按 CSV 行重扫。Python/NPI
路径的 CSV reason 是 sidecar，不能从 EL 补回；C++/ucapi 路径会解析 EL Format v2 的
`ANNOTATION`，但 Block 源码行号/URG full name 仍可能不可恢复。`+` 仅能用于 URG help 明确声明的 metric
list（如 `-show brief line+cond`），不能写成 `-show summary+tests` 组合多个信息类别。

## Exclusion 关键生命周期

> **不要在持久化前关闭 session。** `exclude.add` 的 reason 仅保存在当前 session 内存中；
> `session.close`、进程退出或 session 丢失都会永久丢失尚未导出的 reason。必须先成功执行
> `exclude.csv.export`，再执行 `export.exclude`，最后才能关闭 session。

Coverage 分析和 exclusion 的标准顺序：

1. 打开 VDB session。
2. 按用户需要选择一种初始状态：用 `exclude.load` 导入 EL、用 `exclude.csv.apply` 导入四类
   CSV，或不加载任何 exclusion。不要自动选择或静默 fallback。
3. 先用 `scope.summary`、`scope.children`、`code_coverage.summary` 查询覆盖率。
4. 用 `export.code_coverage`、`export.functional_coverage` 或 `export.assert` 导出具体缺口，不能
   只依据压缩摘要决定排除。
5. 对每个 gap 选择补充激励，或调用 `exclude.add` 并为每个条目提供具体非空 `reason`。
   容器级目标使用 `exclude.instance.add/remove` 或 `exclude.functional.add/remove`：instance 默认
   只作用于 self，`recursive=true` 只展开 fixed URG XML 的真实 instance；functional 仅支持
   covergroup、coverpoint、cross。module、wildcard、regex 均不支持。
6. 重新查询覆盖率并再次导出具体缺口，确认目的没有退化。
7. 调用 `exclude.csv.export` 原子合并 reason-bearing CSV；随后调用 `export.exclude` 保存 EL。
8. 确认 CSV 和 EL 均成功落盘后，才允许关闭 session。

EL 没有独立的 reason 字段。C++/ucapi 后端会从 EL 文本的 `ANNOTATION` 恢复 code/assert/
functional/container 行；Python/NPI 路径仍把 EL 导入视为没有 reason。没有 `ANNOTATION` 的
条目通过 `el_reason_unknown=true` 告警且不写 CSV。CSV 是 reason 的持久化来源，EL 是
Synopsys 原生 exclusion 状态的持久化来源，两者都应在关闭前导出。
`export.exclude.summary.native_entry_count_known=false` 表示当前 NPI save 接口不能返回 EL 内
原生条目数；不要把 `session_reason_record_count` 或 `loaded_el_file_count` 解释为排除条目数。

## 常用请求

open：

```json
{"api_version":"xcov.v1","request_id":"req-1","action":"session.open","target":{"vdb":"merged.vdb"},"args":{"name":"cov0"}}
```

assert summary：

```json
{"api_version":"xcov.v1","request_id":"req-2","action":"assert.summary","target":{"session_id":"cov0"}}
```

code coverage export（默认 `ucapi` 直接经 UCAPI 读取；显式 `urg` 后端首次读取同一
VDB/selection/EL 时生成并缓存固定 URG summary）：

```json
{"api_version":"xcov.v1","request_id":"req-3","action":"export.code_coverage","target":{"session_id":"cov0"},"args":{"scopes":["uart_tb.u_uart"],"metrics":["line","toggle"],"output":{"path":"coverage_artifacts"}}}
```

按导出 gap 的 `coverage_ref` 添加 exclusion；每个条目必须单独给出原因：

```json
{"api_version":"xcov.v1","request_id":"req-4","action":"exclude.add","target":{"session_id":"cov0"},"args":{"coverage_refs":[{"coverage_ref":"xcovref.v1:<sha256>","reason":"规格禁止该模式组合"}]}}
```

`exports` 形式在 `ucapi` 与显式 `urg` 后端均支持；优先使用结构化 `exports`，需要稳定
单对象身份时使用 `coverage_refs`。

关闭 session 前先导出 reason-bearing CSV，再导出原生 EL：

```json
{"api_version":"xcov.v1","request_id":"req-5","action":"exclude.csv.export","target":{"session_id":"cov0"},"args":{"directory":"coverage_exclusions"}}
```

```json
{"api_version":"xcov.v1","request_id":"req-6","action":"export.exclude","target":{"session_id":"cov0"},"args":{"output":{"path":"coverage_exclusions/merged.el"}}}
```

显式 URG 后端的功能覆盖导出生成 `functional.json` 和 `functional.xout`，
gap ID 从 `FC0001` 开始。通常保留 `grpinfo.txt`。若 URG 省略此文件，依据响应的 `warnings` 核对
`functional_empty_proof.json` 和 `functional_summary.xml`。只有所选 TYPE 和实例的
点及 cross 完整计数均证实无缺口时才接受空结果，不能根据四舍五入后的 100% 判断。
一次 URG 调用完整展开交叉 bin 和自动 bin，
并核对报告总数。NPI 有时只能排除合并后的自动 bin 范围；此时必须同时选择整个原生
范围内的 gap，并使用相同 reason。只选择其中一部分会明确失败，不会排除相邻 bin；
成功后 CSV 保存 NPI 原生范围身份。读取导出不会启动 NPI。URG 类型视图和实例
视图可能同时存在，不能将两者行数相加作为唯一 bin 数：

```json
{"api_version":"xcov.v1","request_id":"req-7","action":"export.functional_coverage","target":{"session_id":"cov0"},"args":{"output":{"path":"functional_coverage"}}}
```

assert export（输出目录内保留 `asserts.txt`，并生成 `assert.json`、`assert.xout`；gap ID 为
`A0001` 起）：

```json
{"api_version":"xcov.v1","request_id":"req-8","action":"export.assert","target":{"session_id":"cov0"},"args":{"scope":"uart_tb","output":{"path":"assert_coverage"}}}
```

## 读取规则

- 先看 `ok`。成功响应省略 `error`/`meta`/`tool` 与空 `warnings`；错误响应省略 `summary`/`data` 并使用扁平提升 `error` 字段（无嵌套 `detail`）。
- 完整性采用稀疏语义：看 `summary.total_count`/`returned_count`，仅在未完成或截断时输出 `scan_complete=false`、`analysis_complete=false`、`response_truncated=true` 与 `truncation_scopes`。
- coverage item 关注 action 当前返回的字段；不要假设所有 action 都输出
  `metric/type/name/full_name/covered/coverable/missing/status/evidence.file/evidence.line`。
- 普通 code 单 metric 的百分比按 covered/coverable 计算；functional score 与 bin 比例不同，
  不要用 bin 比例、hit count 或多个 case 百分比的平均值替代功能覆盖分数。
- 保留 `excluded/unreachable/illegal` 状态，不要误判为普通 hole。
- 交互查询优先用 `scope.summary`、`scope.children`、`scope.search`、
  `code_coverage.summary` 看层次覆盖率。
- `scope.summary` 返回扁平非空覆盖率字段（省略冗余 `name` 和为 `null` 的 `*_pct`）；不要期待 `metrics={...}`，也不要期待
  parent/depth/type/def_name 或 summary source file/line evidence。
- `scope.children` 和 `scope.search` 每项只返回 `full_name/coverage_pct`（省略冗余 `name`，`query.match_field="name"` 与 `sort.by="name"` 按 `full_name` 叶子名生效）。
- `code_coverage.summary` 不输出 `name/full_name/functional_pct`，且 `group_by=scope` 时省略常量 `metric="summary"`。
- `code_coverage.summary` 只支持 `group_by=metric|scope`；summary query 固定使用 merged
  selection，不接受 `test` selector，也不支持 source file/type 聚合。
- `code_coverage.summary` 和 `scope.*` 支持 `query.include_patterns` /
  `query.exclude_patterns` 通配过滤；只支持 glob `*`、`?`，不要使用 regex。
- `functional_coverage.summary` 不输出
  `metric/name/full_name/score_basis/score_item_count/raw_covered/raw_coverable/raw_missing`，
  也不输出 `raw_coverage_pct`；只支持 `covergroup|coverpoint|cross`，不支持 bin summary。
- 显式 URG 后端的功能摘要采用 TYPE 视图，每个唯一 covergroup variant 一行；不要与 INSTANCE
  分数混用。组分数按直接 coverpoint/cross 的 TYPE 权重加权，`covered/coverable` 则是
  未加权的 bin 个数，包含零权重点的 bin。`goal` 是达标阈值，不用于将百分比重新归一化。
  point/cross 默认用短名，重名时带上所属 TYPE，避免不同组的同名点被合并。
- 全局 `metrics.list` 包含 package/class 中的 TYPE；命名 block 中的组沿已知祖先计入
  所属设计 scope。package 组不会伪装成 RTL instance，`scope.*` 仍用于设计层级。
  查 package 组可用 `functional_coverage.summary(scope="<package>")`。
- URG XML 对空组和全零权重组可能省略全部 TYPE 元数据；此时计数及分数为 `null`，
  `analysis_complete=false` 并有 warning。相关 scope 的 `coverage_pct` 也为 `null`，省略空的 `functional_pct`。点/cross 列表
  可能不完整；不能把这些值解释为 0%、100% 或没有 bin。正常组仍分别返回已验证数据。
- scope 父节点的 code 指标直接使用 URG 已提供的 subtree metrics；功能指标采用 XML Coverage Instance 的 Group 计数比（可能含权重），缺实例时采用 variant Group，与 TYPE 加权分数分开。多 metric `coverage_pct` 是所选 metric
  percentages 的算术平均，不要把不同 metric 的 covered/coverable 相加。
- xout 的 `items:` 是对齐纯文本表格，不是 Markdown 表格；JSON 响应结构不变。
- 详细 code coverage 未覆盖项使用 `export.code_coverage` 的分 metric JSON/XOUT 查看；
  functional/assertion 使用各自 export action 的 `functional.xout`/`assert.xout`，不要只读
  `grpinfo.txt`/`asserts.txt` 摘要。
- functional/assert XOUT 第一行是按 metric 定制的字段表头（`assert.xout` 为 `gap_id/scope/kind/full_name`，
  `functional.xout` 为 `gap_id/scope/covergroup/coverpoint/cross/bin`），后续每行一个未覆盖 gap；
  对应 JSON 省略空字段、重复 `name==bin`、空 `evidence` 与常量 `covered:0, coverable:1`。用这些精确字段判断
  具体需要补哪种激励，不要只按 gap 数压缩。
- `export.code_coverage` 不输出 Markdown。响应 `items[]` 精简为 `{"scope","directory","metrics":[...]}`；
  bundle v2 为每个具体 instance 建立独立目录，按 metric 输出 JSON/XOUT，所有 metric 共同引用 bundle
  根目录唯一的 `raw/modinfo.urg.txt`，不再复制相同 URG 原文。`line`/`condition`/`branch` 的 JSON 使用
  `xcov.code_coverage.<metric>.v2` 单一分组格式（消除 `gaps` 与 `*_groups` 双存，空 `non_actionable` 省略）。
  先读 `navigation.xout` 选择子层级，再读 metric XOUT 获取目标 instance 自身的具体缺口。
- branch 使用 `xcov.code_coverage.branch.v2`：相同 decision path 的缺口合并为一个 group，
  先用字段表描述 marker 对应的源码 decision，随后紧接真值表列出各 `gap_id` 的
  marker value；这些行均为未覆盖缺口，因此不重复输出固定的 status 列；`-` 表示该
  decision 在这条路径中未求值。Decision kind 支持 `if/case/casez/casex/ternary`；
  多行三目的 `at` 指向 predicate 实际行；真值表中的 `0/1` 直接表示 predicate 的
  false/true 分支。
- URG 模块归属按 `Module self-instances` 核对，忽略排除后缀 `(x)` 和 `(X)`。
  `.svi` 是有效的接口源码。Branch 的 `ID/LINE` 要与实际条件一致。Toggle 使用
  `xcov.code_coverage.toggle.v2`。`Other bits of` 只包含未列出的位。缺失边沿数与 gap 行数可能不同。
- line 使用 `xcov.code_coverage.line.v2`：只输出有缺口的过程块，先读 context 表的
  kind/at/covered/coverable/missing/pct，再读紧邻 uncovered 表的 gap_id/at/statement。
- condition 使用 `xcov.code_coverage.condition.v2`：condition 表给出位置与完整表达式，
  terms 表解释 marker，uncovered 真值表给出需补 values。相同位置、terms、values 的
  EXPRESSION/SUB-EXPRESSION 合并为一个 gap；`coverage_object_gap_count` 是 URG 原始
  missing object 数，`gap_count` 是 AI 实际需要处理的语义 gap 数；三目 condition
  的 `0/1` 同样直接表示 false/true 分支。
- fsm 使用 `xcov.code_coverage.fsm.v2`：实例内不同 FSM 分段输出，每段先给出 transition
  coverage，再以 `gap_id/kind/object/at` 表格逐行列出 state、transition 或 sequence 缺口。
- Python 参考后端的 `exclude.add.args.exports` 接受 metric JSON 绝对路径及 `items` 数组；每项必须包含
  `gap_id` 和非空 `reason`。JSON 只包含 `xcov.urg_semantic.v1` 语义身份，导出阶段
  不启动 NPI。真正执行 `exclude.add` 时先用 URG hierarchy 拒绝未知 scope，再惰性
  打开 NPI 并做必要遍历，将所选语义 gap 唯一解析为临时 target；非 FSM 失败整批回滚，
  只有 FSM 允许返回明确的 `partial_success` 和逐 gap 失败原因。
- `ucapi` 与显式 `urg` 后端都支持 `exports`，返回 code、assert 与 functional 的结构化
  JSON；需要稳定单对象身份时使用 `coverage_refs`。不持久化 NPI handle、
  traversal path 或数据库内部唯一 ID。旧 artifact 对应的对象若已被排除并从 NPI score
  视图隐藏，应重新导出当前 gap，不能绕过 wrapper 调低层 `handle_by_name` 猜测对象。
  不要构造或发送已删除的 `args.selectors`。`coverage_ref` 只在生成它的 session 内有效。
- 容器 action 全部先预检再原子设置。递归 instance 的 reason 展开为 exact target metadata；
  默认策略下每个 exact instance 一次 instance-level report-time status 设置，EL 为
  `ANNOTATION:` + `INSTANCE:`（不保证逐 leaf object 行）；strict 仍逐 leaf 预检。
  remove 只按已记录 ownership 移除，不根据当前 XML 重新扩大范围。同一 exact target 若被不同
  reason 或 expansion root 请求，返回 `TARGET_OWNERSHIP_CONFLICT`。
- `container_exclusions.csv` 是可选第四份 sidecar，保存 instance/group/point/cross exact target；
  缺少它的旧三文件目录继续合法。compile 成功后发布并 union-load 四份 EL。
- 同一 session 内重复 add 同一身份但提供新 reason 时，内存 reason 更新；若
  `exclude.csv.export` 发现目标 CSV 已有同一身份但 reason 不同，则三类文件均不写入，必须
  先由用户决定保留哪一个原因。
- toggle coverage 的 NPI 对象可能没有源码行号；CSV 允许 toggle 的 `line` 为空，并通过
  `scope + signal + transition` 精确解析。其它 coverage 类型仍要求可验证的源码行号。
- `navigation.xout` 的覆盖率是 subtree 统计；metric XOUT 的覆盖率是 self 统计，不得混用。
- `scope.summary(scope="u_dut")` 包含子树，`export.code_coverage(scopes=["u_dut"])` 只导出自身。
  要看全部子实例，先用 `scope.children` 的 `recursive:true` 枚举并检查完整性，再把根及
  所需子实例的完整名称一次提交到 `scopes`；超过 schema 的数量上限时分批，不能把截断枚举
  当作全子树。generate 下标是路径的一部分，不要删掉或按 glob 展开。
- `assert.summary` 精简为 `full_name`、标量 `status`（`covered|not_covered|excluded`）、
  `attempts` 与 `real_successes`；不输出 kind/category/severity/failures/incomplete/first_match/file/line。
  需要完整 assertion 缺口明细（`assert.json` / `assert.xout` 与 `asserts.txt`）时使用 `export.assert`。
- 找不到 NPI API 支撑的 URG 字段时，不要做 fallback，不要要求 xcov 返回占位字段；应说明该字段做不到。

## 排障

- xcov 的 home 状态固定在 `~/.xverif/xcov`，工作区缓存默认为
  `.xverif/xcov/cache`，默认导出为 `.xverif/xcov_exports`；不产生 `~/.xcov` 或工作区
  `.xcov`。
- 普通查询失败：先确认当前后端。默认 `ucapi` 检查 `xcov/bin/xcov`、Verdi UCAPI
  runtime/license 与 VDB；显式 `urg` 检查 URG、VDB 和必需的 session.xml、tests.txt。不要自动切换后端或转
  NPI fallback。
- 以下 URG cache/LSF 条目仅适用显式 `XVERIF_XCOV_BACKEND=urg`。URG summary 默认缓存于
  `.xverif/xcov/cache/urg-summary`；可用
  `XVERIF_XCOV_CACHE_DIR` 指定共享可见的绝对缓存根。`session.status` 的
  `cached_indexes.state/key/hit/urg_execution` 可区分尚未读取、cold miss、warm hit 与
  direct/LSF job；warm hit 的 `submitted=false`。
- 内层 URG LSF 必须显式设置 `XVERIF_XCOV_URG_BACKEND=lsf` 和独立的
  `XVERIF_XCOV_URG_QUEUE`，可选 `XVERIF_XCOV_URG_RESOURCE`；它固定使用 `bsub -K`，不继承
  外层 session queue，也不会因为存在 `XVERIF_LSF_BSUB` 自动启用。VDB、EL、cache、report、
  hier 与 log 必须是计算节点可见的绝对共享路径。
- `XVERIF_XCOV_URG_STARTUP_TIMEOUT_SEC` 管 PEND→running，
  `XVERIF_XCOV_URG_RUN_TIMEOUT_SEC` 管 URG 执行；timeout/cancel 使用 job id 或唯一 job name
  bkill，失败不会 fallback 到 direct。
- cache key 包含 VDB 内容、run manifest、URG provenance/固定参数、merged selection 和
  EL 内容；EL 变更会生成新 key。损坏 entry 会被隔离并重新生成，不会降级为 NPI 读取。
- `XCOV_CACHE_CAPACITY_EXCEEDED` 时查看 `detail.entry_count`、`detail.max_entries`、
  `detail.size_bytes` 和 `detail.max_bytes`，区分条目数和字节数限制。
- 缓存默认 soft admission 阈值为 20 GiB/128 entries，可用
  `XVERIF_XCOV_CACHE_MAX_BYTES` 和 `XVERIF_XCOV_CACHE_MAX_ENTRIES` 调整。warm hit 是纯只读
  校验；cold miss 通过 per-key 原子 claim 保证同 key 只运行一次 URG。不同 key 并发 cold
  miss 不做全局 reservation，可能同时通过同一已发布 entry 快照而超过阈值，因此该配置
  不是并发 hard bound。超限后新的 cold miss 返回 `XCOV_CACHE_CAPACITY_EXCEEDED`；需要在
  显式维护窗口清理旧 immutable entry，不会在 action 返回路径同步 LRU 驱逐。
- exclusion 的 license/NPI 错误：在沙箱外确认 Verdi/NPI 和 license server。
- action 参数不确定：先用原生 `actions` 和 `schema` action 查询。
- 导出解析失败时，保留错误码、对象、计数和 `error["detail.diagnostic_path"]`。
  该目录保存已生成的 URG 原文与未完成产物，不能当作成功 bundle；不要在定位前删除。
  `URG_DETAIL_PARSE_INCOMPLETE` 时摘要成功不代表明细成功，也不能据残缺明细宣布无缺口。
- `EDA_PROVENANCE_INVALID` 要看具体 message 和版本查询诊断；不能一概解释为 license 缺失。
  MCP 与后来 source 环境的 CLI 可能使用不同环境，详见
  [MCP 环境排障](../../xverif-admin/references/mcp/troubleshooting.md#coverage-工具来源校验)。
- 大结果：设置 limit，必要时 `overflow:"to_file"` 或 output path。
- MCP/LSF/session 问题：改用 `xverif-mcp` 对应 troubleshooting。

## 已知限制

- `exclude.add exports` 在 `ucapi` 与显式 `urg` 后端均支持；外部 loaded EL 回灌依赖 source
  EL 仍存在，否则返回 `EXCLUSION_RESOLVE_FAILED`。
- loaded EL 重放会复活 EL 中已有 exclusion（Python 同行为）；EL 源文件删除后 reload
  可能丢失该文件贡献；多 family remove 存在 O(K²) 重放；0-coverable instance 的
  add/remove 不对称；事务级 baseline 在 TMPDIR 不可用时 fail-closed。
- 完整清单以 `doc/agents/xcov-ucapi-plan-v2.md` 的“剩余已知限制”为准。

## 输出目录

相对输出路径以当前工作目录的 `.xverif/xcov_exports` 为根。`allow_absolute_path:true`
只开放绝对路径写法，目标仍须位于默认根或 `XVERIF_XCOV_EXPORT_ROOTS` 指定的既存绝对
目录中；它不会绕过允许根、`..` 或 symlink 检查。通常直接使用相对路径即可。
functional/assert 导出使用命名子目录，例如 `functional/run1`，不要把允许根本身作为目标。

## 多 case 与多 VDB

`session.open.target.vdb` 只接受一个 VDB；`merged` 指该库内的测试集合，xcov 没有跨 VDB
合并 action。并行任务各自保存 VDB，全部结束后由显式合并流程收集已验收的输入；不要读取
仍在写入的库，也不要通过平均摘要百分比合并。重复 case/seed 应按验收清单去重。

按相同 RTL、elaboration 参数和 coverage 配置分组合并，不把不同参数模型混成一个分母。
同版本 URG 的用法如下（Bash，路径仅为示例）：

```bash
"$VCS_HOME/bin/urg" -full64 -strict \
  -dir runs/case_a/coverage.vdb -dir runs/case_b/coverage.vdb \
  -dbname merged/all_cases -noreport -log merge.log
```

这会生成 `merged.vdb`，`all_cases` 是合并测试名；不是 `merged/all_cases.vdb`。
检查退出码、merge 日志和实际输出库后，再交给 xcov 打开。case 很多时可使用同版本 URG
`-f` 支持的输入列表。合并只在所选任务结束后执行，不需要每个 case 后反复合并。

## URG 后端的原生 exclusion worker

运行目录须包含 `xcov/libexec/xcov-npi-worker`。default/strict 都使用该独立 C++ 进程；
strict 直接调用当前 Verdi 的原生选项，不依赖 Python `ConfigOpt`，也不兼容旧绑定签名。
`NPI_WORKER_LOST` 表示进程已丢失，必须显式关闭并重新打开会话；不得把失败变更当作已持久化。
URG 查询/导出仍使用固定 full64 路径，reason 仍须通过 CSV sidecar 持久化。


原生初始化期限可用本机环境变量 `XVERIF_XCOV_NATIVE_INIT_TIMEOUT_SECONDS` 调整，
默认 120 秒；超时保持 `NPI_WORKER_LOST`，附带具体操作、耗时和诊断文件路径。
详见 [原生等待排障](../../xverif-admin/references/mcp/troubleshooting.md#原生-coverage-初始化等待)。
不要自动重开会话或重放排除操作。


### coverage worker 的站点分配器设置

共享默认不强制内存分配器，保留继承的 `VCS_USE_MALLOC`。仅当本机原生加载发生
分配器崩溃且对照确认有效时，在仓库外的 MCP/EDA 环境设置
`XVERIF_XCOV_NATIVE_USE_MALLOC=1`（仅接受 `0`/`1`）。此选项只作用于 coverage 子进程，
不改变其它 EDA 工具；非法值返回 `NPI_ALLOCATOR_INVALID`，不会自动重试或切换。
已有 worker 不受后续环境变化影响；先显式保存 CSV/EL 并关闭，再建立新会话。
普通句柄按引用计数释放，SDK 内部仍可能保留部分对象直到进程退出；长任务应有明确的会话关闭点，
不能把短会话成功视为无界内存保证或所有 Verdi 安装的通用验证。
