# xcov

`xcov` 是面向 AI/MCP 的 VCS/Verdi coverage database 查询工具。它读取
`simv.vdb`、`merged.vdb`，接受 `xcov.v1` JSON 请求，默认返回紧凑的
`xout`；需要机器 JSON 时使用 `tools/xcov --json -`。响应格式属于 CLI transport
选项，不是 request 字段；top-level `output` 会被严格 schema 拒绝。

## 后端

`tools/xcov` 按 `XVERIF_XCOV_BACKEND` 选择实现，两种实现共享同一套 `xcov.v1`
request/response/schema/XOUT 合同：

| 取值 | 实现 | coverage 读取 | exclusion | 运行依赖 |
| --- | --- | --- | --- | --- |
| `ucapi`（默认） | C++ `xcov/bin/xcov` | UCAPI 直接读 VDB | UCAPI `covdb_*` | Verdi UCAPI runtime/license |
| `urg`（显式旧路径） | Python `xcov/xcov` | 固定 URG summary + text report | 独立 C++ NPI worker | URG，排除操作另需 Verdi NPI/license |

默认 `ucapi` 需要用户自行构建 C++ 二进制并安装 Verdi/UCAPI；仓库不内嵌、不分发
UCAPI 源码或库。未设置 `XVERIF_XCOV_BACKEND` 时走 C++/UCAPI：

```bash
make -C xcov
tools/xcov --json -
```

需要 Python/URG 旧路径时显式选择：

```bash
XVERIF_XCOV_BACKEND=urg tools/xcov --json -
```

C++ 二进制未构建时，默认 `ucapi` 直接报错，不自动切到 Python；反之显式
`urg` 后端失败也不会自动切到 C++。

`urg` 后端的固定 URG summary 只把 `session.xml`、`tests.txt` 作为必需输入；
`dashboard.txt`、`modlist.txt`、`groups.txt`、`asserts.txt` 按覆盖内容可选。只有代码
覆盖率的 VDB 没有 `groups.txt`，只有功能覆盖率的 VDB 没有 `modlist.txt`/
`asserts.txt`；这两类 VDB 与 mixed VDB 在 `ucapi` 和 `urg` 后端都按 merged selection
读取。

后端失败不会静默切换 surface、backend、data source 或测试层级；任何不同路径必须由
调用方显式发起。默认 `ucapi` 从 UCAPI 读取；显式 `urg` 的 summary 从固定 URG 产物读取。
下面标记为 URG/NPI 的细节仅适用 `XVERIF_XCOV_BACKEND=urg`。

action、session、transport、backend 或 VDB 查询失败时返回结构化错误，不会自动换后端。

## 开源范围

本仓库开源范围包括 xcov 的 Python 实现和调用 UCAPI 的 C++ 源码；**不包括**
Synopsys Verdi/UCAPI 的源码、头文件、静态/动态库、license 或安装包。`ucapi`
是默认路径，用户需自行构建 C++ 二进制、安装 Verdi/UCAPI 并遵守其 license；本仓库
不内嵌、不分发这些组件。

## 快速开始

一次性 JSON 查询：

```bash
printf '%s\n' '{"api_version":"xcov.v1","action":"session.open","target":{"vdb":"merged.vdb"},"args":{"name":"cov0"}}' \
  | tools/xcov --json -
```

MCP/长会话使用 stdio-loop：

```bash
tools/xcov --stdio-loop
```

stdio-loop 启动后输出 `protocol:"xcov-stdio-loop"` ready 行，后续每行接收一个
JSON 请求。显式传入 `payload_format:"xout"` 或 `"json"` 时，成功响应的 JSONL envelope
只带对应的单路负载。未指定格式时保留双路负载。请求失败时始终保留 JSON 错误信息。

一个 native stdio-loop 进程最多拥有一个 live xcov session；第二个不同 name 的
`session.open` 返回 `SESSION_CAPACITY_EXCEEDED`。MCP 多 session 由 manager 为每个 session
分别启动独立 `tools/xcov --stdio-loop`，不在同一 native loop 内复用多个 VDB。
stdio 请求必须显式提供非空 `request_id`；历史 `id` 字段不是别名，会被严格拒绝。退出控制
帧只有以下三个字段，缺字段或增加 `target/args` 等未知字段都会返回
`SCHEMA_INVALID`：

```json
{"api_version":"xcov.v1","request_id":"quit","action":"stdio.quit"}
```

在 stdio-loop 中调用 `schema` 时，返回的 request schema 同样将 `request_id` 列为必填。
一次性 CLI 的 request schema 保留可选约定，MCP 管理器自行提供 transport ID。

显式 `urg` 后端的普通 session/read/export 路径不会加载 pynpi。只有 `exclude.*`、
`exclude.csv.*` 和 `export.exclude` 首次需要修改或读取原生 exclusion 状态时，
才在该 session 内惰性创建一次 NPI 上下文；NPI 诊断输出会导向 stderr，stdout
保持机器可解析。

## Python/URG 后端（显式，`XVERIF_XCOV_BACKEND=urg`）

默认 `ucapi` 后端需要构建 C++ 二进制并安装 Verdi UCAPI runtime/license。显式 `urg` 路径的
coverage 读取需要 Synopsys URG，原生 exclusion 处理另需 Verdi 原生 NPI 和 license。
按项目规则，NPI/VCS/VIP/真实 coverage probe 必须在沙箱外运行。

已验证的本地形态：

```text
Python 3.11
VERDI_HOME=<verdi-install>
示例 VDB=<uart-example>/sim/merged.vdb
```

exclusion 真实回归使用正式 fixture/suite：

```bash
XVERIF_TEST_EXECUTION_ENV=host .conda-xverif/bin/pytest --xverif-prepare xcov.exclusion
XVERIF_TEST_EXECUTION_ENV=host .conda-xverif/bin/pytest --xverif-gate nightly --xverif-suite xcov.exclusion_npi
```

