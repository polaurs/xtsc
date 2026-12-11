# work-7 标准库 UTC 反向换算与 ISO 格式

**状态** 已完成 · 2026-11-27

**目标** 补齐 UTC 日期的反向换算和稳定文本表示。调用方可以从年月日时分秒构造 Unix 秒，得到结构化字段错误，并把 `DateTime` 格式化为 ISO 8601 UTC 字符串。

## 涉及文件

| 文件 | 计划 |
| --- | --- |
| [`stdlib/std.xts`](../stdlib/std.xts) | 在 UTC 时间段落增加反向 Gregorian 换算、字段校验和 ISO 格式化导出。 |
| [`examples/time.xts`](../examples/time.xts) | 展示固定时间的格式化与往返换算。 |
| [`bootstrap/verify_time.py`](../bootstrap/verify_time.py) | 覆盖正向/反向一致、闰日、非法字段、完整 `usize` 范围、ISO 输出和双路径编译器。 |
| [`README.md`](../README.md)、[`bootstrap/README.md`](../bootstrap/README.md)、[`docs/spec.md`](../docs/spec.md)、[`docs/status.md`](../docs/status.md) | 只记录已验收 API 和边界。 |

## API 边界

- `UnixSecondsResult` 使用字符串标签的判别联合。成功携带 `seconds: usize`，失败携带稳定的数值错误码。多个字段同时非法时优先级为 `1 > 5 > 2 > 3 > 4`。
- `unixSecondsFromUtc(year, month, day, hour, minute, second)` 只接受 1970 年及以后，月份、日期、时分秒必须有效，闰年按 Proleptic Gregorian 规则检查。
- 超出 `usize` 能表示的秒数时返回错误，不依赖运行时整数 trap。
- `utcIso(date)` 输出 `YYYY-MM-DDTHH:mm:ssZ`，月和日等字段固定两位。9999 年以后使用 ISO 8601 扩展年份，例如 `+10000-01-02T03:04:05Z`。
- `utcIso` 和 `formatUtc` 信任调用方提供的 `DateTime` 字段，不对手工构造的非法记录再次校验。
- 不引入本地时区、时区数据库、ISO 解析或跨平台原生调用。
- 不修改 `compiler/`、`src/` 或其他工作正在认领的驱动、解析器和标准库数学实现。

## 验收

1. 已知时间戳正向转换再反向转换，秒值完全一致。
2. 2000-02-29 有效，2000-02-30、2100-02-29、0 月、13 月、24 时、60 分和 60 秒返回对应错误。
3. `usize` 最大秒值通过 `DateTime` 反向换算恢复。
4. ISO 输出覆盖纪元、普通日期和完整 `usize` 年份。
5. 从联合包源码快照只叠加本工作改动，生成新的 stage2/stage3，并在包内资源上通过时间、数学和编辑器验收。

## 记录

- 2026-11-27：认领。先使用现有 stage2 对工作区标准库做快速编译验证，再建立独立自举包。
- 2026-11-27：实现完成。`unixSecondsFromUtc` 用 Proleptic Gregorian 日序公式反向换算，先校验字段，再用完整 `usize` 秒上限检查溢出。成功返回 `{ kind: "ok", seconds }`，失败返回稳定的 1 到 5 错误码。`utcIso` 和已有的 `formatUtc` 共用 `padYear`、`padTwo`，ISO 输出为 `YYYY-MM-DDTHH:mm:ssZ`，超过四位时按标准增加扩展年份的 `+` 前缀。
- 2026-11-27：示例增加了 ISO 输出和固定时间往返。`bootstrap/verify_time.py` 增加纪元、2000 闰日、固定时间、最大 `usize` 秒的反向换算，覆盖 1969、0/13 月、0 日、2 月 30 日、2100 年 2 月 29 日、24 时、60 分、60 秒及最大时间后一秒；ISO 精确比较覆盖四位和五位年份边界以及最大扩展年份。
- 2026-11-27：最终候选重放到当时最新的 `work-1-snapshot-scan/sources`，只覆盖 `stdlib/std.xts` 与 `examples/time.xts`。相对当前集成快照的源码差异仅为这两个文件，固定 seed 恢复包与上一版 stage2 包的源码树逐字节一致。
- 2026-11-27：integrated 包发现模块级字符串运行时回归后，最终采用同时包含 work-1 内置 `std` 调用闭包裁剪、位运算和本工作 UTC 改动的 `work-1-prune-std` 双路径自举包。未使用格式化 API 的时钟和反向换算路径恢复为零分配，完整 codegen 85 项通过。
- 2026-11-27：明确组合非法字段的错误码优先级为 `1 > 5 > 2 > 3 > 4`，并把“非法年份与非法月份同时出现”纳入回归。反向换算加入无分配符号检查；格式化信任手工构造 `DateTime` 的边界写入文档。

