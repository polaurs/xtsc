# work-5 标准库数学成果独立复核

**状态** 已完成，数学复核、DateTime 诊断、自举类型诊断对齐和标准库根模块自检通过 · 2026-11-27

**目标** 独立复核 `work-4` 的 `std` 数学函数，确认公开 API、数值边界、原生 ABI、编辑器补全和双自举链结果与工作记录一致。发现缺陷后在 `work-4` 已完成范围内修正并重跑验收。

## 复核结论

两处问题已修正：

1. `std.abs(i32)` 原先直接调用 C `abs`，`INT32_MIN` 会进入 libc 未定义行为。现在改为 XTS 检查算术，正常值返回正确结果，最小值触发 `integer overflow` trap。
2. `bootstrap/verify_std.py --bundle` 原先仍从工作区读取 `stdlib/std.xts` 和 `src`，可能用当前源码验收另一个构建包。现在标准库和运行库固定来自构建包的 `sources/stdlib/std.xts` 与 `sources/src`。

数学验收还覆盖负零舍入、NaN、无穷、定义域错误、`fmod` 零除和 `fmin`/`fmax` 的 NaN 行为。

## 源码与构建包

为避开仍在修改的位运算和 interface 文件，本轮从已验收的 `std-math/sources` 建立隔离快照，只替换数学修正后的 `stdlib/std.xts`。快照不包含 `work-6` 的时间 API。

| 项目 | SHA-256 |
| --- | --- |
| 修正标准库 `stdlib/std.xts` | `28daefac1164d021ca7fcbbbef0911d0b845d58d71428ddf060258578cefcb72` |
| 两包共同源码树 `sourceTreeSha256` | `0624ebb8f8428538d4f03289e1b453c4334998580c942f42e251a84dea5896f2` |
| 两包共同运行库 `runtimeSha256` | `0e3d5bbad0bf0d3f438609bd57c525b9880462d5d1bf07dfa75f75814b83a850` |
| stage2/stage3 可执行文件 | `3d4be7811925ca076ab3ba6c03426bb3762cc319b87dbf0d332346642d4cbc38` |
| `std-math-fixed/report.json` | `8b53eaae70e4ea6b8450395b192f315e5c92b86078b783fac63de2221573c5e2` |
| `std-math-fixed-recovery/report.json` | `a0bcbf050574742d9a6756a4929792628419e2eb90d30c08a11ff4b5c9b10c6b` |

两条链分别从旧 `std-math` stage2 和固定 `seed-v2-selfhost` 起步。报告中的源码清单、源码树、运行库和全部阶段产物一致。与旧 `std-math` 比较时，唯一变化的源码文件是 `stdlib/std.xts`。

## 验收结果

以下命令均通过：

```sh
python3 bootstrap/self_host.py --from-stage target/self-host/std-math --output target/self-host/std-math-fixed
python3 bootstrap/self_host.py --seed seed-v2-selfhost --output target/self-host/std-math-fixed-recovery
python3 bootstrap/verify_std.py --bundle target/self-host/std-math-fixed
python3 bootstrap/verify_std.py --bundle target/self-host/std-math-fixed-recovery
python3 bootstrap/verify_driver.py --bundle target/self-host/std-math-fixed
python3 bootstrap/verify_driver.py --bundle target/self-host/std-math-fixed-recovery
python3 bootstrap/verify_abi.py --bundle target/self-host/std-math-fixed
python3 bootstrap/verify_abi.py --bundle target/self-host/std-math-fixed-recovery
XTSC_TEST_BUNDLE=target/self-host/std-math-fixed node --test editors/vscode/test/*.test.js
```

- 两个包的 stage2、stage3 都编译并运行了全部数学用例。
- 两个包的驱动验收覆盖原生构建、运行、检查、发布及整程序/模块缓存。
- 两个包的 ABI 验收覆盖可执行文件、对象、动态库、切片借用、声明、阶段一致性和发布回滚。
- VS Code 协议测试 13/13 通过，`std.` 补全包含全部数学函数。
- 构建使用报告锁定的 `/opt/homebrew/Cellar/llvm/22.1.6/bin/clang`。当前 shell 的默认 `PATH` 会解析到 Apple Clang，因此显式设置 `XTSC_CC` 后验收。

## 失败证据

修正前，用旧 `std-math` 包内标准库运行 `INT32_MIN` 用例时，程序退出码为 0 且没有触发 trap；旧标准库摘要为 `520f7ed3715f29baf603329ea7a3e7556593658d996736517af02699250ee529`。修正后两代编译器均在运行时报告 `integer overflow`，进程以 SIGABRT 结束。

旧包源码树摘要为 `9fb7d0fe3fd8885aeb952c8bb79b59a0486b75cca9c6d1c36867e18c289372af`。该摘要不能再用于宣称修正后的数学库已经完成双路径自举。

## 独立复核结论