## MCP 工具

`xverif_mcp` 暴露 xcov stateful backend：

```text
xverif_cov_session_open
xverif_cov_session_list
xverif_cov_session_doctor
xverif_cov_session_close
xverif_cov_session_kill
xverif_cov_session_gc
xverif_cov_query
xverif_cov_list_actions
xverif_cov_get_schema
```

MCP 始终提供 coverage 工具。MCP 原样传递导出参数，不改写相对路径，
也不自动设置 `output.allow_absolute_path`；下述原生输出目录限制仍生效。

环境变量（未特别说明时，URG/NPI 项仅适用 `XVERIF_XCOV_BACKEND=urg`）：

- `XVERIF_XCOV_BACKEND`：`ucapi`（默认）或 `urg`（显式旧路径）；非法值直接报错，不 fallback。
- `VCS_HOME`：Python 参考后端必填；URG 只允许使用规范化后的 `$VCS_HOME/bin/urg`，不会从 `PATH`
  查找或改用其它安装。
- `VERDI_HOME`：C++ 后端读取 UCAPI 时需要；Python 参考后端首次 exclusion 操作时必填。
  URG 后端的 worker 使用构建时匹配的原生 NPI 库，位于该安装的
  `share/NPI/lib/LINUX64` 或 `share/NPI/lib/linux64`，两者都存在时优先使用大写目录。单独使用厂商 PyNPI 的脚本仍需匹配其 CPython ABI。
- `XVERIF_XCOV_BIN`：覆盖 xcov 可执行文件。
- `XVERIF_XCOV_PYTHON`：覆盖 Python 参考后端的 runtime。
- `XVERIF_XCOV_VERDI_HOME` 覆盖 `VERDI_HOME`，构建和启动排除 worker 时使用同一安装。
- `XVERIF_XCOV_NPI_WORKER` 指定原生 worker 的可执行文件绝对路径。默认使用
  `xcov/libexec/xcov-npi-worker`。启用多版本路由时使用对应条目的配置或
  `<dist_root>/<key>/libexec/xcov-npi-worker`。
- `XVERIF_XCOV_LOG_DIR`：覆盖日志目录。
- `XVERIF_XCOV_LOG=0`：关闭日志。
- `XVERIF_XCOV_BRANCH_MASK_HINT`：默认 `1`，为 branch bin 添加 `branch_mask` 解释信息；
  `0`、`false`、`no`、`off`（忽略大小写）关闭，仅影响解释信息，不改变 coverage 计数。
- `XVERIF_XCOV_EXPORT_ROOTS`：用 `os.pathsep` 分隔的绝对既存目录；只有同时设置
  `output.allow_absolute_path=true` 且目标位于这些根目录之一时，才允许绝对导出路径。
- `XVERIF_XCOV_CACHE_DIR`：覆盖默认 `.xverif/xcov/cache` 根目录；summary entry
  位于其 `urg-summary/` 子目录，session-owned exclusion working dir 位于其 `sessions/`
  子目录。两者不会再分别落到不同根。
- `XVERIF_XCOV_CACHE_MAX_BYTES`：cold build 的 cache 软准入字节阈值，默认 20 GiB。
- `XVERIF_XCOV_CACHE_MAX_ENTRIES`：cold build 的 cache 软准入 entry 阈值，默认 128。
- `XVERIF_XCOV_URG_BACKEND`：每次 URG 的执行 backend，只接受 `direct|lsf`，默认
  `direct`；不会从外层 `XVERIF_MCP_BACKEND` 或仅存在的 `XVERIF_LSF_BSUB` 推断。
- `XVERIF_XCOV_URG_QUEUE`：内层 URG LSF queue；backend=lsf 时必填。
- `XVERIF_XCOV_URG_RESOURCE`：可选内层 URG LSF resource string。
- `XVERIF_XCOV_URG_STARTUP_TIMEOUT_SEC`：等待 batch job 从 submitted/PEND 进入 running
  的超时，默认 120 秒。
- `XVERIF_XCOV_URG_RUN_TIMEOUT_SEC`：job running 后的 URG 执行超时，默认 600 秒。
- `XVERIF_XCOV_URG_WALL_TIME_SEC`：内层 `bsub -K` job 的 LSF `-W` runtime limit，单位秒，
  默认 7200（即 `-W 120`）；向上取整到分钟，上限 31536000。`XVERIF_LSF_BSUB` 自带 `-W`
  时直接报 `XCOV_URG_CONFIG_INVALID`，不静默双写。direct backend 不使用该变量。

固定 URG summary 使用内容寻址 cache。key 包含 VDB 内容 hash、可选 run-manifest
hash、URG 绝对路径/release/文件身份、固定 argv、parser/cache version、merged selection
和当前 EL hash。每个 entry 校验必要文件集合、hash/size 与 semantic counts；per-key `fcntl`
per-key claim 保证同 key 并发 miss 只执行一次 URG，完成后经 fsync 和 atomic rename
发布。容量采用 `best_effort_soft_admission`：cold build 只检查当时已发布 entry，不为
其它 key 的 staging 预留条目或字节，因此不同 key 同时 cold miss 时可超过配置阈值；
超限后新的 cold miss 返回 `XCOV_CACHE_CAPACITY_EXCEEDED`，错误保留 `detail.entry_count`、
`detail.max_entries`、`detail.size_bytes` 和 `detail.max_bytes`。warm hit 仍可读取，直到显式
维护清理 immutable entry。该阈值不是并发 hard bound，也不会在 action 热路径自动驱逐。
损坏 entry
隔离后重建，超过 24 小时的 abandoned staging 才清理。`session.status` 的
`cached_indexes.state/key/hit/urg_execution` 可观察当前 index、cold/warm、direct/LSF、
submitted queue/resource、job name/id 和 exit status。warm hit 的 `submitted=false`，不会
调用 bsub。