## 最终自举包

| 包 | 来源 | `sourceTreeSha256` | stage2/stage3 `xtsc` |
| --- | --- | --- | --- |
| [`work-1-prune-std`](../target/self-host/work-1-prune-std/report.json) | 上一版 stage2，含内置 `std` 调用闭包裁剪、位运算和本工作 UTC API | `8cbad316152a8061f0d25538e89c2bf61972beb0cf08a400c8676fdb4234d280` | `9923a2c4be61b266a22a9a8cf0474354e71c7150fd7bb0bd1b4448b1d436a47c` |
| [`work-1-prune-std-recovery`](../target/self-host/work-1-prune-std-recovery/report.json) | 固定 `seed-v2-selfhost` | `8cbad316152a8061f0d25538e89c2bf61972beb0cf08a400c8676fdb4234d280` | `9923a2c4be61b266a22a9a8cf0474354e71c7150fd7bb0bd1b4448b1d436a47c` |

两包的 `runtimeSha256` 均为 `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8`。`driver.c` 均为 `dbff928b1ba509b5fcb06fb784443dbb2b564a96d687c7750b6b8ecb293b0ab1`，`check.json` 均为 `6b4b83b6304b01fadc0ec4136f7021748395e1ce55d20930a1fcf3bfe31cc2af`。stage2 与 stage3 的全部阶段产物一致。标准库 SHA-256 为 `db2519c7606244fb86ff531cac811e764fe7af9ba4b0cb0c296412bbf4925662`，时间示例为 `4629a9795bc6313dfff1579b25c14784dd531f6ae222f8813938926ac4f1013c`。

当前 [`verify_time.py`](../bootstrap/verify_time.py) 的 SHA-256 为 `3f88ad276fa5516ce14cc80e09224317ee1f5a38bf0969d7e499e81c2c369f5a`，包含组合错误优先级和反向换算零分配门禁。

## 最终验收

```sh
python3 bootstrap/verify_time.py --bundle target/self-host/work-1-prune-std
python3 bootstrap/verify_time.py --bundle target/self-host/work-1-prune-std-recovery
python3 bootstrap/verify_std.py --bundle target/self-host/work-1-prune-std
python3 bootstrap/verify_std.py --bundle target/self-host/work-1-prune-std-recovery
python3 bootstrap/verify_driver.py --bundle target/self-host/work-1-prune-std
python3 bootstrap/verify_driver.py --bundle target/self-host/work-1-prune-std-recovery
python3 bootstrap/verify_abi.py --bundle target/self-host/work-1-prune-std
python3 bootstrap/verify_abi.py --bundle target/self-host/work-1-prune-std-recovery
XTSC_TEST_BUNDLE=target/self-host/work-1-prune-std node --test editors/vscode/test/*.test.js
XTSC_TEST_BUNDLE=target/self-host/work-1-prune-std-recovery node --test editors/vscode/test/*.test.js
```

两包的时间、数学、驱动和 ABI 验收全部通过，编辑器协议测试各 18/18。`bootstrap` 目录下的 `python3 -m unittest test_self_host -v` 通过 3 项。隔离的完整 codegen 验收输出 `Verified stage2/stage3 parity ...` 和 `Verified 85 C emitter cases and relocated C output parity; sanitizers=False`。两个阶段运行包内 `examples/time.xts` 均输出：