`work-4` 已独立复核并判定通过。复核确认 `bootstrap/verify_std.py --bundle` 只从包内 `sources` 读取标准库与运行库，两个构建包的源码和阶段产物满足上面的摘要，`abs(i32)` 的正常值、最小值溢出、非有限值和负零行为与公开说明一致。

`work-4` 使用报告锁定的 Clang 分别重跑两个包的数学验收，并用未修正的 `std-math` 验证旧错误实现会以退出码 0 漏过，因此新增用例确实能区分修复前后的行为。位运算和 interface 交付后，再按协作表复核它们的位宽、溢出和生成 C。


## DateTime 编辑器错误与构建选择修复

用户报告 ``module `std` does not export a function named `DateTime` ``。复现后确认有两层原因：

1. `target/release/xtsc` 比当前 `stdlib/std.xts` 旧，缺少 `utcIso`、`unixSecondsFromUtc` 等导出。重建 release 后 `examples/time.xts` 检查通过。
2. `DateTime` 是 `std` 导出的记录类型。`std.DateTime(0)` 是类型当函数调用，正确的构造入口是 `std.utcFromUnixSeconds(seconds)` 或 `std.utcFromUnixMillis(milliseconds)`。类型本身使用 `import { DateTime } from "std"`。

修改：

- `src/typecheck.rs`：命名空间成员调用或直接调用在找不到函数但名称是当前作用域内的类型时，诊断明确说明该名称是类型；具名导入失败时区分“类型存在但未导出”和“名称不存在”。
- `tests/cli.rs`：新增 `explains_std_datetime_type_constructor_and_accepts_the_factory`，覆盖正确工厂和错误构造写法。
- `editors/vscode/diagnostics.js`：工作区同时存在 `target/release/xtsc` 和 `target/debug/xtsc` 时选择修改时间较新的可执行文件；同时间优先 release，避免 release 落后时编辑器继续使用旧二进制。
- `editors/vscode/test/diagnostics.test.js`：覆盖 debug 更新、release 更新和同时间选择。
- `editors/vscode/README.md`、`package.json`：同步选择规则和标准库内嵌说明。
- `dist/static-ts-vscode-0.1.7.vsix`：重新构建并安装到本机 VS Code，替换已安装的 0.1.6。

验收：

- `cargo test`：21 个单元、65 个 CLI、15 个 records、6 个 unsafe，共 107/107 通过。
- `cargo fmt --check`、`cargo clippy --all-targets -- -D warnings` 通过。
- `target/release/xtsc --check --json examples/time.xts` 返回 `success: true`。
- 正确工厂用例返回成功；`std.DateTime(0)` 返回 `` `std.DateTime` is a type, not a function `` 诊断。
- Node 测试 14 项通过、2 项跳过；跳过项需要 `XTSC_TEST_BUNDLE` 指向自举包。
- VSIX 在临时 extensions 目录和本机 VS Code 均安装成功。SHA-256 为 `63cfcddffe19423e40c225049a581ab2cbaad5b6b42bc9ae33460e361cde8499`。VS Code CLI 仍打印日志目录 EPERM 警告，不影响安装。
- 未修改 `stdlib/std.xts`、`examples/time.xts`、`bootstrap/verify_time.py` 或 work-7 认领的时间区块。

Rust 检查器与 XTS 自举编译器的诊断文案尚未完全同步。自举编译器仍使用既有 `namespace_member_not_exported` 文案，但同样拒绝类型当函数调用；后续由 work-1 在集成切片统一。


## work-2 位运算独立复核

结论：通过。可以把 `target/self-host/work-2-bitwise` 或它相对 `work-1-std-math-utc` 的六个文件差异交给 work-1 集成。完整复核记录见 [review-work5.md](../target/self-host/work-2-bitwise/review-work5.md)。

- 固定包摘要与 `report.json` 一致：`sourceTreeSha256 a89fd2db…bf0aa`、`runtimeSha256 441dabc5…045fe`、stage2/stage3 `5537570a…d1e7bd`、`driver.c ba27b7a9…e5d04`。
- `compiler/typecheck.xts` 先统一操作数类型，再对 `integer(common)` 检查 `&`、`|`、`^` 和移位。`word & 3`、`3 << word`、裸零位移均通过；`number & number` 和 `boolean | boolean` 被 `invalid_operator` 拒绝。
- i32 左移生成 `xts_bit_shift_left(..., UINT32_MAX, 32, ...)`。
- stage2/stage3 输出 `-2147483648`、`2147483648`、`-2`；`u8 << 8`、`u32 >> 32`、`i32 << -1` 均以 SIGABRT 和 `shift amount out of range` 结束，两代 C、输出和 stderr 一致。
- `verify_driver.py --bundle`、`verify_abi.py --bundle` 和 `verify_std.py --bundle` 均通过。
- 与 `work-1-std-math-utc/sources` 比较，差异只有 `compiler/{c_scalar,codegen,lexer,parser,typecheck}.xts` 和新增 `examples/bitwise.xts`。
- 全量 `cargo test` 最终 107/107 通过，`cargo fmt --check` 和 `cargo clippy --all-targets -- -D warnings` 通过。