内层 LSF 固定执行：

```text
bsub -K -J <job> -q <XVERIF_XCOV_URG_QUEUE> [-R <resource>] <urg> -full64 ...
```

`XVERIF_LSF_BSUB`/`XVERIF_LSF_BKILL` 只覆盖命令入口；不得预置 `-I/-K/-J/-q/-R`。
VDB、EL、cache、report、hier 和 log 必须位于登录节点与计算节点共同可见的绝对路径。
runner 会把 URG 的路径参数规范化为绝对路径，但不会把本地目录复制到计算节点。startup、
run timeout 或取消会按 job id（尚未取得 id 时按唯一 job name）执行 bkill，并终止本地
bsub process；失败不会改走 direct。

## 常用请求

打开 session：

```json
{"api_version":"xcov.v1","action":"session.open","target":{"vdb":"merged.vdb"},"args":{"name":"cov0"}}
```

`session.open` 的公开 `args` 只有 `name` 和可选
`exclusion_policy:"default|strict"`。C++ 后端直接打开 UCAPI VDB；Python 参考后端在
open 时生成/读取固定 URG summary，不会 import pynpi 或调用 `cov.open`。Python 后端首次
exclusion 操作才创建 NPI 上下文；此时
`strict` 由独立 `xcov-npi-worker` 把头文件定义的 `npiCovExclusionInStrictMode` 传给 `npi_cov_open`，
拒绝把已覆盖对象设为 report-time exclusion；xcov 从不公开 `ExcludeByStmtLevel`。
C++/UCAPI 后端对应使用 `covdb_configure(covdbExcludeMode, "strict")`，并额外保留 xcov
的整请求 covered 预检；两种后端的 instance 排除都按 exact scope 设置，EL 使用 native
`ANNOTATION:` + `INSTANCE:` 形态。同名
alive session 返回 `SESSION_EXISTS`；同一 native 进程的其它 alive name 返回
`SESSION_CAPACITY_EXCEEDED`。xcov 不比较旧、新 VDB，不复用旧 backend，也不隐式关闭后重开。
需要切换 VDB 时，调用方必须先显式执行 `session.close`，再发起新的
`session.open`。`fake`、`reuse`、`reopen` 都不是公开参数，字符串
`target.vdb:"fake"` 也没有特殊含义；`FakeCoverageBackend` 只允许测试通过
`SessionManager` 的 backend factory 注入。

显式 `urg` 路径的首次 exclusion 操作启动独立原生进程，默认与 strict 均使用同一 C++ 实现。
构建使用 `make xcov`；部署须携带 `xcov/libexec/xcov-npi-worker`。
Python 不加载 coverage 的厂商绑定，也不探测旧版签名；worker 内部独占 NPI 生命周期和句柄，
进程间只传结构化 JSON 与会话内对象 ID。worker 失败返回 `NPI_WORKER_LOST`，不自动重启或重放变更。
worker 默认继承站点环境，不强制改变厂商内存分配器。只有本机复现分配器故障并完成
对照后，才在仓库外设置 `XVERIF_XCOV_NATIVE_USE_MALLOC=1`；该选项只为 coverage
worker 设置 `VCS_USE_MALLOC=1`，不改变 MCP、URG、xdebug 或其它 EDA 进程。
选项仅接受 `0` 或 `1`；未设置时保留站点已有的 `VCS_USE_MALLOC`，非法值在启动前
返回 `NPI_ALLOCATOR_INVALID`。这不是自动 fallback，也不表示所有 Verdi 安装都需要它。


### 可复现输入：run manifest

`target.run_manifest` 是可选的 provenance gate。提供时，xcov 在打开 UCAPI、运行 URG 或
启动原生 NPI 前校验 `xcov.run-manifest.v2` 的 `state:"published"`，以及相对 manifest 文件的
`resources.vdb.path`、资源类型、`sha256-entry-tree-v2`、真实 regular-file 总字节数、
file/directory/symlink 计数和 SHA-256。目录摘要对 entry type、路径长度、路径、文件大小与
独立内容摘要做无歧义编码；symlink 只编码 link target 且从不跟随。不匹配返回
`RESOURCE_PROVENANCE_MISMATCH`，不会启动后端；未提供则保持既有打开行为。

```json
{"api_version":"xcov.v1","action":"session.open","target":{"vdb":"merged.vdb","run_manifest":"run-manifest.json"},"args":{"name":"cov0"}}
```

```json
{"schema_version":"xcov.run-manifest.v2","state":"published","resources":{"vdb":{"path":"merged.vdb","kind":"directory","hash_version":"sha256-entry-tree-v2","size_bytes":4096,"file_count":8,"directory_count":3,"symlink_count":1,"sha256":"<64-hex-sha256>"}}}
```

查询 code coverage summary：

```json
{"api_version":"xcov.v1","action":"code_coverage.summary","target":{"session_id":"cov0"},"args":{"group_by":"metric","metrics":["line","toggle","branch","condition","fsm"]}}
```

按通配过滤 scope：

```json
{"api_version":"xcov.v1","action":"scope.search","target":{"session_id":"cov0"},"args":{"query":{"include_patterns":["*u_uart*"],"exclude_patterns":["*uvm*"],"match_field":"full_name"}}}
```

导出 code coverage 详情（**每次 export 触发一次 URG，尽量一次提交多个 instance**）：

```json
{"api_version":"xcov.v1","action":"export.code_coverage","target":{"session_id":"cov0"},"args":{"scopes":["uart_tb.u_uart","uart_tb.u_ctrl"],"metrics":["line","branch"],"output":{"path":"coverage_artifacts"}}}
```



assert 汇总：

```json
{"api_version":"xcov.v1","action":"assert.summary","target":{"session_id":"cov0"}}
```

导出 code coverage 未达标项：

```json
{"api_version":"xcov.v1","action":"export.code_coverage","target":{"session_id":"cov0"},"args":{"scopes":["uart_tb.u_uart"],"metrics":["line","toggle"],"output":{"path":"coverage_artifacts"}}}
```

