# work-2 整数位运算和源码工具链

**状态** 位运算专项通过，format/lint 功能完成，待独立复核 · 2026-11-27

原计划的独立 `math` 包与 `work-4` 正在实现的标准库数学函数重复，因此调整范围。本轮补齐规格已声明但实现缺失的整数位运算和移位：`&`、`|`、`^`、`~`、`<<`、`>>`。Rust seed 与 XTS 自举编译器必须接受同一语法并产生一致行为。

## 涉及文件

| 文件 | 计划 |
| --- | --- |
| [`src/lexer.rs`](../src/lexer.rs) | 增加位运算和移位 token，保留类型联合使用的 `|`。 |
| [`src/parser.rs`](../src/parser.rs)、[`src/ast.rs`](../src/ast.rs) | 增加位运算、移位和按位取反的优先级与 AST。 |
| [`src/typecheck.rs`](../src/typecheck.rs) | 限定整数类型，处理字面量统一、位移量检查和位宽规则。 |
| [`src/codegen.rs`](../src/codegen.rs) | 生成无未定义行为的 C11 位运算和移位辅助代码。 |
| [`compiler/lexer.xts`](../compiler/lexer.xts) | 同步 XTS 词法 token。 |
| [`compiler/parser.xts`](../compiler/parser.xts) | 同步自举 parser 的优先级和 AST。 |
| [`compiler/typecheck.xts`](../compiler/typecheck.xts)、[`compiler/codegen.xts`](../compiler/codegen.xts) | 同步自举类型检查和 C 生成。 |
| [`tests/cli.rs`](../tests/cli.rs)、[`bootstrap/verify_codegen.py`](../bootstrap/verify_codegen.py) | 覆盖值语义、边界检查、类型错误和双实现差分。 |
| 文档 | 更新语法、C 后端、测试入口和项目状态说明。 |

## 边界

- 位运算只接受整数类型，不接受 `number` 或 `boolean`。
- 两个操作数必须统一为同一整数类型，无类型整数文字可跟随另一侧类型。
- 移位量必须在 `0 .. 位宽` 内，越界触发带源位置的 trap。左移按位宽保留低比特，避免 C 的有符号左移未定义行为。
- `>>` 对有符号类型执行算术右移，对无符号类型执行逻辑右移。
- 不修改 `work-1` 占用的驱动、基准和验收文件。
- 不修改 `work-4` 占用的 `stdlib/std.xts`、`examples/math.xts` 和 `bootstrap/verify_std.py`。

## 验收

1. Rust 编译器可构建并运行覆盖全部六种操作的 `.xts` 程序，错误类型和越界移位有稳定诊断或 trap。
2. 固定 seed 引导出的 XTS 编译器可编译同一语料，stage2/stage3 一致。
3. `cargo fmt --check`、`cargo test`、`cargo clippy --all-targets -- -D warnings` 通过。

## 交接记录

### 本轮修复

- [`compiler/typecheck.xts`](../compiler/typecheck.xts) 在操作数统一后检查 `common`，不再检查统一前的 `lhs.typeId`/`rhs.typeId`。`word: u32 & 3`、`3 << word` 与裸 `0` 位移量可由另一侧整数类型确定；`number` 或 `boolean` 仍报 `invalid_operator`。
- [`compiler/codegen.xts`](../compiler/codegen.xts) 只在 i32 左移分支输出 `UINT32_MAX` 和 32 位宽。u8/u32/usize 继续使用各自的无符号上限，算术溢出仍使用 `INT32_MIN`/`INT32_MAX` 检查。
- [`tests/cli.rs`](../tests/cli.rs)、[`bootstrap/verify_typecheck.py`](../bootstrap/verify_typecheck.py) 和 [`bootstrap/verify_codegen.py`](../bootstrap/verify_codegen.py) 覆盖左右裸字面量、零位移、左右越界和负位移、非整数操作数、u32/i32 最高位、i32 算术右移以及 `-1 << 1`。

`1 << 31` 和 `-1 << 1` 的位宽验收使用显式 `i32` 操作数，即 `(1 as i32) << (31 as i32)` 与 `(-1 as i32) << (1 as i32)`。当前 binary 表达式不会从外层声明向两个裸数字字面量传播目标类型，这与 Rust seed 的现有规则一致。

### 固定快照

共享目录仍在变化，因此从 [`work-1-std-math-utc`](../target/self-host/work-1-std-math-utc/report.json) 的 `sources` 建立独立快照，只叠加本切片的 `compiler/{lexer,parser,typecheck,codegen,c_scalar}.xts` 和 `examples/bitwise.xts`：

- 源码快照：[`target/self-host/work-2-bitwise-sources`](../target/self-host/work-2-bitwise-sources)
- 构建包：[`target/self-host/work-2-bitwise/report.json`](../target/self-host/work-2-bitwise/report.json)
- 快照 `sourceTreeSha256`：`a89fd2db1d0419e312f46838822a34a4e9763a16f8d38c87e3fc58ff773bf0aa`
- `runtimeSha256`：`441dabc5e8eaa7e002ddee69cc9fd7262384be2d007b3e5cb6accb5f545045fe`
- stage2/stage3 编译器：`5537570aa31993e5dee5ddcd4af59fbcf8250816ba804682f31236bf89d1e7bd`
- stage2/stage3 `driver.c`：`ba27b7a9cd4476dae96361237aaf5c651af4146ee700af99558e729eba4e5d04`
- 报告文件：`db4187f0348cc399a7ce8e14c16840d7ad1d5da61c15a972dbc71bf91f04190f`