复核过程中曾出现一次 `explains_std_datetime_type_constructor_and_accepts_the_factory` 失败。原因是 work-5 正在编辑 `src/typecheck.rs` 的具名导入诊断时暂时移除了导出类型检查，导致 `DateTime` 被误判为未导出；恢复检查后该测试和全量套件均通过。这个失败与 work-2 的位运算切片无关。

残留风险：

- 裸 `1 << 31`、`-1 << 1` 需要显式 i32 操作数，Rust seed 当前同样如此。
- 自举编译器的非法位运算诊断文案与 Rust 不完全逐字一致，但拒绝行为一致。
- i32 右移依赖目标 C 实现的算术右移；当前固定的 macOS arm64 Clang 满足这个前提。
- 当前工作区的 `compiler/codegen.xts` 已继续变化，集成必须使用固定包或明确切片，不能直接用当前工作区整体替代。

work-1 已将位运算、UTC 和内置 `std` 裁剪合并为 [work-1-prune-std](../target/self-host/work-1-prune-std/report.json)，当前项目状态使用该集成快照。


## format/lint 独立复核与修复

结论：独立复核通过，原复核的 P1/P2 阻断项均已关闭。Rust seed 与 VS Code `0.1.8` 可交 work-1 继续集成和真实 UI host 验收。

修复内容：

- `src/format.rs`：行注释内的 `/*` 不再扩大块注释保护区；真实多行块注释仍逐字节保留。
- 空文件 lint 返回成功；纯 CRLF 文件新增稳定 `lint/line-ending`，与 `fmt --check` 结论一致。
- Tab 与空格混合的前导空白归为 `lint/indentation`，尾随空白单独判断，两者可在同一行分别报告。
- 模板文本的字节范围改用字节切片计算行号，模板以 emoji 等多字节字符结束时不再触发 Rust char-boundary panic。
- 文件格式化改为同目录 `.xtsc-fmt.*` 临时文件、完整 flush、恢复原权限位后原子 rename。失败清理暂存，硬链接的其他目录项保持旧内容，只读文件仍拒绝覆盖。
- `fmt`/`lint` 的未知参数、冲突参数和多余输入统一返回参数错误码 2，I/O 或源码错误返回 1。
- VS Code 的 check 和 lint 都记录启动版本。编译器运行期间文档版本变化时整组结果丢弃；启动失败、无效 JSON 或成功状态与退出码矛盾时，在独立的 lint Problems 集合中发布文件级错误。
- 新增 `editors/vscode/test/lifecycle.test.js`，用假编译器覆盖未保存缓冲区格式化、版本竞争、重叠请求、协议失败和启动失败。

验收：

- `cargo test`：27 unit、67 CLI、15 record、6 unsafe，共 115 项通过。
- `cargo fmt --check`、`cargo clippy --all-targets -- -D warnings`、`cargo build --release` 通过。
- `python3 bootstrap/verify_format.py --compiler target/release/xtsc` 通过，覆盖空文件、CRLF、行注释边界、真实块注释、Unicode 模板、硬链接原子替换、权限保留、只读拒绝、解析错误和参数退出码。
- `node --test editors/vscode/test/*.test.js`：17 项通过，2 项依赖 `XTSC_TEST_BUNDLE` 的测试跳过，0 失败。
- VSIX 归档测试通过，隔离扩展目录和本机 VS Code 均安装 `static-ts.static-ts-vscode@0.1.8`。
- [`dist/static-ts-vscode-0.1.8.vsix`](../dist/static-ts-vscode-0.1.8.vsix) 的 SHA-256 为 `d0b8a53926d52e6d9d111fd82a7c188ee22dc16b94e99b9922acea9e4d8d7c3d`。
- 原复核代理在冻结输入上独立重跑 13/13 项 CLI 和文件系统探针、115 项 Cargo 测试、Clippy、格式检查和 19 项 Node 测试，确认版本竞争、可见错误、原子写入、权限窗口和 Unicode 边界均已关闭。完整报告在 `/private/tmp/format-lint-recheck.md`。

边界：

- 本次只修改 Rust seed 的 `fmt`/`lint` 和 VS Code 扩展。`compiler/format.xts` 与自举 driver 的子命令由 work-1 继续推进，不能据本记录宣称 stage2/stage3 已有等价实现。
- 未发布 Marketplace，也未运行真实 Extension Development Host 的 Problems/format-on-save UI 验收。
- `lint --json` 在文件无法打开时仍将 I/O 错误写到 stderr，而不是 JSON 信封。这是后续协议补齐项。


## 标准库根模块自检与自举类型调用诊断