导出 functional coverage 未达标 bin：

```json
{"api_version":"xcov.v1","action":"export.functional_coverage","target":{"session_id":"cov0"},"args":{"output":{"path":"functional_coverage"}}}
```

导出 assertion coverage：

```json
{"api_version":"xcov.v1","action":"export.assert","target":{"session_id":"cov0"},"args":{"scope":"uart_tb","output":{"path":"assert_coverage"}}}
```

## Exclusion 管理

仓库长期维护三份 CSV source of truth：

```text
coverage_exclusions/
├── code_exclusions.csv
├── functional_exclusions.csv
└── assertion_exclusions.csv
```

CSV 用 `# source_file=...` 划分连续源码分组；`reason` 必填，同一
源码文件只能出现一个连续分组。CSV 只保存可移植的语义 selector；xcov 不读写、
拼接或解释原生 EL 文本。

原生 EL action：

- `exclude.list`：列出 merged test 的 compile/report-time exclusion，并给出当前
  session 的 `coverage_ref`。
- `exclude.load`：按输入顺序加载一个或多个 EL；C++ 后端使用 UCAPI load 语义，Python
  参考后端使用原生 NPI union 语义。
- `exclude.add`：每个 `coverage_ref` 或 export gap 都必须携带非空 `reason`；reason 仅保存在当前 session
- `exclude.remove`：按精确 `coverage_ref` 撤销 report-time exclusion
  before/after，返回 `changed`、`already_in_state`、
  `immutable_compile_time` 或 `failed`。
- `export.exclude` 导出当前 report-time 排除。Python 后端保存已加载的 EL 状态时，会在独立进程重放并核对对象集合。原文件的注释、来源和复核记录由输入原件保留。
- `exclude.unload_all`：仅在 `confirm:true` 时清除全部 report-time exclusion，
  不用于单项删除。

```json
{"api_version":"xcov.v1","action":"exclude.add","target":{"session_id":"cov0"},"args":{"coverage_refs":[{"coverage_ref":"xcovref.v1:<sha256>","reason":"确认无法在当前配置下触发"}]}}
```

两种后端的 `exclude.add` 都支持 `coverage_refs` 与 `exports`。URG 导出记录中的
`path#gap_id` 标识报告中的缺口，精确引用排除使用本次会话注册的 `xcovref.v1`。

```json
{"api_version":"xcov.v1","action":"exclude.add","target":{"session_id":"cov0"},"args":{"coverage_refs":[{"coverage_ref":"xcovref.v1:<sha256>","reason":"非法输入组合"}]}}
```

关闭 session 不允许静默丢失尚未持久化的 reason。存在 dirty reason 时，普通
`session.close` 返回 `UNPERSISTED_EXCLUSION_REASON` 并保留可继续查询/导出的 live session；
只有显式传入 `{"confirm_discard_reasons":true}` 才关闭并报告丢弃计数。完成排除后应先调用
`exclude.csv.export`，将当前 session 中具备可移植身份的 exclusion 原子合并到四类 CSV；
再调用 `export.exclude` 导出原生 EL。EL 本身不保存独立的 reason 字段，但 C++/ucapi
后端会从 EL Format Version 2 文本解析 `ANNOTATION`，把带注解的 code/assert/functional/
container 条目恢复成结构化 CSV 行；没有 `ANNOTATION` 的条目不会写入 CSV，并通过
`el_reason_unknown=true` 明确告警。Python 参考后端仍把 EL 导入视为没有 reason。只有
CSV export/compile/apply 成功才把 reason revision 标记为已持久化。

```json
{"api_version":"xcov.v1","action":"exclude.csv.export","target":{"session_id":"cov0"},"args":{"directory":"coverage_exclusions"}}
```

导出 JSON 只保存 `xcov.urg_semantic.v1` 语义身份，不启动 NPI，也不泄露或持久化
NPI traversal path/handle。`exclude.add` 首先用 URG hierarchy 拒绝未知 scope，随后才
惰性启动 NPI，并在 exclusion 阶段做必要遍历，把所选 gap 唯一解析成临时 target。
line/condition/branch/toggle 保持原子提交；只有 FSM 允许因 NPI 不可见对象返回
`partial_success`，响应逐 gap 标明成功或失败。旧 artifact 在目标已被排除后可能因
NPI score 视图隐藏而不再可解析，应重新导出当前 gap，不会调用不稳定的低层查询强行恢复。

functional 导出只运行一次 URG，完整展开交叉及自动 bin，并校验报告总数。
若 NPI 只支持排除整个自动 bin 范围，必须把范围内所有 gap 以相同 reason 一次提交；
部分选择或原因冲突会在修改前报错，不会扩大排除范围。CSV 保存实际 NPI 范围身份。

```json
{"api_version":"xcov.v1","action":"exclude.load","target":{"session_id":"cov0"},"args":{"paths":["code.el","functional.el","assertion.el","container.el"]}}
```

CSV action：

- `exclude.csv.validate/apply/compile/format` 分别负责静态合同、session 应用、四 EL
  发布和稳定排序；CSV 工作流不读取 Git 状态或 commit。
- apply/compile 对每行要求恰好一个 score object；零匹配或多匹配都会明确失败。
- `compile` 先完成四类 validate/resolve/apply，在同一输出目录写临时 EL；全部成功
  后发布 `code.el`、`functional.el`、`assertion.el`、`container.el`，随后按该顺序重新加载。
  任一记录失败不发布产物，并恢复 compile 前的 session exclusion。
- `format` 默认 check，只有 `write:true` 才写文件。

```json
{"api_version":"xcov.v1","action":"exclude.csv.compile","target":{"session_id":"cov0"},"args":{"directory":"coverage_exclusions","output_directory":"coverage_exclusions"}}
```

## URG 对齐语义