切片源码摘要：`lexer.xts` `13992e49…46be82d`，`parser.xts` `f8febfe5…b668ea19f`，`typecheck.xts` `b27e266d…1b5fbdd`，`codegen.xts` `1a80b501…a31531de`，`c_scalar.xts` `0ccbca66…99db173`。基线的 `driver.xts`、`native_cache.xts`、`stdlib/std.xts` 和运行库未改动。

### 命令与结果

| 命令 | 结果 |
| --- | --- |
| `cargo test compiles_integer_bitwise_operations_and_checks_shift_amounts -- --nocapture` | 通过。Rust 输出 `2147483648`、`-2147483648`、`-2`；u8 左移 8、u32 右移 32、i32 左移 -1 均触发 `shift amount out of range`。 |
| `python3 bootstrap/self_host.py --from-stage target/self-host/work-1-std-math-utc --source-root target/self-host/work-2-bitwise-sources --output target/self-host/work-2-bitwise` | 通过，stage2/stage3 一致。 |
| `python3 bootstrap/verify_codegen.py --self-host --compiler target/self-host/work-2-bitwise/stage2/xtsc` | C emitter 两代一致：1,413,847 字节 C，每代 375,096 字节二进制。随后在既有 `template-evaluation-order` 断言失败。 |
| 固定包 stage2/stage3 定向差分 | 两代输出 `2147483648\n-2147483648\n-2\n`；生成的 C 逐字节一致；4 个类型提示、1 个非整数拒绝和 3 个位移 trap 一致。 |
| XTS 定向类型检查差分 | 正例 10 个提示与 Rust seed 一致；`number & number`、`number << number`、`number >> number`、`boolean | boolean` 和异宽整数均被拒绝。 |
| i32 生成 C 检查 | 左移实参为 `xts_bit_shift_left(..., UINT32_MAX, 32, ...)`；同一生成单元仍保留 `result < INT32_MIN || result > INT32_MAX` 的加法溢出检查。 |
| `cargo clippy --all-targets -- -D warnings` | 通过。 |
| `cargo test --test records --test unsafe` | 21 项通过。 |

### 剩余限制

- 全量 Rust 测试已转绿。`writes_std_output_without_exposing_its_symbols_or_allocating_strings` 现在只检查 `print`/`println` 的调用与函数体是否引入字符串分配，不再把标准库中合法的 UTC 字符串格式化函数误判为输出路径。
- 全量 `verify_typecheck.py` 最近一次仍受并发标准库路径归一化影响；位运算正例与拒绝样例已独立重放通过。该共享门禁等待 work-1 的统一快照。
- 全量 `verify_codegen.py` 在 `integer-bitwise` 之后因 `template-evaluation-order` 数到 7 个 `xts_join_strings(` 而停止；根因是标准库模块级裁剪，位运算值和 trap 已由独立差分补齐。work-1 已认领按绑定调用闭包生成，本对话不继续修改共享 C 生成文件。

## 追加交付：format 与 lint

用户补充要求源码格式化和静态风格检查。该切片不修改 `compiler/` 共享文件，可与其他对话并行。

### 实现

- [`src/format.rs`](../src/format.rs) 增加确定性的格式器和 lint。格式规则为每层两空格花括号缩进、行首连续闭合花括号对齐、LF 换行、至多一个连续空行、删除受保护文本之外的尾随空白、非空文件末尾一个换行。
- 模板文本与块注释中的字符、内部空行和尾随空白保持原样。格式化前必须通过现有 lexer 和 parser，语法错误不写回原文件。
- [`src/main.rs`](../src/main.rs) 增加 `xtsc fmt <file>`、`fmt --check`、`fmt --stdin` 和 `xtsc lint [--json] <file>`。`fmt --stdin` 拒绝同时附带输入文件。
- lint 输出版本 1 检查信封，并增加 `severity` 与 `code`。首批稳定代码为 `lint/indentation`、`lint/trailing-whitespace`、`lint/blank-line` 和 `lint/final-newline`。解析失败使用 `severity: "error"`、`code: "parse"`。
- [`editors/vscode/extension.js`](../editors/vscode/extension.js) 注册文档格式化提供器，新增格式化与 lint 命令，并用独立诊断集合发布警告。formatter 读取当前编辑器缓冲区，因此包含未保存修改。`staticTs.lintOnSave` 默认开启。
- [`README.md`](../README.md)、[`docs/spec.md`](../docs/spec.md)、[`docs/status.md`](../docs/status.md)、[`bootstrap/README.md`](../bootstrap/README.md) 和 [`editors/vscode/README.md`](../editors/vscode/README.md) 已记录命令、退出码、JSON、保护文本和当前限制。

### 验收