用户再次报告 `std.DateTime` 错误后，用当前 release 编译器复现确认 Rust seed 已返回专门诊断，但自举 stage2/stage3 仍把类型符号当普通未导出成员。同一轮还确认 VS Code 打开 `stdlib/std.xts` 时显示 15 个 `writeStdout` 假错误，根因是标准库作为入口模块检查时没有按 `std` 身份启用输出内建函数。

修改：

- `src/loader.rs`：根文件内容与内嵌标准库完全一致时，把根模块登记为 `std_module`。
- `compiler/loader.xts`：根文件 canonical 路径与 `--std` 路径一致时设置 `graph.stdModule`，使自举检查器采用同一规则。
- `compiler/binder.xts`：直接标识符和命名空间成员把已导出的类型当函数调用时，统一报告 `type_not_callable`，不再退化为“未导出函数”。
- `bootstrap/verify_parser.py`：AST 验收入口补上 `template.parts` 子节点。
- `bootstrap/verify_binder.py`、`bootstrap/verify_typecheck.py`、`tests/cli.rs`：增加标准库自检与类型不可调用回归。
- `tests/records.rs`：同步当前解析器的 `expected an expression` 文案。

固定候选为 [`work-5-std-selfcheck`](../target/self-host/work-5-std-selfcheck/report.json)。源码树摘要为 `d0845217437a643853494f9d380dc9c17a12f5d6fb59f56a626ba0d513176af4`，stage1/stage2/stage3 均为 `0102f88afa7b7a441425b8e0cb21b1a64b46ecc290d3a55671de8c94bf8d80ee`。

验收：

- 两代自举编译器检查包内标准库均成功，无诊断，各产生 27 条局部推导提示。
- 两代对 `std.DateTime(0)` 均返回 `type_not_callable`，名称位置为 `DateTime`；`std.utcFromUnixSeconds(0)` 成功。
- `verify_typecheck.py` 对 Rust seed 自举完成 116 项差分；标准库自身与 Rust 的 27 条 hint 和 47 个调用记录一致。
- `verify_binder.py` 完成 32 项绑定用例；`verify_loader.py`、包资源验收和 19 项编辑器协议通过。
- Rust 全量门禁为 27 unit、68 CLI、15 records、6 unsafe，共 116 项；`cargo fmt --check`、Clippy 和 release 构建通过。
- 该隔离候选不包含工作区中尚未纳入 `work-1-interface-replay` 的 formatter 文案变化，因此当前工作区的 `verify_format.py --bundle` 对该候选仍会因已知快照措辞差异退出。formatter 能力本身不在本切片修改范围内。


## lint 行索引独立复核

结论：**不通过，阻断集成**。`work-2-lint-index` 的行索引优化确实把 8,000 个双告警行的 lint 从约 2 秒降到约 0.07–0.09 秒，但固定包的 `lint/blank-line` 结束坐标与 Rust 参考不一致。当前 `bootstrap/verify_format.py` 已直接复现失败，候选只能保留为性能证据，不能切换集成指针。

### 固定输入

- 候选源码：[work-2-lint-index-sources](../target/self-host/work-2-lint-index-sources)
- 正向包：[work-2-lint-index](../target/self-host/work-2-lint-index/report.json)
- 固定 seed 恢复包：[work-2-lint-index-recovery](../target/self-host/work-2-lint-index-recovery/report.json)
- 相对 `work-9-candidate/sources` 的 `diff -rq` 只有 `compiler/format.xts` 不同。
- 两包 `sourceFiles`、`sourceTreeSha256`、`runtimeSha256` 和阶段产物完全一致。
- `sourceTreeSha256` 为 `7ad863c88ede5d6e830911cdb937c82f1513899d13058a7db1656a78d7a2500a`。
- `runtimeSha256` 为 `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8`。
- stage2、stage3 及恢复包两代编译器的 SHA-256 均为 `41dd2e21ca3c0b52fca9f5d7a4779fa717d9b11a32aeaa8256531d964bb5d6e7`。
- 候选 `compiler/format.xts` SHA-256 为 `d72f040c1f92c102803a9786db449c46cfa131d1847371650512c0c6da54de32`。

### 已通过部分

- 11:31 的首轮 `python3 bootstrap/verify_format.py --bundle target/self-host/work-2-lint-index` 通过两代。随后共享测试新增了空行精确坐标用例，说明首轮通过只覆盖旧测试入口。
- `XTSC_TEST_BUNDLE=target/self-host/work-2-lint-index node --test editors/vscode/test/*.test.js` 为 21/21 通过，0 跳过。
- 11:30 的 `verify_loader.py --compiler` 对 stage2、stage3 各通过 20 项，包内 bootstrap graph 为 6 个模块、13 条边。
- 空文件、普通 LF/CRLF 文件的 `line-ending`、缺少末尾换行的 `final-newline`、UTF-8 列、同行三类告警及诊断排序均与 Rust 一致。
- 例：`function main(): i32 {\n\tlet s: string = "中文😀"+"é";  \n  return 0;\n}\n` 在两代和 Rust 中均为三条同行告警，范围为 `line 2, column 2` 到 `line 2, endColumn 28`，顺序为 `indentation`、`operator-spacing`、`trailing-whitespace`。