`code_coverage.summary`、`metrics.list` 和 `scope.summary` 直接使用 URG
`session.xml` 的 subtree score：

- Line：`npiCovStmtBin`
- Condition：`npiCovConditionBin`
- Toggle：`npiCovToggleBin`
- Branch：`npiCovBranchBin`
- FSM：`npiCovTransBin`
- Assert：`npiCovAssert`、`npiCovCoverProperty`、`npiCovCoverSequence`

父 scope 的 metric 已经包含 subtree，不能再累加 descendants。多 metric scope 的
`coverage_pct` 按 URG SCORE 语义取所选 metric percentages 的算术平均；因为不同
metric 的计数单位不可相加，多 metric scope 不返回 aggregate covered/coverable/missing。

显式 `urg` 后端的 `functional_coverage.summary` 采用 URG group 页的 TYPE 视图：每个唯一 variant 一行，
用直接 coverpoint/cross 的 TYPE 权重加权其百分比。计数是未加权 bin 个数，零权重点的 bin
仍计入个数；`goal` 是达标阈值，不重新缩放 score。INSTANCE 权重和分数不与 TYPE 混用。
point/cross 默认用短名，重名时使用包含 TYPE 的完整名称，避免不同组的同名点被合并。
`scope.summary` 和 `metrics.list` 的功能百分比取 XML Coverage Instance 的 Group 计数比（计数可能包含权重），无实例时取 variant 的 Group 计数。
这些逻辑归属不会伪造 RTL instance，`scope.*` 的设计层级保持来自数据库。

固定 XML 对空组和全零权重组可能完全省略 TYPE 元数据，无法区分 0/0 与有 bin 但不计分。
这时对应的功能汇总行将分数和计数保留为 `null`。涉及该指标的 scope 行保留
`coverage_pct: null` 并省略空的 `functional_pct`。响应会返回 `analysis_complete=false`
和 warning，点/cross 列表也可能不完整。正常组仍返回可核查数据，不能将未知值当作零覆盖。
真实分数对照见 [功能覆盖 fixture](fixtures/functional_scores/README.md)。

## Action 合同

dispatcher 在填充 `request_id/target/args` 默认值前，先使用 action-specific request
schema 校验原始请求；top-level、`target`、`args`、`query`、`sort`、`limits` 和
export `args.output` 的未知字段都会返回 `SCHEMA_INVALID`。handler 返回后、公开输出
前还会使用同一 action 的严格 response schema 校验结果。普通查询只在 `args.limits`
控制 inline 数量；三个 coverage report export 写 JSON/XOUT，`urg` 后端另保留原文，`export.exclude` 写原生
EL。

惰性原生 NPI exclusion backend 在初始化时绑定唯一的已声明 method/signature 合同，并且每次
调用只执行该签名一次。缺失方法、参数不匹配、调用异常、遍历返回非 iterable，
以及必需事实类型错误都会返回 `NPI_CONTRACT_VIOLATION`，错误中包含 operation、
method、expected_signature 和 cause；不会改用零参数签名，也不会把异常转换成
`None` 或空列表。错误响应省略 `summary`/`data`，不能被当作完整 coverage 结果。
worker 的超时、崩溃和原生错误保留 `NPI_WORKER_LOST`、`NPI_NATIVE_FAILED` 等原始诊断，
不改写成一般的合同错误。关闭时仍会报告本次超时；已经失效的会话允许显式清理。

`SessionManager` 会强制把真实 NPI、测试 Fake 和 factory 注入 backend 包装成同一个
严格 adapter。`summary/tests/scopes/items` 在 action 可见前统一校验；coverage item
按 metric/type 明确区分 score-bearing row、context/container 和 assertion count
bin。score 的 primitive、值域、`covered <= coverable`、`missing`、百分比、status
和 evidence 任一不一致都会 fail-closed：真实 NPI 返回
`NPI_CONTRACT_VIOLATION`，注入 backend 返回 `BACKEND_CONTRACT_VIOLATION`。
backend/action 合同不接受 `-1` score/count sentinel；不适用值必须是 JSON `null`。
原生 NPI adapter 只把文档定义的 SDK “不适用”返回值映射为 `null`，未知或位置错误的
负值仍由统一边界拒绝。

- `scope.summary`：返回当前层次的扁平非空覆盖率字段（省略冗余 `name` 与为 `null` 的
  `*_pct`），例如 `full_name`、`coverage_pct`、`line_pct`、`toggle_pct`、`branch_pct`、
  `condition_pct`、`fsm_pct`、`assert_pct`、`functional_pct`；不输出 summary XML 无法稳定提供的
  file/line evidence，也不输出 parent/depth/type/def_name。
- `scope.children` / `scope.search`：只返回 `full_name/coverage_pct`（省略冗余 `name`，
  `query.match_field="name"` 与 `sort.by="name"` 按 `full_name` 叶子名生效），用于定位
  hierarchy 路径和快速查看当前覆盖率。
- `code_coverage.summary`：只支持按 `metric` 或 `scope` 汇总代码覆盖率；不输出
  name/full_name/functional_pct，且 `group_by=scope` 省略常量 `metric="summary"`；不支持 source file/type summary。
- `export.code_coverage`：详细 code coverage 导出；首次读取同一内容身份时生成 URG
  summary，后续命中缓存。尽量一次提交多个要查看的 instance。响应 `items[]` 精简为
  `{"scope","directory","metrics":[...]}`；按 scope 分目录、按 metric 输出 JSON/XOUT，
  完整 URG 原文只在 bundle 根目录的 `raw/modinfo.urg.txt` 保存一份。
- `functional_coverage.summary`：按 covergroup、coverpoint 或 cross 汇总功能覆盖率，
  不输出 metric/name/full_name/score_basis/score_item_count/raw_* 字段，包括
  raw_coverage_pct；summary 不提供 bin 级结构。