```text
elapsed>=5ms: true
2023-11-14 22:13:20 UTC weekday=2
2023-11-14T22:13:20Z
round-trip=true
wall-clock-ready: true
```

只执行时钟和反向换算的 `--release` 动态库为 33,704 字节，生成 C 为 19,585 字节。两代 C 逐字节一致，未包含 `runtime/strings.c`、`xts_join_strings` 或 `utcIso`/`formatUtc`，未定义符号中也没有 `malloc`、`calloc`、`realloc` 或 `free`。实际调用格式化函数时才进入字符串 arena。

## 独立验收（integrated 历史）

**结论：未通过。** integrated 候选的时间 API、包一致性、驱动、ABI 和编辑器验收通过；包内标准库导致的 C emitter 回归仍未解决，不能作为完整验收通过。

### 通过项

- 两包 `report.json` 的 37 个 `sourceFiles` 摘要、`sourceTreeSha256`、`runtimeSha256`、`stage1Sha256` 和 stage2/stage3 六项产物全部重算一致。
- 两包相对 `work-1-snapshot-scan/sources` 只有 `stdlib/std.xts` 与 `examples/time.xts` 不同；两包源码清单和 stage2/stage3 产物字节一致。`xtsc` 均为 `5c70c3a527f2952d8a20d482cba55f5d26a2adb47bba9c32077326f7c02e44a8`。
- `verify_time.py --bundle` 与 `verify_std.py --bundle` 在两个包的 stage2/stage3 均返回 0。
- 在仅含包内 `stdlib/std.xts`、`src` 和示例的临时目录中，两包四组编译运行均成功。`examples/time.xts` 输出为 `2023-11-14 22:13:20 UTC`、`2023-11-14T22:13:20Z` 和 `round-trip=true`。
- 独立探针确认 9999 年输出无正号、10000 年输出带 `+`，完整 `usize` 最大年份也带 `+`；固定时间反算得到 `1700000000`。
- `std.` 补全在两个包的阶段中均返回 0，`unixSecondsFromUtc`、`utcIso`、`formatUtc` 的签名与验收期望一致。
- `verify_driver.py --bundle` 两包均通过；`verify_abi.py --bundle` 两包均通过；编辑器测试两包各 16/16。
- `python3 -m unittest test_self_host -v` 通过 3 项。

### 阻塞项

对 `bootstrap/verify_codegen.py` 的 `template-evaluation-order` 用例，使用包内
`compiler/codegen.xts`、`stdlib/std.xts` 和 `src` 构建 emitter 后，生成 C 中
`xts_join_strings(` 出现 8 次；验收断言要求 1 次。两个 integrated 包均复现。
同一用例在 `work-1-snapshot-scan` 基线上为 1 次。交叉替换标准库验证显示：
基线编译器搭配候选标准库仍为 1 次，候选包编译器搭配基线标准库变为 8 次，
说明新增标准库内容已污染自举 emitter 的字符串运行时生成路径。程序本身仍能编译运行，
但 codegen 验收失败，不能据此宣称全套通过。

当前 `work-1-snapshot-scan` 不支持 verifier 中较新的位运算语料，完整
`verify_codegen.py --self-host` 会在 `integer-bitwise` 的 `~` 词法错误处提前退出；
因此上述失败是独立定向回归证据，而非完整 codegen 套件通过。

### 算法、错误码与 ISO 边界专项复核

**算法专项结论：通过。** Gregorian 正向与反向换算、完整 `usize` 秒边界、闰年和纪元、
错误码的单字段语义以及 ISO 扩展年份输出均未发现功能错误。**integrated 包当时的包级时间门禁未通过。**
复核期间 [`verify_time.py`](../bootstrap/verify_time.py) 从时间切片无分配检查收紧为
完整 `std` 的 `-O0` 和 `--incremental` 两种构建，当前散列为
`06904c6ee0bddcfe4b32e20f72540305b6f73e1295c564e3b9c27b0fe20b1cbd`。
两包都在 stage2 的完整 `std` 普通构建处因 `_free` 断言失败，尚未进入 stage3。
包级完整验收还受上方 `template-evaluation-order` 阻塞项影响。