| 命令 | 结果 |
| --- | --- |
| `cargo fmt --check` | 通过。 |
| `cargo test` | 通过：21 unit、65 CLI、15 record、6 unsafe。 |
| `cargo clippy --all-targets -- -D warnings` | 通过。 |
| `cargo build --release` | 通过。 |
| `node --check editors/vscode/{extension,diagnostics,completions}.js` | 通过。 |
| `node --test editors/vscode/test/*.test.js` | 16 通过，2 项因未设置 `XTSC_TEST_BUNDLE` 跳过，0 失败。 |
| VSIX 归档测试 | `unzip -t dist/static-ts-vscode-0.1.7.vsix` 无错误。 |
| 隔离安装 | `code --install-extension dist/static-ts-vscode-0.1.7.vsix --extensions-dir <临时目录> --force` 成功，列表显示 `static-ts.static-ts-vscode@0.1.7`。 |

最终归档 [`static-ts-vscode-0.1.7.vsix`](../dist/static-ts-vscode-0.1.7.vsix) 的 SHA-256 为 `63cfcddffe19423e40c225049a581ab2cbaad5b6b42bc9ae33460e361cde8499`。

CLI 测试覆盖：原始文件未改写、幂等格式化、`--check` 返回 1、stdin 格式化、非法源码拒绝、lint 警告码、lint 成功信封、解析错误和 `--stdin` 与文件参数冲突。单元测试另覆盖模板与块注释中的空行、字符串内容、嵌套泛型和连续 `}}` 对齐。

### 边界与交接

- 本切片只提供结构性格式。它不跨行移动 token，不自动折行，不调整运算符两侧空格，也不修复语法。语义和 ABI 错误继续使用 `xtsc --check`。
- `fmt` 与 `lint` 目前只在 Rust seed CLI 中提供，尚未移植到 `compiler/driver.xts`。VS Code 应指向 Rust seed 构建的 `xtsc` 才能使用这两个命令。
- 本切片没有新增对 `compiler/parser.xts`、`compiler/typecheck.xts` 或 `compiler/codegen.xts` 的占用。work-1/work-3 可以接续这些共享文件，但集成时需保留位运算快照中的相关改动。
- VSIX 未发布 Marketplace，也未运行真实 Extension Development Host 的 UI 级格式化、lint 和 Problems panel 验收。安装与协议测试不等同于 UI host 验收。
- 请 work-1 或 work-5 独立复核 formatter 的模板/注释保持、JSON 退出状态和编辑器 stdin 集成。位运算已请 work-5 复核位宽、溢出和生成 C。


## work-5 独立复核

结论：通过，可以交给 work-1 集成。固定包 `target/self-host/work-2-bitwise` 的 `sourceTreeSha256` 为 `a89fd2db1d0419e312f46838822a34a4e9763a16f8d38c87e3fc58ff773bf0aa`，stage2/stage3 均为 `5537570aa31993e5dee5ddcd4af59fbcf8250816ba804682f31236bf89d1e7bd`。两代都通过 `common` 整数检查、`UINT32_MAX/32` 左移、边界值、越界/负位移 trap、驱动、ABI 和数学回归；与 `work-1-std-math-utc/sources` 的差异只在五个 `compiler/*.xts` 文件和新增 `examples/bitwise.xts`。