- `query.match_field` 与 `sort.by` 都是 action-specific enum；拼错或选择该 action
  不支持的字段会在执行前返回 `SCHEMA_INVALID`。显式 `metrics`/`levels` 必须是
  非空数组，空数组不会回退成默认全集。
- `code_coverage.summary` 的 `metrics` 只接受 line/toggle/branch/condition/
  fsm/assert；functional metric 只能通过 `functional_coverage.*` 查询。


- `assert.summary`：精简输出 `full_name`、标量 `status`（`covered|not_covered|excluded`）、
  `attempts` 与 `real_successes`；不输出 kind/category/severity/failures/
  incomplete/first_match/file/line。详细报告请使用 `export.assert`。

## 文件导出

解析失败返回原始 `URG_DETAIL_PARSE_INCOMPLETE` 及对象/计数信息，
`error["detail.diagnostic_path"]` 指向受控输出根内的 `.xcov-failed-*` 诊断目录。
保留已生成的 URG 原文及未完成产物，原成功路径不会发布；应先检查原文再清理该目录。
失败诊断不能当作完整 bundle，摘要查询成功也不代表明细导出成功。

功能覆盖报告的展开缺口表之后，可能紧接 Variable 的 `User Defined Bins`，或 Cross 的
`User Defined Cross Bins` / `Automatically Generated Cross Bins` 附表。附表中的
`Excluded/Illegal` 项不计入 gap；解析器按当前对象类型和名称识别边界，并在报告提供
数值摘要时逐对象核对未覆盖数量。未知标题、缺失明细、数量不符或未展开的缺口仍明确报错。

`export.code_coverage` 不输出 Markdown。它要求 `scopes` 指定一个或多个具体 elaborated
instance，在 `output.path` 下建立秒级时间戳目录，并为每个 instance、每个请求 metric
分别输出 JSON 和 XOUT；`xcov_code_coverage_bundle.v2` 只在根目录保存一份
`raw/modinfo.urg.txt`。`navigation.json/xout` 使用总体 `session.xml`
提供直接子实例的 subtree 统计；metric detail 严格只表示所选 instance 自身。

Line、condition 与 branch detail 均使用 `xcov.code_coverage.<metric>.v2` 单一分组合同
（消除 `gaps` 与 `*_groups` 双存，`coverage_ref`/`name`/`full_name` 直接附着在分组
`uncovered` 条目上，空 `non_actionable` 省略）：line 只列出存在缺口的过程块，以 context 表
发布局部覆盖率并紧接 uncovered statement 表；condition 按源码位置和 marker term 分组，
同一 values 的 EXPRESSION/SUB-EXPRESSION 合并为一个语义 gap。Condition 的
`coverage_object_gap_count` 对应 URG 原始 missing，`gap_count` 对应实际需要补的语义
组合。Branch v2 支持 if/case/casez/casex/ternary decision，连续赋值三目可独立成组，
过程内三目保留在所属 decision path。三类 XOUT 的 uncovered 表都不重复输出固定 status。

`export.functional_coverage` 与 `export.assert` 保留 URG 原文并导出精简 JSON（省略空字段、
重复 `name==bin`、空 `evidence` 与常量 `covered:0, coverable:1`）和按 metric 定制的紧凑 `.xout`
列（`assert.xout`: `gap_id/scope/kind/full_name`；`functional.xout`: `gap_id/scope/covergroup/coverpoint/cross/bin`）。

在显式 `urg` 后端，模块归属只依据 `Module self-instances` 表。`Parent` 和 `Subtrees`
中的引用不参与匹配，实例名末尾的 `(x)` 和 `(X)` 作为排除注记处理。
Line 支持 `.svi` 接口源码。Branch 还可用 `ID/LINE` 表核对三目条件与源码行，
跳过不可达、排除及非法状态，保留后续未覆盖行。Toggle 的 JSON 与 XOUT 使用
`xcov.code_coverage.toggle.v2`，按位解析多维数组的 `Other bits of`，扣除同一表内已显式
列出的位，核对缺失边沿总数。`gap_count` 统计缺口行，`coverage.missing` 统计缺失边沿。

`export.functional_coverage` 通常保留 `grpinfo.txt`。若 URG 成功但省略此文件，
仅在当前 VDB 和 EL 与已验证的缓存一致、所选 TYPE 与实例的点及 cross 都有完整的
整数计数、可覆盖总数非零且无缺口时，才发布空的 `functional.json` 与 `functional.xout`。
响应的 `warnings` 会提示缺失的报告和复核依据。输出目录同时保存 `functional_summary.xml` 和 `functional_empty_proof.json`，
后者含选择范围、摘要 SHA-256 与明细计数。无法证明时返回 `URG_ARTIFACT_MISSING`。
已有但为空或异常的文件不能代替有效报告。

## XOUT 输出

one-shot XOUT 使用人读 summary/filter/table 格式：

```text
@xcov.<action>.v1

summary:
  total_count: 2

items:
  full_name  coverage_pct
  top        95.0
```

renderer 不使用隐藏行数上限，也不输出 `XOUT_BEGIN/XOUT_END`。XOUT 首先用于减少
JSON 标点、键名和重复层级带来的 token 开销，易读性是附带收益；只有调用方确实
需要完整结构、字段级程序访问或无损消费时才选择 JSON。stdio-loop 的 JSONL
envelope 负责 framing。
stdio-loop 外层承载 `request_id/api_version/action/ok`；内层 XOUT payload 不重复这些
framing 字段，header 仍保留 action 合同标识。

所有列表/扫描成功响应使用稀疏完整性合同：`total_count`/`returned_count` 保留，仅在未完成
或截断时显式输出 `scan_complete=false`、`analysis_complete=false`、`response_truncated=true`
与 `truncation_scopes`。顶层响应已退役 `meta`、`tool` 与空 `warnings`，成功响应省略 `error`，
错误响应省略 `summary`/`data`。