验收对象仅为 `work-7-utc-roundtrip-integrated` 与
`work-7-utc-roundtrip-integrated-recovery`。两包的 `stdlib/std.xts` SHA-256 均为
`db2519c7606244fb86ff531cac811e764fe7af9ba4b0cb0c296412bbf4925662`，
`examples/time.xts` 均为
`4629a9795bc6313dfff1579b25c14784dd531f6ae222f8813938926ac4f1013c`，
stage2/stage3 `xtsc` 均为
`5c70c3a527f2952d8a20d482cba55f5d26a2adb47bba9c32077326f7c02e44a8`。
两包 `report.json` 的 37 个 `sourceFiles` 全部重算一致，`sourceTreeSha256` 均为
`fcd168f022e5afc82944a37e2ba53646ff85ea29d1b22199d198c697b6130d19`。
integrated 包的输入记录与 `work-1-snapshot-scan` 的 report 和 stage2 摘要逐字节吻合。

#### 已确认

- 旧版时间切片门禁曾让两包四代编译器通过。当前完整 `std` 门禁在两个包的 stage2
  普通构建均失败，错误为 `AssertionError: ((), b'_free', ...)`。因此当前工作区不能
  用 `verify_time.py --bundle` 的退出码 0 作为两包验收证据。
- 独立 JDN 参考与实现的 Hinnant 日序在 1970 至 2400 年的全部有效日期一致。
  再生成 162 个 XTS 实测样本，包含 18 个边界值和 144 个确定性随机 64 位值。
  integrated 的 stage2 与 stage3 都输出 `all-passed=true`。
- `usize` 最大秒正向得到 584554051223 年 11 月 9 日 07:00:15，weekday 为 4，
  反向恢复为原始秒值。前一秒、前一天和前 86399 秒均正确。最大时间加一秒、下一日
  和下一年的反向输入都返回错误码 5，没有 trap。
- 1970 年、2100 年、2300 年、2400 年、9999 年和 10000 年的边界行为正确。
  `9999-12-31T23:59:59Z` 不带正号，`+10000-01-01T00:00:00Z` 带正号，最大年份也带
  `+`。月和日的补零、u8 最大非法值和最大 `usize` 年份参数均未触发整数溢出。
- `UnixSecondsResult` 的字符串标签联合能正常收窄，成功值保留完整 `usize`，
  单字段错误码 1 至 5 与文档一致。固定时间反向换算得到 `1700000000`。
- 单独导出调用 `unixSecondsFromUtc` 的 C ABI 包装并在 release dylib 上检查
  `nm -u`，四类分配器 `_malloc`、`_calloc`、`_realloc`、`_free` 均不存在。
  reverse-only dylib 有两个阶段一致的公开包装符号。
- `verify_std.py --bundle` 在两包四代编译器均通过。两包四代运行包内
  `examples/time.xts` 都输出 `round-trip=true` 和
  `2023-11-14T22:13:20Z`。

#### 发现与剩余风险

以下为 integrated 候选当时的状态；相关 codegen、完整 `std` 无分配门禁和反向换算门禁已在最终 `work-1-prune-std` 验收中关闭。

1. **高，完整 `std` 的符号级零分配门禁失败。** 当前 `verify_time.py` 在两包 stage2
   的普通 `-O0` dylib 中观察到 `_free`。同一包装的 `--incremental` 构建进一步引用
   `_malloc`、`_free`、`_memcpy` 以及全部数学运行库函数，未通过逐项分配器断言。
   只导出日历和时钟函数、使用截取的核心时间标准库时没有分配器引用，说明问题在
   `std` 模块级字符串和增量闭包裁剪，不在日历实现。该失败与上方 codegen 阻塞项同源。