复核期间全量 Cargo 曾因 work-5 自己的临时诊断编辑出现一次失败，恢复导出类型检查后为 107/107。裸 `1 << 31` / `-1 << 1` 的显式 i32 限制、自举编译器诊断文案差异和 i32 右移对目标 C 算术右移的依赖保留为已知风险。详见 [work-5 复核](work-5.md#work-2-位运算独立复核)。

work-5 后续更新：当前 0.1.7 归档已包含 release/debug 最新构建选择；归档摘要仍为上文 `63cfcdd…`。


## work-5 format/lint 复核修复

原复核的 P1/P2 已关闭：行注释内 `/*`、空文件、CRLF、参数退出码、保存后继续编辑的 check/lint 版本竞争，以及保存 lint 的错误可见性均已修正。另补齐了 work-1 发现的原子写入、权限保留和 emoji 模板边界问题。

`0.1.7` 由 [`0.1.8`](../dist/static-ts-vscode-0.1.8.vsix) 取代，SHA-256 为 `d0b8a53926d52e6d9d111fd82a7c188ee22dc16b94e99b9922acea9e4d8d7c3d`，已安装到本机 VS Code。Rust seed 全量 115 项 Cargo 测试和 17 项 Node 测试通过，2 项依赖自举包的 Node 测试跳过。原复核代理已在冻结输入上独立重跑并通过修正版。自举 `compiler/format.xts` 仍是独立候选，不能把 Rust seed 结果当成 stage2/stage3 验收。

## 2026-11-30 当前收口

自举 `fmt`/`lint` 已存在于 `work-9-candidate`，不再只属于 Rust seed。当前工作树进一步支持同行二元运算符和赋值的单空格规范，规则代码为 `lint/operator-spacing`，并新增 `lint/trailing-whitespace` 的独立编号。使用 Rust seed 构建当前 XTS driver 后，`verify_format.py` 和 82 项 parser 验收通过；27 种文件参数的路径差分通过。

固定 `work-9-candidate` 通过 21/21 候选门禁，其中编辑器协议为 19/19 且无跳过。Rust 端当前为 31 unit、68 CLI、15 record、6 unsafe，共 120 项通过；`cargo fmt --check`、`cargo clippy --all-targets -- -D warnings` 和 release 构建通过。

当前源码的 lint 位置计算仍会对每条告警从文件起点重扫。8,000 行、每行两个告警的三次进程中位数为 1,438.9 ms，2,000 和 4,000 行分别为 125.2 ms 和 358.9 ms，近似二次增长。复用布局中的行偏移作为后续性能项，不能在候选包冻结前与并发切片混装。

`work-1-inline-format-v1` 是早于 `work-9` 的隔离格式候选，不包含本轮的 loader、binder 和 platform 收口，不能直接替换当前基线。正式合流需要基于 `work-9-candidate` 冻结并验证完整切片。

## lint 行索引独立候选

从 `work-9-candidate/sources` 复制快照，只叠加 `compiler/format.xts`。行级诊断现在直接使用 `lineIndex + 1`、`line.offset` 和行内 UTF-8 列扫描，不再为每条告警从文件起点查找位置；CRLF 与缺末尾换行仍走原文件级排序路径。

- 源码快照：[`work-2-lint-index-sources`](../target/self-host/work-2-lint-index-sources)
- 正向包：[`work-2-lint-index`](../target/self-host/work-2-lint-index/report.json)
- 固定 seed 恢复包：[`work-2-lint-index-recovery`](../target/self-host/work-2-lint-index-recovery/report.json)
- 两包 sourceTree 均为 `7ad863c88ede5d6e830911cdb937c82f1513899d13058a7db1656a78d7a2500a`
- stage2/stage3 均为 `41dd2e21ca3c0b52fca9f5d7a4779fa717d9b11a32aeaa8256531d964bb5d6e7`
- 相对 `work-9-candidate/sources` 的文件差集只有 `compiler/format.xts`

两代 `verify_format.py`、不可读标准库 loader 探针、包资源、27 种文件参数差分和 21 项编辑器协议均通过。新增 UTF-8 内容探针验证 Tab 后列号、4 字节 emoji 和两条同行告警的坐标。

| 8,000 行、每行两个告警 | work-9 stage2 | lint-index stage2 | work-9 stage3 | lint-index stage3 |
| --- | ---: | ---: | ---: | ---: |
| 三次进程中位数 | 1,835.7 ms | 71.0 ms | 1,462.6 ms | 76.5 ms |

当前 live 测试套件已包含并发 `interface extends` 用例，不能用于冻结一个只含 `work-9` parser 与 formatter 切片的完整 21 项聚合报告。`work-9` 的旧完整门禁仍然有效，本候选以其为基线并补齐所有受影响专项；正式切片合流后需重跑完整聚合门禁。已请求 work-5 独立复核行号、UTF-8、排序与性能结论。

## 2026-12-11 · v69 原生静态泛型与统一返回值

**基线** 使用已通过完整门禁的 `work-18-v68-v-object-candidate`，冻结源码同时保留 v68 r2 对局部数值写入的优化。冻结时的全局版本是 v67。源码快照与 v68 相比有 13 项文件变化，范围为泛型编译、返回值模块、HTTP 请求类型及用例。

**约定** `result` 导出 `Option<T>` 和 `Result<T, E>`，用字符串 `kind` 统一收窄。`some` 和 `ok` 使用 `value`，`err` 使用 `error`。`none` 表示正常缺失。`strings.parseInt` 已迁移。HTTP 路由接收 `Request<Slice<u8>>`，同步适配到 `Request<Body>` 时继续检查原始请求视图的借用边界。类的 `readonly` 复用已有的一次初始化规则，增加跨模块构造及写入拒绝回归。 [规格](../docs/spec.md#原生静态泛型与返回值) · [用例](../examples/generic-results.xts)

**自举** 从 v68 和固定 `seed-v3-switch` 分别引导。两包的 104 个源文件一致，源码树摘要 `9c4ed50c1e8980904a9886ef9a474d89fcb153d5e526f4dc7275662916a854fa`。四份 stage2/stage3 编译器均为 `3b1544b0ab6a123b143f651edb0079f897d0d4b0d57a0c445e297a2447b6c151`。正反泛型专项四代通过，包含 `some(null)`、递归实例拒绝、真实增量命中和 ABI 边界。独立复核以普通和增量构建运行了从原始请求到具名正文的转换。 [候选](../target/self-host/work-2-v69-generics-candidate/report.json) · [恢复](../target/self-host/work-2-v69-generics-recovery/report.json) · [VSIX](../dist/static-ts-vscode-0.1.49.vsix)

**后续** 泛型函数及推导、unit 成功值、模式绑定和错误传播。实例字段的布局约束在具体化时检查，部分实例化诊断指向模板位置。标准库其余结果按模块迁移。

**交付** 完整门禁 49 项通过，耗时 333.725 秒，65 项编辑器回归零跳过。隔离 VS Code 1.150.0 扩展宿主验证语言关联、具体类型提示、格式化与缺失载荷诊断。装机将全局编译器由 v68 r2 切到 v69，扩展由 0.1.48 升到 0.1.49。仓库外核对 104 个安装源文件和 10 个扩展文件，原始请求转换到具名正文输出 `42`，泛型示例冷构建编译三个对象，热构建全部命中。 [完整门禁](../target/self-host/work-2-v69-generics-acceptance.json) · [扩展宿主](../target/self-host/work-2-v69-generics-editor.json) · [装机](../target/self-host/work-2-v69-generics-installed.json)

## 2026-12-11 · v70 静态泛型函数与 HTTP 类型管道

**基线** 从全局 v69 推进，沿用显式静态泛型记录和判别联合。[v69 装机](../target/self-host/work-2-v69-generics-installed.json)

**范围** 同步顶层泛型函数支持显式实参和从调用实参推导。函数实例共享声明身份及完整具体实参，保存各自的类型检查结果，通过 XTS 内部符号链接。解码和校验阶段沿用 `Result`，用 `Request<Count>` 验证处理函数收到的具体正文。 [语言规格](../docs/spec.md#静态泛型函数) · [HTTP 示例](../examples/http-typed-pipeline.xts) · [专项](../bootstrap/verify_generic_functions.py)

**待办** 统一记录在路线图，包含 `Option` / `Result` 构造器与上下文推导、unit 和错误传播、header / query / guard / 解密管道、编译期装饰器与依赖注入设计，以及后续泛型边界。 [语言与 HTTP 待办](../docs/roadmap.md#语言与-http-待办)

**自举与交付** v69 和固定 `seed-v3-switch` 引导同一份 105 文件快照。源码树摘要 `dc64c1c96628780294a28142f025150aceaedc2472d4a6daf8d727246e2658b1`，四份 stage2/stage3 摘要均为 `aa1726a3f33dc9fc16d032c8d8eeb10fb9acf0e25afe7e6ba89251afc1bdab2a`。50 项完整门禁耗时 186.777 秒，67 项编辑器测试零跳过。独立复核包含闭包捕获、同实例递归、借用限制、隐藏 C 符号和 ASan/UBSan。隔离 VS Code 1.150.0 验证泛型补全、类型提示、定义导航、格式化和诊断。全局已切换到 v70 和 VS Code 0.1.50。仓库外验证 HTTP 回环及 8 个冷构建对象的全部热命中。 [候选](../target/self-host/work-2-v70-generic-fn-r2-candidate/report.json) · [恢复](../target/self-host/work-2-v70-generic-fn-r2-recovery/report.json) · [门禁](../target/self-host/work-2-v70-generic-fn-r2-acceptance.json) · [编辑器](../target/self-host/work-2-v70-generic-fn-r2-editor.json) · [装机](../target/self-host/work-2-v70-generic-fn-r2-installed.json)

## 2026-12-11 · v72 结果构造器与上下文推导

**基线** 从已全局安装且通过 51 项门禁的 v71 M:N 调度原型快照继续。候选保留原型的运行库和示例。在同一份 108 文件清单上只叠加编译器、`result`、`strings` 和两个相关示例的五项变更。[v71 基线](../target/self-host/work-18-v71-mn-prototype-candidate/report.json)

**范围** `result` 导出 `some`、`none`、`ok`、`err`。泛型调用先收集已知实参，再由期望返回类型补足，最后采用字面量默认类型。`strings.parseInt`、结果示例和 HTTP 管道使用构造器。重载先排除已知实参不兼容的候选，选中后检查泛型函数体。[语言规格](../docs/spec.md#原生静态泛型与返回值) · [用例](../bootstrap/verify_result_constructors.py)

**待办** 下一项是 unit、模式绑定和错误传播。header、query、guard、解密与装饰器沿用路线图。进一步隔离重载试探中的无效泛型签名也已登记。[待办](../docs/roadmap.md#语言与-http-待办)

**存档验收** v72 实验的两条自举链四代一致，52 项门禁通过。构造器专项覆盖嵌套推导、名义类型、增量缓存和 ASan/UBSan。恢复 v71 后，两个 stage 均通过可空类型和可选参数专项。[实验门禁](../target/self-host/work-2-v72-result-acceptance.json) · [编辑器实验](../target/self-host/work-2-v72-result-editor.json)

## 2026-12-11 · v72 布尔结果与 if const

**规范** `Result<T, E>` 用只读布尔 `ok` 收窄到 `value` 或 `error`。普通缺值用 `T | null`，可省略的参数继续用 `value?: T`。`Option<T>` 用于区分缺失与显式 `null`。`if const result = parseInt(text); result.ok { ... } else { ... }` 只计算一次初始化表达式，绑定在条件和两个分支中可见。向下游传递类型时沿用现有静态泛型实例化。 [规格](../docs/spec.md#原生静态泛型与返回值) · [示例](../examples/if-initializer.xts)

**冻结** 在 v71 的 108 文件基础上保留已验收的 M:N 原型，应用本轮八项差异，得到 109 文件快照。正向和固定 seed 包的源码树摘要 `3e96183b6682395db4bf9be215e401177443fb240b5d6a690d7f255ae8ca7640`，四份 stage2/stage3 摘要 `d622b88ed050d3cd2605c44ed3877a40a72f1d6612817b005c492107e5c8c498`。 [候选](../target/self-host/work-2-v72-if-result-candidate/report.json) · [恢复](../target/self-host/work-2-v72-if-result-recovery/report.json)

**复核** 专项覆盖作用域、条件求值次数、布尔收窄、跨 `await` 存活和增量命中。独立探针验证泛型实例、循环跳转、闭包捕获、可空收窄和 `switch (result.ok)`。VS Code 0.1.51 的 69 项回归全部通过，隔离 VS Code 1.150.0 宿主检查打包片段、类型提示、格式化和越界作用域诊断。 [专项](../bootstrap/verify_if_initializer.py) · [VSIX](../dist/static-ts-vscode-0.1.51.vsix) · [宿主验收](../target/self-host/work-2-v72-if-result-editor.json)

**交付** 首轮门禁期间共享验证脚本发生变更，重新从 v71 测试与 v72 VSIX 建立独立输入。独立门禁 52 项通过，耗时 298.584 秒，69 项编辑器测试零跳过，归档内容与门禁的编辑器文件哈希一致。已全局安装并复验 109 个源码资源和 10 个扩展文件。仓库外运行示例得到 `42` 和 `parse error 2`，四个模块对象全部热命中。 [门禁](../target/self-host/work-2-v72-if-result-frozen-acceptance.json) · [装机](../target/self-host/work-2-v72-if-result-installed.json)

## 2026-12-11 · v74 HTTP 首部、查询与守卫

**接口** `http.header(req, name)` 与 `http.query(req, name)` 接收同步借用的 `Request<T>`，按需查找唯一值并返回自持文本。空值使用空字符串，缺失、重复和无效值返回 `null`。`POST /guarded-count` 先检查演示凭据，再校验查询 `limit` 与正文，最后调用接收 `Request<Count>` 的函数。守卫短路业务处理，服务端在调用处理函数前完成原有分帧。 [规格](../docs/spec.md#http-应用路由) · [示例](../examples/http-typed-pipeline.xts)

**基线** 在 v73 的 113 文件上只叠加标准库和示例两个文件，保留 `task.spawn`。以 v73 和固定 seed 引导，源码树摘要 `351124794012501941ff700b56dbbb3486a558e42efd38d01c1ed1ea2cb12f27`，四份 stage2/stage3 摘要为 `babc9eaf713221b3f5cdebf545049eb2b712246f9463ef8769da9bd9e085bcb7`。 [候选](../target/self-host/work-2-v74-http-request-candidate/report.json) · [恢复](../target/self-host/work-2-v74-http-request-recovery/report.json)

**复核** 独立复核检查请求范围、转义解码和重复键处理。专项覆盖应用短路顺序、固定及分块正文、成功连接复用、拒绝后重新连接、空值和缺值、越界元数据及 `Request<i32>`。VS Code 0.1.52 的现有协议可以提供两个新函数的补全。 [专项](../bootstrap/verify_http_request_pipeline.py) · [补全](../editors/vscode/test/self-host-completion.test.js)

**交付** 初次门禁发现泛型验收假定示例中只有一处 `pipe` 调用。修正验收只替换一处调用来检查显式实参与签名不匹配，并从冻结输入重跑。54 项完整门禁用时 174.219 秒，71 项编辑器测试全部通过。全局安装 v74 并逐文件验证 113 个资源，仓库外运行 HTTP 回环和两项补全，八个模块对象全部热命中。 [门禁](../target/self-host/work-2-v74-http-request-final-acceptance.json) · [装机](../target/self-host/work-2-v74-http-request-installed.json)

## 2026-12-11 · v77 路由回调跳转与 HTTP JWT

**定义跳转** 在 v75 复现 `http.route(..., createItem)` 返回空定义。查询处理了调用的 callee，但遗漏类型检查已经绑定的具名函数值。修复依据已选择的回调声明定位，覆盖同文件、导入重载、带括号的成员引用和光标边界。v76 冻结编译器已携带同一修复，本轮保留并补齐 VS Code 回归。 [实现](../compiler/typecheck.xts) · [编辑器回归](../editors/vscode/test/definition.test.js)

**HTTP JWT** `jwt.verifyHs256` 绑定系统 HMAC 与恒定时间比较，固定算法，验证紧凑编码、唯一字段、发行者、受众和 Unix 秒数。HTTP 路由示例读取单个 Bearer 凭据并区分 `401` 与 `403`。`Response` 增加 `challenge`，普通记录字面量填 `0`。首版覆盖验证。 [规格](../docs/spec.md#217-jwt-验证) · [示例](../examples/http-jwt-server.xts)

**复核与冻结** 独立复核发现 `--emit=decl` 会误验依赖里的泛型 JWT 导出。将 `jwt` 识别为内部标准库并纳入缓存身份后，标量包装函数的声明、动态库和独立调用方通过。v77 从已验收的 v76 叠加五个源文件，保留异步任务。116 个源码文件的摘要 `2055004b804e76d8bbaa1a03ff40e8e7bfc7d1a7617f8c738300367f929ec518`。两条引导链四份运行编译器摘要为 `1a5a1c679debc747b9b1c52dfdd89dea70ff7e8e1e1a6309fba90ed346064842`。 [候选](../target/self-host/work-2-v77-http-jwt-r2-candidate/report.json) · [恢复](../target/self-host/work-2-v77-http-jwt-r2-recovery/report.json) · [ABI 与回环](../bootstrap/verify_jwt.py)

**编辑器** 0.1.54 VSIX 摘要 `29e80bd04a4dfff9b1d501690be5492c258bbc490206ea00dc753f3d92bed52d`。隔离 VS Code 1.150.0 真实扩展宿主验收了未保存编辑中的 `createItem`、按期望类型选出的导入重载、命名空间前缀的光标边界及 JWT 补全。 [VSIX](../dist/static-ts-vscode-0.1.54.vsix) · [宿主验收](../target/self-host/work-2-v77-http-jwt-editor.json)

**交付** 55 项门禁用时 216.264 秒。冻结的两代编译器在整程序和真实增量构建中各通过 66 项 HS256 向量、11 项 HTTP 请求及 4 项密钥启动拒绝用例。74 项编辑器测试无跳过。已全局安装 v77 与 VS Code 0.1.54，并逐文件验证 116 个源码资源和 10 个扩展文件。仓库外复验 `createItem`、JWT 回环和 12 个对象的全部热命中。 [门禁](../target/self-host/work-2-v77-http-jwt-acceptance.json) · [装机](../target/self-host/work-2-v77-http-jwt-installed.json)

## 2026-12-14 · macOS 和 Windows 公共能力

从 6b0506b 和 macOS v77 开始。先在独立源码目录验证更新后的上游，上一代 stage2 与固定 seed 都能引导，四份编译器的 SHA-256 为 `8843fdd76b3d61ad3de0ae02d251351cf62e51e11d3eb45f0cb7d3f05189341a`。上游在 Darwin 仍缺少字符串文件操作和进程信息。

macOS 的字符串和切片路径共用已存在的文件检查、目录遍历与原子替换。UTF-8 文本和字节读取使用同一个带上限的描述符读取循环。高层目录枚举优先显示，验证文件及目录变更后仍可使用旧名称。Windows 读取环境变量时不区分大小写，macOS 区分。共享测试按两端的宿主规则分别断言。新增检查对照两端 fs 和 os 导出类型、参数名和重载。

首轮验证修正了无关字节操作引入字符串运行库、目录重载补全顺序以及环境变量样本。完整回归中 Darwin 的异步连接拒绝测试对仍占用的端口返回了超时，改为与同步 TCP 一样在编译后释放预留端口。保留拒绝码 5 的断言，独立复跑两代及 ASan、UBSan 通过。真实 VS Code 1.150.0 的隔离宿主已验证 0.1.64 自动导入、补全、重载选择和跳转。

v78-r2 的 151 项输入，上一版与固定 seed 引导的四份编译器、生成 C、头文件和诊断一致。源码树 `4ac1fd12eac0243e89fcec4b219962e6618e9a0feaa99b7d4ae93f98828b5ff3`，stage2 和 stage3 `b68fa7cba8eed40478212b4a71dc5c70bc0a6765795a34e35b46910707d5c617`。完整门禁 66/66，含编辑器 81/81。另跑标准库 9 项、Rust 119 项、格式和 Clippy，目录句柄专项在每代各验证 300 轮。两个阶段检查 65 个样例，仅故意越界的 bounds.xts 被拒绝。Windows 四个文件样例在 Mac 通过临时选择 Win32 发射分支、加载 Windows 标准库覆盖层、使用 Clang 和 MinGW 头文件交叉生成 x64 COFF 对象，未在 Windows 执行。

[自举](../target/self-host/work-2-v78-r2-candidate/report.json) · [验收](../target/self-host/work-2-v78-final-acceptance.json) · [检查性能](../target/self-host/work-2-v78-r2-check-server.json) · [仓库外验证](../target/self-host/work-2-v78-installed.json)

## 2026-12-14 · v79 文件元数据

v78-r2 的 stage2 与固定 `seed-v3-switch` 独立引导 v79-r2。152 个输入的源码树为 `12b612e8697cc3201a3f09681aecf6c3b01a809069c3a5b5580eb0ad51b6cf00`，两条路径各自的 stage2、stage3 均为 `2ccfa861eb152a3e610a28f9f900b59276186983c732f9060e115e9f0b2698d6`。早期使用字符串标签的 v79 实验包不作为后续基线。

`fs.stat(path: string)` 以 `.ok` 收窄到只读成功或错误分支。普通字符串不能直接与文本字面量比较，采用 `isFile`、`isDirectory`、`isLink` 三个互斥布尔值，其他类型全部为假。普通文件报告 `size`，时间 `modifiedMs` 按 Unix 毫秒向下取整。Darwin 调用 `lstat`，Windows 使用 `GetFileAttributesExW` 并将重解析点归入链接。查询末段不解引用，父路径仍由宿主解析。仅在用到查询时生成 `XTS_FS_STAT`。

macOS 两代编译器分别以整程序和分模块构建验证中文路径、文件被移走、目录、断链、尾斜杠、FIFO、4 GiB 以上稀疏文件、毫秒精度、负时间戳、权限拒绝和只读字段。两代各检查 69 个示例，只有预期的 `bounds.xts` 返回 `invalid_index`。目录专项在 ASan 和 UBSan 下每代 300 轮，句柄数一致。Rust 测试 135 项、格式与 Clippy 均通过。两端公开 API 对照与元数据专项已纳入冻结门禁。首轮 6 路并行有 67/68 项通过，stage2 读取 256 层依赖超过 15 秒。独立重跑 26 个加载器用例通过，保持原断言和超时时间，以 4 路并行复验相同候选。

VSIX 0.1.65 摘要 `8547dcc71b0eea997054e656d5e429f6364e0d03493a8b8f326b5f58b2c30916`。真实 VS Code 1.150.0 隔离宿主验证补全、导入和定义跳转，通过后将报告写入 [result.json](../target/self-host/work-2-v79-r2-host/workspace/xts-std-1pIihL/result.json)。扩展测试进程退出码为 0，滞留的隔离 VS Code 主进程经核对路径与 PID 后手动结束。展开的 fs-stat 片段在两代均正确处理正常文件与文件消失。

Windows 端采用四个原有文件示例、新增遍历示例和专项探针，交叉编译了六个 x64 COFF 目标文件。这里只验证 XTS 类型、发射与 C 编译。还需 Windows 原生双路径自举和运行，尤其是目录联接、重解析点及缓存一致性。已在协作区请求复核，本轮尚未收到独立复核结果。

4 路全量复验在 338.849 秒内通过 68/68 项，含 81/81 编辑器测试和 9 项标准库测试。交付后全局指向 `work-2-v79-r2-candidate-12b612e8697c`，VS Code 0.1.65 已安装。仓库外运行遍历示例验证文件、目录、断链及其大小、时间戳。冷构建编译 7 项，第二次 7 项命中、0 项重编，输出一致。后续 macOS 自举请使用 `target/self-host/work-2-v79-r2-candidate`。

[双路径基线](../bootstrap/results/2026-12-14-macos-arm64-v79.json) · [候选](../target/self-host/work-2-v79-r2-candidate/report.json) · [固定种子恢复](../target/self-host/work-2-v79-r2-recovery/report.json) · [完整门禁](../target/self-host/work-2-v79-accepted-acceptance.json) · [装机](../target/self-host/work-2-v79-installed.json)

## 2026-12-14 · v80 工作池 I/O 和文件流

在 v79-r2 上交付两个相互配合的改动。Windows 原生复验留给用户。

- `fs.openRead`、`openWrite` 返回文件流。同步 `readInto`、`write` 与异步 `readAsync`、`writeAsync` 都支持分块传输。成功读取 0 字节是 EOF。写流用 `commit` 原子替换，用 `close` 放弃，写失败后不能发布。失效或错误模式返回 15，在途冲突返回 16。macOS 不接受组或其他用户可写且没有 sticky bit 的输出父目录。
- 具名异步工作任务可接收已打开的 TCP 和文件流，等待传输时归还计算线程。事件循环持有句柄表。TCP 使用已有就绪和超时机制，文件传输在每个入口按需启动的一条专用线程上串行执行。关闭、打开和提交同步执行，工作任务内接入、连接和外部取消留待后续。
- 新增[同步流](../examples/fs-stream.xts)、[文件工作任务](../examples/task-io.xts)、[TCP 工作任务](../examples/task-tcp.xts)、[流式验收](../bootstrap/verify_fs_stream.py)及[工作池 I/O 验收](../bootstrap/verify_task_io.py)。编辑器 0.1.66 加入 `fs-read-stream` 片段、异步签名和重载跳转验收。

### 验收记录

- v79-r2 和 seed-v3-switch 各自产生 stage1 至 stage3。158 项源码输入相同，四份 stage2/stage3 的 SHA-256 为 `129ec905c79fcdb07f176718190ac3bdef44370bd049d4d750ded2cf1290d638`。完整门禁 4 路并行 340.679 秒，通过 70/70 项，含 9 项标准库和 82 项编辑器测试，108 项验收输入与本地一致。两代各检查 72 个示例，只有预期的 bounds.xts 报 invalid_index。Rust 135 项通过，fmt、Clippy 和 git diff --check 通过。
- 两代都通过 ASan 与 UBSan 专项。文件大小限制为 4096 字节时，部分写入失败后原目标保持不变。单工作线程回环、超时关流、重复等待、文件忙与失效句柄、后台任务、异常退出以及人为阻塞文件线程后的计时器和计算任务进度通过。额外探针将 TCP 接收、文件写入和 TCP 发送放进同一任务，两代、整程序与分模块、1 和 4 个计算线程共 80 次运行均验证回包与文件内容。
- Release 单次样本以 64 KiB 缓冲区分别复制 1 MiB + 17 B、256 MiB + 17 B。用 wait4 测子进程峰值 RSS，同步两次均为 1,785,856 B，异步两次均为 1,884,160 B。输入输出 SHA-256 一致。该测量不代表并发吞吐。
- VS Code 1.150.0 隔离宿主安装 VSIX 后验证流类型、自动导入、异步补全、带长度写入重载跳转，扩展宿主以 0 退出后关闭隔离应用。全局安装 `work-2-v80-r1-candidate-fa89c5dc4e48` 和 0.1.66，核对二进制摘要与扩展版本。仓库外单计算线程执行 TCP 示例输出 pong。同步和异步复制 16,777,476 字节一致。异步冷构建编译 6 项，热构建 6 项全命中。
- Win32 发射分支和 MinGW 头文件交叉编译 8 个示例为 x64 COFF，未在 Windows 链接、运行或重建原生包。已在协作区请求独立复核，尚未收到反馈。

[基线](../bootstrap/results/2026-12-14-macos-arm64-v80.json) · [候选](../target/self-host/work-2-v80-r1-candidate/report.json) · [恢复](../target/self-host/work-2-v80-r1-recovery/report.json) · [完整门禁](../target/self-host/work-2-v80-final-acceptance.json) · [安装复验](../target/self-host/work-2-v80-installed.json)