### 阻断发现

最小复现是只包含一个前导空行的文件：

```text
\nfunction main(): i32 {\n  return 0;\n}\n
```

Rust、`work-9` stage2 和固定候选的对比：

| 实现 | `line` | `column` | `endLine` | `endColumn` |
| --- | ---: | ---: | ---: | ---: |
| Rust 参考 | 1 | 1 | 2 | 1 |
| `work-9` stage2 | 1 | 1 | 2 | 1 |
| `work-2-lint-index` stage2 | 1 | 1 | 1 | 1 |
| `work-2-lint-index` stage3 | 1 | 1 | 1 | 1 |

纯空白行和 CRLF 空行同样受影响：

- `"  \n"` 的 Rust 空行范围是 `1:3..2:1`，候选压成 `1:3..1:3`。
- `"  \r\n"` 的 Rust 空行范围是 `1:3..1:4`，候选压成 `1:3..1:3`。
- 文件末尾没有换行符的纯空白行在 EOF 处仍为 `1:4..1:4`，这个边界与 Rust 一致。

原因是新 `issueForLine` 直接写 `contentEnd = contentStart`，没有保留旧 `positionSpan`/Rust `span_for_range` 的“至少覆盖一个字节”语义。`work-9` 的旧路径通过 `positionSpan` 自然获得该下限，因此这是行索引优化引入的回归。告警 code、起始坐标和排序仍正确，但 JSON 的结束范围是公开协议，编辑器依赖它计算高亮范围，不能作为等价优化接收。

共享工作树中 work-11 已针对同一问题加入 `line.end`/下一个字节处理，当前格式源码摘要为 `0268d0cbdff01e3ee85cf2094a3034553f869882f4d22fca04b5fe045c9ebd2e`。该修复尚未进入本固定候选，work-5 本轮没有重验 work-11 的新包。

当前 `verify_format.py` 对新坐标用例运行固定候选时，stage2 首个断言即失败：

```text
AssertionError: ... expected endLine 2 / endColumn 1,
                 got endLine 1 / endColumn 4
```

因此候选现在连受影响的专项门禁也未通过。

### 差分与性能

用固定 seed 生成 400 个可解析的源文件，覆盖 LF/CRLF、缺末尾换行、前导/重复/纯空白空行、Tab/空格缩进、尾随空白、Unicode、同行多告警和二元运算符间隔。stage2 与 Rust 对比结果：

- 166 个文件的完整诊断 JSON 相等。
- 234 个文件只有 `lint/blank-line` 的 `endLine`/`endColumn` 不同。
- 其他差异类别为 0，未发现 UTF-8 列、排序、CRLF 或末尾换行的新偏差。

性能样本包含 8,003 个物理行，其中 8,000 行是同时具有错误缩进和尾随空白的注释行，共 160,037 字节、16,000 条告警。每个进程预热一次，再运行五次取中位数，禁用缓存环境：

| 编译器 | 五次运行中位数 |
| --- | ---: |
| `work-9` stage2 | 2,026.0 ms |
| `work-2-lint-index` stage2 | 74.5 ms |
| `work-9` stage3 | 2,012.2 ms |
| `work-2-lint-index` stage3 | 91.8 ms |

四个实现的 16,000 条告警 JSON 逐字节相同。加速分别约为 27.2 倍和 21.9 倍。work-2 记录的 71.0/76.5 ms 未逐字复现，但量级和收益可以复现；共享机器的 stage3 波动不影响“从秒级降到百毫秒以内”的结论。

### 交接

固定候选需先纳入空行范围修复，再重新冻结正向包和固定 seed 恢复包。回归至少应断言 LF 空行、CRLF 空行、纯空白空行、EOF 空白行以及空行与其他告警混排时的完整四元坐标和排序。修复前不得把 `work-2-lint-index` 切为项目候选；本轮未修改任何共享编译器文件。


## v8 最终候选门禁

结论：`work-4-final-v8-candidate` 与固定 seed 恢复包通过了冻结测试快照的完整 21 项门禁，但独立复核随后发现了声明修饰符和联合 interface ABI 缺陷，因此 v8 不能作为正式基线。该节的构建和区分性证据保留为 v9 之前的中间验收。