2. **低，组合非法输入的错误码优先级未定义。** 当前先检查超上限年份，再检查月和日时。
   `year > 584554051223` 且月份为 0 或时刻非法时返回 5，而不是 2 或 4。单字段行为
   正确，但记录中的“先校验字段”与这一顺序不完全一致。应明确优先级。若采用
   `1 > 2 > 3 > 4 > 5`，可把超上限年份检查移到月、日、时检查之后，并在
   `daysFromUnixCivil` 前返回 5。
3. **低，正式无分配门禁漏掉 `unixSecondsFromUtc`。**
   `bootstrap/verify_time.py` 的 `ALLOCATION_SOURCE` 覆盖时钟和正向日期函数，没有导出
   反向换算。本次临时包装验证通过，建议加入一个返回 `u8` 的
   `reverseCode(...)` 包装，使回归门禁覆盖该路径。
4. **低，`utcIso` 信任手工构造的 `DateTime`。** 正常正向换算的字段始终有效，
   但公开记录类型允许调用方构造 0 月、32 日等值，格式化后不会报错。当前文档使用
   “validated fields”描述前提，接受这一契约即可，否则应提供校验入口或返回联合类型。
5. **平台限制。** 年份上界和完整 `usize` 断言按 64 位 macOS arm64 固定。32 位
   `usize` 或其他原生 ABI 未验收，不属于本轮要求。
6. **C ABI 限制。** 直接导出返回 `UnixSecondsResult` 的函数不会进入 dylib 动态符号表，
   跨 C ABI 使用需包装为数值或记录。XTS 内部使用不受影响。

#### 建议回归

- 增加组合错误矩阵。建议固定 `(1969, 0, 0, 24, 60, 60) = 1`、
  `(SIZE_MAX, 0, 0, 24, 60, 60) = 2`、`(SIZE_MAX, 1, 0, 24, 60, 60) = 3`、
  `(SIZE_MAX, 1, 1, 24, 60, 60) = 4`、`(SIZE_MAX, 1, 1, 0, 0, 0) = 5`。
  若保留当前顺序，则应把实际顺序写入文档并断言 5 优先。
- 增加最大年份参数、最大秒减一秒、最大日期前一天，以及 4、6、9、11 月第 31 日
  返回码 3 的用例。
- 把 `unixSecondsFromUtc` 加入无分配 dylib 门禁。若体积和符号也是验收目标，再对完整
  `std` 做同一门禁并记录 50,824 字节与 34,120 字节的基线差距。
- ISO 建议补 `year=99`、`999`、`1000` 的补零边界。现有 7、9999、10000 和最大年份已
  覆盖正号切换与长年份，不构成当前功能缺口。

#### 复现命令

```sh
env XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 bootstrap/verify_time.py --bundle target/self-host/work-7-utc-roundtrip-integrated
env XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 bootstrap/verify_time.py --bundle target/self-host/work-7-utc-roundtrip-integrated-recovery
env XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 bootstrap/verify_std.py --bundle target/self-host/work-7-utc-roundtrip-integrated
env XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 bootstrap/verify_std.py --bundle target/self-host/work-7-utc-roundtrip-integrated-recovery
target/self-host/work-7-utc-roundtrip-integrated/stage2/xtsc examples/time.xts --std target/self-host/work-7-utc-roundtrip-integrated/sources/stdlib/std.xts --runtime-dir target/self-host/work-7-utc-roundtrip-integrated/sources/src --cc /opt/homebrew/opt/llvm/bin/clang --no-cache -o /tmp/time-example-integrated-stage2
/tmp/time-example-integrated-stage2
```

额外探针位于 `/tmp/xts-time-review-random.xts`、`/tmp/xts-time-review-probe.xts`
和 `/tmp/xts-review-reverse-code.xts`。它们只用临时目录和包内标准库，没有修改共享实现。

## 独立验收（work-1-prune-std 最终候选）

