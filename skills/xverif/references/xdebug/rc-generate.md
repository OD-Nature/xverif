# xdebug nwave.rc.generate 参考

`nwave.rc.generate` 根据外部 JSON 配置生成 nWave `signal.rc`。xdebug 会使用包含 fsdb 的 `session_id` 校验信号是否存在、marker 时间是否合法，然后写出 rc 文件。

生成配置时默认省略信号 `radix`，尤其是枚举和类型未确认的信号；不要全量套用 hex。
地址、数据可单独指定进制，用户明确要求枚举显示数字时除外。详见[枚举名称与 radix](#枚举名称与-radix)。

第一版约束：

- 配置文件只支持 JSON。
- 配置里的信号路径使用点分层次，例如 `top.u.sig[3:0]`。
- 生成 rc 时根据 FSDB 的真实 scope 转换层次路径，例如 `/top/u/sig[3:0]`；结构体/union 成员保留点号，例如 `/top/u/packet.opcode`。
- 支持 `addSignal`、`addSignal -w analog`、`addExprSig`、`addGroup/addSubGroup`、`cursor/marker/userMarker/zoom`。
- group 配置不接受 `expanded`；生成的 `addGroup` / `addSubGroup` 固定不带 `-e`。
- 每个子分组以同名 `endSubGroup` 闭合；嵌套与相邻子分组保持配置层次。
- 第一条非注释 RC 语句固定为 `windowTimeUnit 1ns`；配置中不得出现 `window_time_unit`。
- `user_markers[].time` 必须是带单位的时间字符串，生成的 `userMarker` 使用无后缀 ns 数值。
- 不写 `openDirFile` 和 `activeDirFile`。
- 普通信号和表达式 alias 都必须在 FSDB 中存在；校验失败不写入或覆盖 rc，不支持 `allow_invalid`。

## JSON request

```json
{
  "api_version": "xdebug.v1",
  "action": "nwave.rc.generate",
  "target": {
    "session_id": "case_a"
  },
  "args": {
    "config_path": "wave_view.json",
    "output": {
      "path": "signal.rc"
    }
  }
}
```

参数：

| 字段 | 说明 |
| --- | --- |
| `args.config_path` | 必填；rc 配置 JSON 文件路径 |
| `args.output.path` | 必填；生成 rc 文件路径 |

## 配置示例

```json
{
  "file_time_scale": "1ns",
  "signal_spacing": 5,
  "cursor": "120ns",
  "main_marker": "120ns",
  "zoom": {
    "begin": "0ns",
    "end": "500ns"
  },
  "groups": [
    {
      "name": "ClockReset",
      "signals": [
        "top.clk",
        {
          "path": "top.rst_n",
          "radix": "bin",
          "height": 15
        }
      ]
    },
    {
      "name": "Analog",
      "signals": [
        {
          "path": "top.u_adc.sample[11:0]",
          "waveform": "analog",
          "height": 40,
          "analog": {
            "display_style": "pwl",
            "grid_x": true,
            "grid_y": true,
            "unit": "m"
          }
        }
      ]
    },
    {
      "name": "AXI",
      "subgroups": [
        {
          "name": "AW",
          "signals": [
            "top.u_axi.awvalid",
            "top.u_axi.awready",
            {
              "path": "top.u_axi.awaddr[31:0]",
              "radix": "hex",
              "notation": "unsigned",
              "height": 15
            }
          ],
          "expr_signals": [
            {
              "name": "aw_fire",
              "bit_size": 1,
              "notation": "UUU",
              "expr": "$valid & $ready",
              "signals": {
                "valid": "top.u_axi.awvalid",
                "ready": "top.u_axi.awready"
              }
            }
          ]
        }
      ]
    }
  ],
  "user_markers": [
    {
      "name": "reset_done",
      "time": "120ns",
      "color": "ID_YELLOW5",
      "linestyle": "solid"
    }
  ]
}
```

## 生成规则

点分路径转换：

```text
top.clk -> /top/clk
top.u_axi.awaddr[31:0] -> /top/u_axi/awaddr[31:0]
top.u.packet.opcode -> /top/u/packet.opcode
top.u.packets[1].header.opcode[3:0] -> /top/u/packets[1].header.opcode[3:0]
```

层次与成员的边界由 FSDB 信号的 scope/full-name 元数据确定，不能把全部 `.` 替换为 `/`。
同一路径 `top.u.packet.field`，若 `packet` 是实例，输出 `/top/u/packet/field`；若是结构体，输出 `/top/u/packet.field`。
`expr_signals[].signals` 使用相同规则。转换只读取所选信号元数据，不扫描波形值。

固定大小的 packed/unpacked 结构体数组支持整体、固定下标元素、嵌套成员和成员切片；
二维数组及结构体内的数组成员也保留下标，例如 `top.u.matrix[1][0].header.opcode`
和 `top.u.packets[1].words[0][7:0]`。这些路径必须已被 dump 到当前 FSDB。
更新工具后，应由原 JSON 配置重新生成旧 RC；工具不会自动改写已经生成的文件。

输入路径若以 `/` 开头，返回 `INVALID_ARGUMENT` 和 `cause_code=PARSE_FAILED`，提示使用点分格式。

### 枚举名称与 radix

默认省略 `radix`，生成的 `addSignal` 不覆盖 nWave 的显示方式。FSDB 保存了枚举类型时，
首次恢复 RC 即可显示 `IDLE`、`BUSY` 等枚举名称。不要对全部信号批量设置 `radix:"hex"`：
显式 `hex` 会生成 `-HEX`，使枚举显示为数字。普通地址、数据等信号可按需单独设置 radix，
枚举及类型未确认的信号保持默认；不需要为此额外扫描波形值。用户明确要求枚举显示数字时，
可以为该信号指定数字进制。例如默认保留枚举名称，同时把数据设为 hex：

```json
{
  "groups": [{
    "name": "StateAndData",
    "signals": [
      "top.u.state",
      {"path": "top.u.data", "radix": "hex"}
    ]
  }]
}
```

已有 RC 出现枚举数字时，先从原 JSON 中移除枚举信号的 `radix`，以及 `options` 中的
`-HEX`、`-BIN` 等数字显示覆盖，再调用 `nwave.rc.generate` 重新生成；不要手改 RC。
已打开的 Verdi/nWave 窗口可选中枚举信号，使用 **Waveform → Signal Value Radix →
Enumerated Literal** 立即恢复文字显示，无需重新拉入波形。
当前接口不支持 `radix:"enum"`，本机 RC 官方选项也没有 `-ENUM`，不要虚构这些参数。

### 信号显示选项

普通 signal：

```json
{
  "path": "top.u_axi.awaddr[31:0]",
  "radix": "hex",
  "notation": "unsigned",
  "height": 15,
  "color": "ID_GREEN5",
  "line_style": "solid",
  "line_width": 2
}
```

生成：

```rc
addSignal -h 15 -c ID_GREEN5 -ls solid -lw 2 -UNSIGNED -HEX /top/u_axi/awaddr[31:0]
```

analog signal：

```json
{
  "path": "top.u_adc.sample[11:0]",
  "waveform": "analog",
  "height": 40,
  "analog": {
    "display_style": "pwl",
    "grid_x": true,
    "grid_y": true,
    "unit": "m",
    "options": ["-gs2", "10"]
  }
}
```

生成：

```rc
addSignal -w analog -ds pwl -gx -gy -us m -gs2 10 -h 40 /top/u_adc/sample[11:0]
```

expression signal 推荐使用 `$alias` 引用 `signals` map：

```json
{
  "name": "aw_fire",
  "bit_size": 1,
  "notation": "UUU",
  "expr": "$valid & $ready",
  "signals": {
    "valid": "top.u_axi.awvalid",
    "ready": "top.u_axi.awready"
  }
}
```

生成：

```rc
addExprSig -b 1 -n UUU aw_fire "/top/u_axi/awvalid" & "/top/u_axi/awready"

addGroup "AW"
addSignal -h 18 /aw_fire
```

所有 `addExprSig` 会在第一个 group 前统一创建；expression 对应的 `addSignal -h 18` 则位于所属 group 内。

`raw_expr` 只是逃生口，仅当 `allow_raw_expr:true` 时允许；`raw_expr` 不做信号校验。

## 响应读取

成功时重点读：

- `summary.config_path`
- `summary.output.path`
- `summary.group_count`
- `summary.signal_count`
- `summary.written`
- `summary.valid`
- `data.validation.signals`
- `data.validation.times`
- `data.rc_preview`

失败时根据 `error.code` 和 `error.cause_code` 定位问题。

- `CONFIG_NOT_FOUND` 或 `INVALID_JSON` 表示配置文件不可读或 JSON 格式有误。
- `INVALID_ARGUMENT` 的 `PARSE_FAILED` 表示配置内容非法，`TIME_PARSE_FAILED` 表示时间值非法。
- `SIGNAL_NOT_FOUND` 的 `missing_name` 指明 FSDB 中缺失的信号或表达式操作数。
- `ACTION_FAILED` 的 `RC_PATH_RESOLUTION_FAILED` 表示路径解析失败，`WRITE_FAILED` 表示文件写入失败。

用 `data.rc_preview` 或生成的 RC 文件摘要说明生成内容。该 action 的 `args.output` 仅支持 `path`。