错误对象没有嵌套 `detail`，只有附加诊断使用字面键名 `detail.*`。
基础字段为 `code/message/recoverable/error_layer`，按需附
`invalid_arg/expected/received/received_type/available_values/did_you_mean/`
`required_any_of/mutually_exclusive/requires/correct_example/missing_name/missing_resource/`
`next_actions/cause_code` 及路径/解析/URG 诊断字段。XOUT 与 JSON 投影使用同一 error 字段集合。

导出路径使用 `args.output.path`：

- 相对路径写到 `.xverif/xcov_exports/`。
- 包含 `..` 的路径会被拒绝。
- 绝对路径必须显式设置 `output.allow_absolute_path=true`，并位于
  默认导出根或 `XVERIF_XCOV_EXPORT_ROOTS` 声明的允许根目录内；该开关不绕过根目录检查。
- 任一中间路径为 symlink、规范化后逃逸允许根或发布预算超限都会 fail-closed；要求新建的
  report bundle 还会拒绝既有目标。文件/目录在同一文件系统 staging 中完整生成、校验并
  fsync 后才发布；CSV 多文件更新会先保留逐文件 backup，任一步失败即按逆序恢复。

请求 transport 上限为 1 MiB；inline response 上限为 16 MiB，并硬限制最多 10,000 行。
固定 summary 的单 artifact 上限为 1 GiB、全部 artifact 合计 2 GiB；scope、typed row、gap、CSV
文件/record/field 也有前置 hard budget。超限返回 `REQUEST_BUDGET_EXCEEDED`、
`RESPONSE_BUDGET_EXCEEDED` 或 `RESOURCE_BUDGET_EXCEEDED`，不会先构造无限内存对象再截断。

## 日志

xcov home 状态统一位于 `~/.xverif/xcov`，工作区缓存默认位于 `.xverif/xcov/cache`，
默认导出位于 `.xverif/xcov_exports`；不会生成 `~/.xcov` 或工作区 `.xcov`。

xcov 日志默认写入：

```text
~/.xverif/xcov/sessions/<session_id>/owners/<pid-start_nonce>/session.json
~/.xverif/xcov/sessions/<session_id>/owners/<pid-start_nonce>/logs/actions.ndjson
~/.xverif/xcov/backend/sessions/<session_id>/owners/<pid-start_nonce>/logs/lifecycle.ndjson
~/.xverif/xcov/backend/sessions/<session_id>/owners/<pid-start_nonce>/logs/transport.ndjson
```

日志事件包含 `ts/event_id/pid/layer/component/session_id/action/phase/ok/context`，
不会记录完整大型 `items` payload。每个进程实例只写自己的 owner shard；manifest 使用同目录
唯一临时文件、fsync 和原子替换，NDJSON 使用进程内 mutex 与 `O_APPEND` 单记录写入。日志或
manifest 写入失败不会伪装成功，
`session.status/session.list/session.doctor` 的 `observability` 会报告 failure count 和最近错误，
stderr 只输出 operation/error type，不泄露路径或 payload。

## 审阅材料

- API 能力审计：[docs/coverage-api-capability.md](docs/coverage-api-capability.md)
- 全量 action 与 `xout` 合同样例：[docs/action-xout-examples.md](docs/action-xout-examples.md)

## 大型 summary 回归 fixture

`xcov.large_summary` 只在仓库中保存 generator、Makefile recipe 和 semantic probe，不保存
生成 RTL、simv、VDB 或 URG report。正式准备入口为：

```bash
XVERIF_TEST_EXECUTION_ENV=host .conda-xverif/bin/pytest --xverif-prepare xcov.large_summary
```

generator 固定产生 3,000 个不同 leaf module 和 3,000 个实例，加 top 共 3,001 个 instance
scope；每 leaf 有 25 个端口，其中 10 个为 128-bit data port，仿真 256 cycles，RTL 恰好
375,053 行。VCS recipe 使用 `-full64`，probe 再使用
`urg -full64 -xml_verbose -format text -show summary` 验证六件套、root 六类 metric、functional
和 assertion typed node。FixtureStore fingerprint 覆盖三个 source、builder/probe argv、timeout、
`VCS_HOME` 和 `VERDI_HOME` 工具兼容身份；只有 `--xverif-prepare` 构建，regression/nightly
只消费已发布 cache，cache miss 是 usage error，不会自动仿真或降级。

正式消费门禁：

```bash
XVERIF_TEST_EXECUTION_ENV=host .conda-xverif/bin/pytest \
  --xverif-gate regression --xverif-suite xcov.large_summary
```

该 suite 验证 3,001 scopes、code/assertion/functional 三类 typed IR、root SCORE、read-only
其中 Python 参考路径验证零 pynpi、cold 恰好一次 URG 和 warm 零 URG；1,000/10,000 scope 的严格 2N adjacency 操作数
门禁保留在 `xcov.unit`。

## 测试入口

```bash
# C++/UCAPI focused suites
.conda-xverif/bin/pytest --xverif-gate regression --xverif-suite xcov.unit
.conda-xverif/bin/pytest --xverif-gate regression --xverif-suite xcov.cpp_parity
.conda-xverif/bin/pytest --xverif-gate regression --xverif-suite xcov.cpp_actions
# merged coverage 矩阵（code-only / functional-only / mixed，双后端）
XVERIF_TEST_EXECUTION_ENV=host .conda-xverif/bin/pytest \
  --xverif-gate regression --xverif-suite xcov.coverage_matrix
# 全量回归
XVERIF_TEST_EXECUTION_ENV=host .conda-xverif/bin/pytest --xverif-gate regression -n auto
```