**结论：通过。** `work-1-prune-std` 与 `work-1-prune-std-recovery` 的包一致性、
时间与数学 API、驱动、ABI、编辑器、codegen 定向回归和隔离完整 codegen 均通过。
上方 integrated 的 8 次 `xts_join_strings` 和完整 `std` 分配失败保留为历史证据，
在本候选中未复现。

### 包一致性

- 两包均有 38 个源码文件，`sourceFiles`、`sourceTreeSha256`、`runtimeSha256`、
  `stage1Sha256` 和 stage2/stage3 六项产物全部重算一致。
- 两包源码清单相同，`sourceTreeSha256` 均为
  `8cbad316152a8061f0d25538e89c2bf61972beb0cf08a400c8676fdb4234d280`。
- `stdlib/std.xts` SHA-256 均为
  `db2519c7606244fb86ff531cac811e764fe7af9ba4b0cb0c296412bbf4925662`，
  `examples/time.xts` 均为
  `4629a9795bc6313dfff1579b25c14784dd531f6ae222f8813938926ac4f1013c`。
- 两包 stage2/stage3 的六项产物完全一致。`xtsc` 均为
  `9923a2c4be61b266a22a9a8cf0474354e71c7150fd7bb0bd1b4448b1d436a47c`，
  `driver.c` 均为 `dbff928b1ba509b5fcb06fb784443dbb2b564a96d687c7750b6b8ecb293b0ab1`，
  `check.json` 均为 `6b4b83b6304b01fadc0ec4136f7021748395e1ce55d20930a1fcf3bfe31cc2af`。
- 相对 `work-1-snapshot-scan/sources`，源码变化为 5 个编译器文件、
  `examples/bitwise.xts`、`stdlib/std.xts` 和 `examples/time.xts`，与位运算和内置
  `std` 调用闭包裁剪的集成范围一致。

### 命令与结果

```sh
python3 bootstrap/verify_time.py --bundle target/self-host/work-1-prune-std
python3 bootstrap/verify_time.py --bundle target/self-host/work-1-prune-std-recovery
python3 bootstrap/verify_std.py --bundle target/self-host/work-1-prune-std
python3 bootstrap/verify_std.py --bundle target/self-host/work-1-prune-std-recovery
python3 bootstrap/verify_driver.py --bundle target/self-host/work-1-prune-std
python3 bootstrap/verify_driver.py --bundle target/self-host/work-1-prune-std-recovery
python3 bootstrap/verify_abi.py --bundle target/self-host/work-1-prune-std
python3 bootstrap/verify_abi.py --bundle target/self-host/work-1-prune-std-recovery
XTSC_TEST_BUNDLE=target/self-host/work-1-prune-std node --test editors/vscode/test/*.test.js
XTSC_TEST_BUNDLE=target/self-host/work-1-prune-std-recovery node --test editors/vscode/test/*.test.js
python3 -m unittest test_self_host -v
```

- `verify_time.py` 两包均通过 stage2/stage3，退出码 0。
- `verify_std.py` 两包均通过 stage2/stage3，退出码 0。
- `verify_driver.py` 两包均通过双阶段构建、运行、发布和缓存检查。
- `verify_abi.py` 两包均通过导出、切片借用、XTS 声明和回滚检查。
- 编辑器测试两包均 18/18 通过；`test_self_host` 为 3/3。
- 包内 `template-evaluation-order` 定向用例在两包中 `xts_join_strings(` 计数均为 1。
- 在临时源码根中复用 package 源码和当前 verifier 运行完整 codegen，输出
  `Verified 85 C emitter cases and relocated C output parity; sanitizers=False`，退出码 0。
- 仅携带包内标准库、runtime 和示例的隔离构建运行成功。`examples/time.xts` 输出
  `2023-11-14 22:13:20 UTC`、`2023-11-14T22:13:20Z` 和 `round-trip=true`。
- 9999 年输出不带正号，10000 年和完整 `usize` 最大年份输出带 `+`；固定时间反算为
  `1700000000`。