- 两包各 40 个源码文件，`sourceFiles`、`sourceTreeSha256`、`runtimeSha256` 和阶段产物一致。`sourceTreeSha256` 为 `6557c65248f94b44054cf75cdcdb1478288fec7cc9d8a54e4f9e6b8bb6e5f383`，`runtimeSha256` 为 `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8`，四份 stage2/stage3 均为 `93f71d50420b5c79cf1740fe05823db45d5d024e2a1cd184d50a5ba2abc4401f`。
- 正向报告摘要为 `bcf82c5646af0e446f3a3acf65aa0e5273edd05f6d837ddf476bde16e6b75e31`，恢复报告摘要为 `7c3fe2d1ca22a0bc4951e113da105ca12ca1280333b7acc85e9fb6d2758a23e2`。
- [`work-5-final-v8-validation.json`](../target/self-host/work-5-final-v8-validation.json) 的 21 项门禁全部通过，报告 SHA-256 为 `87af41d8f638765f0734c459768a8d49817636fa6b12931090e33e12c6f36a34`。两代接口验收均输出 `Verified readonly fields` 和 `Verified structural interfaces`。
- v7 的旧接口套件 21/21 不能代表当前源码。v7 stage2 对构造器内 `this.id++` 返回成功；v8 返回 `readonly_field_assignment`，范围 `3:40..3:47`。这说明新增回归确实区分了修复前后。
- Darwin `getattrlist` 的 `options` 参数已按 LP64 SDK 改为 `u32`，独立 ABI 探针确认生成的 C 为 `uint32_t`，现有两个调用点的常量零行为不变。
- 当前目录不是 Git 仓库，未生成提交。VS Code 协议为 21 项无跳过，但真实 Extension Development Host 和 Marketplace 未验收。


## v10 深层 interface ABI 与共享 DAG 修复

结论：`work-5-v10-switch-candidate2` 和固定 `seed-v3-switch` 恢复包通过新版 22/22 聚合门禁，报告 `success: true`。独立复核尚未返回，当前只把它作为待复核候选，没有切换项目基线。

### 根因

原 `typeStatus` 有两个独立缺陷：

- `depth > 128` 返回“不可支持”，但 union 分支当时只向上传播 interface。更深层的 interface 尚未访问，诊断因此退化为 `unsupported_c_export`。在 `--emit=header` 路径中，这个状态还可能被过滤成只有框架的空头文件。
- 共享 record DAG 没有 memo，同一子树按字段路径重复展开。26 层双孩子 DAG 的导出检查约 4.4 秒，24 层已超过 8 秒，规模继续增长即指数放大。

外部符号和记录结构名还各自递归展开完整类型子树，所以只在状态遍历中加 memo 不足以消除指数开销。

### 实现

- `typeStatus` 改为显式工作队列。槽位编码类型 ID、指针上下文和 union 上下文，`seen` 保证每个组合只访问一次，循环类型图也能终止。
- 状态优先级恢复为 `interface > union > unsupported`。union 子树只额外传播 interface，不把普通不可支持子项覆盖成 union 以外的诊断。
- 新增 `typeDigest` 规范类型摘要。每个类型按结构或 nominal 模式计算一次，visited 阶段对递归指针给出稳定标记，避免无界递归。
- `printExportName` 和 `printInterface` 共享摘要槽，函数外部符号、记录结构名和 `.d.xts` 原生符号复用结果，不再为每个导出重新展开类型树。
- `bootstrap/verify_interface.py` 的深链从 127 层 record 包装提升到 255 层，并新增 28 层双孩子 record DAG 的 10 秒 `decl` 和 `header` 回归。

定向结果：256 层包装后的 union interface 在 stage2/stage3 的 `decl`、`header` 均返回 `unsupported_c_interface_export` 且无产物。28 层 DAG 的声明输出约 0.02–0.05 秒，64 层 DAG 也约 0.02 秒。`typecheck` 119 项、85 项 C 生成、完整接口和 ABI 专项通过。

### 当前候选

- 正向包：[work-5-v10-switch-candidate2](../target/self-host/work-5-v10-switch-candidate2/report.json)
- 固定 seed 恢复包：[work-5-v10-switch-recovery](../target/self-host/work-5-v10-switch-recovery/report.json)
- 冻结源码：[work-5-v10-switch-sources](../target/self-host/work-5-v10-switch-sources)
- 聚合报告：[work-5-v10-switch-validation.json](../target/self-host/work-5-v10-switch-validation.json)
- `sourceTreeSha256`：`d1fca4aa49401d5f376ddfddd2d9325abb33f1424930141f386a58efd3bd2897`
- `runtimeSha256`：`34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8`
- 四份 stage2/stage3：`0a69bac1e1255c823488bf13ef0ce99f3d8d8dc46c863fafda7144514fbb20cb`
- 聚合报告 SHA-256：`eb16506c863a8cb7791ae4c5edfde1d076a43be8e8080d8ab002c69dfa66b29c`
- Rust reference：`f81487cbddb0bc5960be1a5a8b3532ddf5a41228cb420bb2ce1652837f7999f0`

冻结源码与当时工作区选中文件逐字节一致，包含 work-13 的穷尽 `switch` 和 `seed-v3-switch` 恢复入口。候选不是从旧 v10 正向构建；旧 v10 不支持 switch，构建在 `construction.xts` 的 switch case 处正确失败。最终采用恢复包的 stage2 作为上一代输入，使正向包和恢复包都记录 `seed-v3-switch`，四代产物一致。