`xcov.coverage_matrix` 的 `full_merged` 保留 4 个交叉缺口，`full_covered` 遍历所有 8 种
组合。两者分别验证缺口导出与零缺口证据。该 fixture 还覆盖不同用例、同用例重复、
code-only、functional-only 和 mixed merge，并对 `ucapi` 与 `urg` 后端逐项对比。
`xcov.cpp_parity` 对比 C++/UCAPI 与 Python `urg` 参考后端。已知限制以
[doc/agents/xcov-ucapi-plan-v2.md](../doc/agents/xcov-ucapi-plan-v2.md) 的
“剩余已知限制”为准。

## 当前限制

- summary 查询固定使用 merged selection；请求 schema 不接受 per-test `test` selector。
- `exclude.add exports` 在 `ucapi` 与显式 `urg` 后端均支持；外部 loaded EL 回灌依赖
  source EL 仍存在。
- 已知限制（loaded EL 重放/删除、0-coverable instance、多 family O(K²)、事务 baseline
  TMPDIR fail-closed 等）以
  [doc/agents/xcov-ucapi-plan-v2.md](../doc/agents/xcov-ucapi-plan-v2.md) 为准。
- source file/type 和 functional bin 不属于 summary 合同；需要具体 gap 时使用对应 export。

### URG 后端的 Native worker 退出边界

V-2023.12-SP2 的 libucapi 后台 PdrDomainNameReader 在线程尚未退出时调用
`npi_cov_close` 可触发 SIGSEGV。worker 的 `close/end` 发送成功响应后直接退出进程，
由 OS 回收内存、文件及 license socket，不调用存在竞态的数据库析构/全局析构。
所有 EL 必须通过显式 save 持久化；关闭不会自动保存。异常退出和超时返回
`NPI_WORKER_LOST`，不会自动重放变更。这个 workaround 不改变 URG/VCS/xdebug 的 CPU 配置。

普通句柄按引用计数释放，不再永久固定所有遍历对象。SDK 自身持有的 functional
对象可能持续到数据库退出；整个 worker 的资源最终在 close 时统一回收。
读取按实例合并指标、预取有限层次的条目属性，采用紧凑向量协议；release 合并到
下一次 RPC（积累 1024 个时主动 flush）。修改、load 和 unload 会使状态快照失效，
跨 test 的读取也会重新取值。公开结果不截断来换取速度。同一后端操作的全部 RPC 共用 600 秒期限，
close/end 请求为 5 秒；没有常驻监控线程或自动重试。

先在设置好 `VERDI_HOME` 的环境运行 `make xcov`。worker 启动握手核验协议和
编译时的 SDK 路径、库大小及修改时间；不一致返回 `NPI_SDK_MISMATCH`，需显式
重新构建，不临时编译、不改用 Python binding。正常只读 URG 路径不会启动 worker。


### 原生 coverage 初始化等待

`XVERIF_XCOV_NATIVE_INIT_TIMEOUT_SECONDS` 可在本机 MCP/EDA 环境设置 NPI 初始化
等待上限，默认 120 秒，必须为 `(0, 3600]` 的有限秒数；用于握手和 `init`，不会缩短
VDB 打开或其它原生 RPC 的既有 120 秒期限，也不改变 URG 的执行期限。
设置后需显式关闭已有会话并重新连接。先导出尚未保存的 exclusion reason 和 EL。

超时仍返回 `NPI_WORKER_LOST`，`detail.failure_kind=timeout`，附带 operation、
elapsed_seconds、timeout_seconds 和可用的 diagnostic_path。每个 worker 的
`native-status.json` 记录初始化/打开阶段；超时时在 Linux 上尽力记录该 worker
自身 TCP 连接的地址、端口、状态和重传数，不读取网络 payload 或许可证环境内容。
诊断写入失败不掩盖原始错误。`init` 超时可能涉及许可证和网络，不能一概判为缺 feature。

不可恢复的 RPC 失败会立即终止并回收 worker；Linux 上拥有它的 Python 进程
意外退出时，worker 也由内核终止，即使正卡在厂商初始化中。新 wrapper 与 native
worker 必须一起部署；没有自动重试、重放 mutation 或切换 backend。


### 测试依赖边界

`xcov.unit` 保留 CSV、解析器、schema 和 stub 合同测试，不需要 NPI 或生成 VDB。
真实 exclusion/worker 生命周期归入 `xcov.exclusion_npi`，真实 MCP coverage 用
`xverif_mcp.coverage_real`；两者明确声明 fixture 和 EDA 依赖，未准备环境时不能跳过冒充通过。
普通 `xverif_mcp.process` 不再因为少数真实 coverage 用例而要求整个 suite 准备 VDB。

### 重现运行开销对照

准备好的 `xcov.exclusion`、`xcov.comprehensive` 缓存可用于以下宿主机测量。
`--package-root` 必须指向待测 checkout 的 xcov 包根，原生版本先在该 checkout
执行 `make xcov`。输出记录完整结果摘要、每轮耗时、父子进程合计 CPU 及进程树 RSS；
测量线程仅存在于本脚本，生产运行不采样。脚本另核验排除/取消、EL 保存/卸载/重载，
不修改输入 VDB；输出目录须预先存在。

```bash
benchmark_dir=$(mktemp -d)
XVERIF_TEST_EXECUTION_ENV=host .conda-xverif/bin/python xcov/tools/benchmark_runtime.py \
  --package-root "$PWD/xcov" --fixture-root "$PWD/.xverif-test-cache/fixtures" \
  --output "$benchmark_dir/result.json"
```

基线与候选应交替串行测量，比较相同 fixture 的 `result_digest` 和行数，再比较耗时、
CPU、RSS；不要与构建或回归同时运行。license 初始化等待单独记为 `open_sec`，
不能将外部等待差异当作算法改进。`--include-large` 另外消费 `xcov.large_summary` 缓存，
对其一个宽位信号实例读取全部 code metrics，验证较大结果集；不扫描全部 3,001 scopes。
`--rounds 500` 可观察长会话内存趋势；当前 SDK
仍会保留部分内部对象，观察值不代表无限会话内存不增长，close 必须确认 worker 已退出。