- `std.` 补全返回的 `unixSecondsFromUtc`、`utcIso`、`formatUtc` 签名与要求一致。
- 时间程序只链接系统 `libSystem`，未发现 Node、Bun、libuv 或 `uv_` 未定义符号。

### 剩余风险

- 完整 codegen 只在 `work-1-prune-std` 上执行。`work-1-prune-std-recovery` 的
  stage2/stage3 `xtsc` 与源码清单均与主包相同，因此复用了该结果。
- 验收范围仍是 macOS arm64 和 64 位 `usize`。前节记录的组合错误码优先级约定和
  `utcIso` 对手工构造 `DateTime` 的信任边界仍需产品层确认，本轮不构成功能失败。

### 时间与格式化闭包补充证据

- 当前 `bootstrap/verify_time.py` 的 SHA-256 为
  `06904c6ee0bddcfe4b32e20f72540305b6f73e1295c564e3b9c27b0fe20b1cbd`。
  两个最终包的 stage2/stage3 在完整 `std` 的普通 `-O0` 和 `--incremental`
  构建下都通过四个分配器符号检查。
- 使用完整 `std` 的官方时钟和日期包装，stage2/stage3 普通构建均为 34,480 字节，
  incremental 构建均为 34,624 字节，没有 `_malloc`、`_calloc`、`_realloc`
  或 `_free`。
- 单独导出 `unixSecondsFromUtc` 的 C ABI 包装，stage2/stage3 普通构建为 33,944
  字节，incremental 构建为 34,080 字节，也没有分配器符号。现有正式门禁尚未导出
  这个反向函数，建议把该包装加入 `ALLOCATION_SOURCE`。
- 只导出 `utcFromUnixSeconds` 的完整 `std` dylib 为 33,800 字节且无分配器引用，
  使用旧的时间切片标准库时为 33,816 字节。完整标准库在调用闭包裁剪后没有额外的
  字符串运行时负担。
- 直接检查普通构建生成的 C，仅包含 `utcFromUnixSeconds` 的 14,067 字节输出和包含
  时钟与日期包装的 18,721 字节输出都没有 `runtime/strings.c`、`xts_join_strings(`
  或 `xts_alloc_string(`。包含 `utcIso`/`formatUtc` 的 22,074 字节输出则出现 8 处
  字符串运行时引用。裁剪发生在 C emitter 的调用闭包层，不仅由链接器事后丢弃。
- 调用 `utcIso` 和 `formatUtc` 的包装在普通构建中为 52,040 字节，
  incremental 构建为 52,272 字节，并包含 `_malloc`、`_free` 和
  `___memcpy_chk`。格式化路径正确带入字符串分配运行时，未使用格式化的路径没有带入。
- 独立 JDN 参考与 Hinnant 日序在 1970 至 2400 年的全部有效日期一致。
  162 个 XTS 全范围实测样本包含 18 个边界值和 144 个确定性随机 64 位值，
  stage2/stage3 都输出 `all-passed=true`。
- 最大 `usize` 秒、最大秒减一秒、最大日期前一天、最大年份加一秒和下一日均正确。
  最大时间加一秒、下一日和下一年的反向输入返回错误码 5，没有 trap。
- 9999 年末输出 `9999-12-31T23:59:59Z`，10000 年初输出
  `+10000-01-01T00:00:00Z`，最大年份输出带 `+` 的扩展年份。
  2300 年 2 月 29 日返回 3，2400 年 2 月 29 日成功。
- 单字段错误码 1 至 5 正确，u8 最大值的月、日、时刻分别返回 2、3、4。
  年份超过可表示日历上界且同时提供非法月份或时刻时当前返回 5。该组合优先级仍需
  在文档中明确，或把年份上界检查移到字段校验之后。单字段契约没有失败。

补充探针位于 `/tmp/xts-time-review-random.xts`、
`/tmp/xts-time-review-probe.xts`、`/tmp/xts-review-max-year.xts`、
`/tmp/xts-review-reverse-code.xts` 和 `/tmp/xts-review-iso-length.xts`。
所有探针只使用临时目录和最终包的 `sources`，没有修改共享实现。