### 验收

- `verify_candidate.py` 的 `bundle_resources`、`abi`、`determinism`、`driver`、`format`、`interface`、`std`、`switch`、`time`、两代 six compiler suites 和 `editor` 共 22 项通过，0 失败、0 skip。
- `cargo test`：37 unit、68 CLI、15 records、6 unsafe，共 126 项通过。
- `cargo fmt --check`、`cargo clippy --all-targets -- -D warnings`、`cargo build --release` 通过。
- 两次完整聚合因共享验证脚本在运行中被并行修改而按设计拒绝写入报告；最终报告是在 `verify_candidate.py` 摘要 `1c247f1d…54bc5` 稳定后生成的。前两次所有已运行专项均通过，第二次 typecheck 失败来自脚本复制窗口，直接重跑同候选为 119/119。

### 交接

已请求 `/root/v10_c_abi_independent_review` 和 `/root/v10_candidate_independent_review` 两名独立代理复核深层类型状态机、摘要 memo、双链和 22 项门禁。两名代理都返回通过前，不把候选接入项目状态页、TypeScript 默认编译器或发布入口。


## 2026-11-30 · 深层 record 导出栈安全

独立复核确认旧 v10 包在 8,000/10,000 层 alias-free record 链上存在真实栈边界。`--check` 成功，但 `--emit=decl` 和 `--emit=header` 会触发 SIGSEGV。修复落在 `compiler/c_abi.xts` 的两条遍历路径：

- `typeDigest` 使用显式 `TypeHashFrame` 栈，按起始、指针子节点、字段子节点和完成状态处理。共享 DAG 仍通过 `values`/`phases` memo 线性化。
- `markType` 使用显式工作队列，并在入队时标记节点，避免重复入队和递归调用。`collectExportTypes` 为本次导出收集复用单个队列。
- `bootstrap/verify_interface.py` 新增 10,000 层无别名 record 链的 `--check`、`--emit=decl` 和 `--emit=header` 回归。

修复后的固定切片为 `target/self-host/work-5-v12-stack-candidate` 与 `target/self-host/work-5-v12-stack-recovery`。两包均有 41 个源码文件，`sourceTreeSha256` 为 `eda130b6316402e0fe799758126b154fd1e059f62cfbba8c81821ccd5a49aa81`，`runtimeSha256` 为 `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8`，四份 stage2/stage3 均为 `2f8bb5c9cfd60bc8103dd697a01c6bab62b8a3ffbe90c10f615db66ba01f9255`。正向包 stage1 与 stage2 相同，恢复包从固定 `seed-v3-switch` 生成独立 stage1。

报告与验收：

- 聚合报告 [`work-5-v12-stack-validation.json`](../target/self-host/work-5-v12-stack-validation.json) 为 22/22 通过，0 失败、0 skip，报告 SHA-256 为 `9be88e60cb9375982bf6bb4c3481a8aa6b1f10972c16364e2b2fc713acfdf841`。
- 当前 `verify_interface.py` 的深层回归已实际加入并通过。10,000 层 `--emit=decl` 输出约 418 KiB，`--emit=header` 输出约 1.76 MiB。8,000 层同样成功。
- 同一输入在旧 v10 stage2 上的 `decl` 和 `header` 均返回 SIGSEGV，证明回归具备区分性。
- 完整接口、ABI、parser 88、binder 33、typecheck 119、85 项 C emitter、驱动、格式、标准库、switch、时间和 25 项编辑器测试在冻结包中通过。

该切片只冻结了 c_abi 栈安全修复和对应验收脚本。冻结后工作区又出现了 `examples/io.xts` 和 `stdlib/std.xts` 的并行 I/O 修改，当前工作区已不是这 41 个文件。没有把 I/O 修改混入本候选，也没有切换项目基线。

独立复核已通过，未发现阻断项。复核代理独立重跑了 22 项门禁，并确认 8,000/10,000 层 alias-free record 的 `--check`、`--emit=decl`、`--emit=header` 全部成功。旧 v10 stage2 在 8,000/10,000 层的两种导出入口均返回 SIGSEGV，证明回归具备区分性。10,000 层声明为 417,899 字节，头文件为 1,760,215 字节，四个 stage2/stage3 产物逐字节一致。28 层共享 DAG 和 256 层 union interface 的现有 ABI 语义也保持不变。

非阻断风险：

- `printHeaderType` 对极端嵌套的纯 pointer 链仍使用递归，本次压力夹具覆盖的是 record 字段链。
- 10,000 层 gate 只校验成功、产物和超时，没有固定输出哈希；后续若结构摘要退化，仍可能漏过内容级回归。
- 深层压力使用发布构建，未附加 ASan/UBSan。

v12 的 `c_abi.xts` 栈安全修复随后进入 v14 集成。`work-5-v13-io-candidate` 与 `work-3-v14-candidate` 的 42 个源码文件逐字节一致，报告中的源码树、运行库和 stage2/stage3 摘要也相同；v13 只是同内容重复构建包，不是另一套实现或独立基线。项目当前基线以 v14 为准。

## 2026-11-30 · v14 I/O 独立复核

v13/v14 候选身份复核通过。两份包的 42 个源码文件逐字节一致，`sourceTreeSha256` 为 `8dc57edbd1b69f6cd6bfb144766fae0db04a2949cef6afe765741e7b8fbc74b6`，`runtimeSha256` 为 `3d645e469a437d976275a8826a24e6bbe96594593975fe93d590c25a77f4ca61`，四份 stage2/stage3 均为 `2f8bb5c9cfd60bc8103dd697a01c6bab62b8a3ffbe90c10f615db66ba01f9255`。完整 `verify_candidate` 独立复跑为 23/23。v13 与 v14 只能算同一实现证据。

I/O 语义复核覆盖 52 项数据、路径和符号链接用例，以及 26 项 libc 故障注入。常规读写、截断、EINTR、部分读写、空间不足、fsync/fclose/rename/fchmod/fdopen 失败、稀疏文件和句柄所有权均通过，但发现一个阻断契约缺陷和一个官方测试缺口。

- v14 在写入临时文件前调用 `fchmod` 恢复完整权限。Darwin 在随后写入时会清除 setuid/setgid，既有 `4755`、`2755` 文件被发布为 `0755`，与“保留既有权限位”的公开承诺不符。
- `verify_io.py` 只断言 `0751`，所以 23 项门禁没有覆盖该问题。脚本也没有 fsync、fclose、rename 或 ftello 故障注入，实施这些函数永远成功仍可能通过官方 I/O 测试。

当前工作区修复把 `ioFchmod` 移到完整写入与 `fflush` 成功之后、最终 `fsync` 之前，新的 `verify_io.py` 对 4755 和 2755 做条件回归。当前沙箱会把这些特殊位降为 0755，因此脚本明确打印 skipped；非沙箱复验完成前不能宣称该修复已验收。并行文件系统切片已把普通文件检查改为 `open` 后再对 descriptor 执行 `fstat`，消除了 v14 的 `stat`/`fopen` FIFO 竞态。

v14 冻结包仍绑定旧权限顺序和旧普通文件检查，下一次聚合门禁必须基于包含 I/O 修复与文件系统切片的新源码重建双链。


## 2026-11-30 · v15 冻结版本全局安装

结论：已把 24/24 门禁通过的 `work-3-v15-candidate` 安装到当前用户全局目录。安装后从仓库外调用 PATH 中的 `xtsc`，检查协议和实际原生运行均通过。

新增 [install.py](../bootstrap/install.py)：

- 要求构建包带 `sources/.xtsc-bundle-resources-v1`，并核对 stage2 可执行文件与 `report.json` 中的摘要。
- 将完整包复制到 `~/.local/share/xtsc/versions/work-3-v15-candidate-3bfb49eecc30`，因为标准库、运行库和示例必须随编译器一起迁移。
- 把 `~/.local/share/xtsc/current` 切到该版本，把 `~/.local/bin/xtsc` 指向 `current/stage2/xtsc`。
- 用安装后的路径对安装包内的示例执行 `--check --json`，验证资源定位。
- `--prefix`、`--bin-dir` 和 `--name` 可覆盖默认位置。安装根目录外的写入由用户权限决定。

安装与验证结果：

- 命令：`/Users/bytedance/.local/bin/xtsc`
- 当前版本：`/Users/bytedance/.local/share/xtsc/versions/work-3-v15-candidate-3bfb49eecc30`
- stage2 SHA-256：`c0f4bbdcb44804605efbfaa6ebf799e8337883d5ecbb38439a52bf03ec2dfe57`
- 安装包 `report.json` SHA-256：`3a980df2cff2b0f65783f8762d17bc8897e071a18845a77e77cc255714c2b6ad`
- `sourceTreeSha256`：`3bfb49eecc304ed49bc6335f309eb8b3c6dd184bf5a687bba83b38160a029556`
- 新登录 shell 的 `command -v xtsc` 返回 `/Users/bytedance/.local/bin/xtsc`。
- 从 `/private/tmp` 执行 `xtsc --check --json /private/tmp/global-ok.xts`，返回协议版本 1、`success: true`、0 条诊断。
- 同一目录执行 `xtsc run /private/tmp/global-ok.xts`，原生程序输出 `global-ok`，退出码 0。
- 同一目录执行 `xtsc /private/tmp/global-ok.xts --release -o /private/tmp/global-ok-release`，产物直接运行输出 `global-ok`，退出码 0。

边界：v15 是本轮冻结并验收的版本，不包含冻结后工作区对 I/O 特殊权限、路径暂存目录和信号发布事务的继续加固。当前冻结验收范围是 macOS arm64。安装完成不等于 Linux/Windows、npm、异步、FaaS 或完整自举已经支持。
