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

## 2026-12-15 · v81 流式接口提案

[ADR 0007](../docs/adr/0007-stream-byte-counts.md) 修订为文件流读取成功后返回有效前缀的只读借用切片，使用 `chunk.length`，写入仍用 `bytesWritten`。首要依赖是联合载荷借用检查和跨挂起的缓冲区复用规则。下一步用文件到 TCP 验收短读、短写和部分失败。本轮仅设计，v80 行为不变。

本机 v80 临时样例验证了 `Result<i32, u8>` 和自定义错误记录。`Result<Slice<u8>, u8>` 被拒绝，诊断为 `invalid_union_declaration`。`throw` 与 `try/catch` 均为 `parse_error`，内建 `Error` 不存在。空值断言失败时 `xtsc run` 报告 trap 并返回 134。已将类型化错误传播和资源清理列入待讨论项。

## 2026-12-15 · 资源释放与错误边界

[ADR 0008](../docs/adr/0008-resource-lifetime-and-error.md) 最初建议由 `using` 标出所有者。考虑临时结果也需要追踪，修订为由编译器在资源创建成功时自动接管清理，先验证同步文件流。错误根类型另议。

macOS v80 Release 补测将子进程的描述符上限设为 64。只返回 `openInput().ok` 和通过两个别名读取后离开作用域均只完成 61 次打开。通过其中一个别名关闭一次可完成 256 次。提案中的 `firstByte` 示例通过 v80 类型检查，自动清理尚未实现。

## 2026-12-15 · 文件方法与流工厂

[ADR 0007](../docs/adr/0007-stream-byte-counts.md) 补充 `fs.createReadableStream`、`fs.createWritableStream` 和 `fs.createReadWriteStream`。文件方法委托给 `file.stream`，共用位置及在途状态。工厂返回值持有资源，文件上的流视图借用资源。[ADR 0008](../docs/adr/0008-resource-lifetime-and-error.md) 补充临时文件跨挂起清理。链式打开的错误传播与 `"rw"` 原地写入仍待确定。仅设计，未改 v80 实现。

## 2026-12-15 · v81 文件资源与流实现

v81-r1 已安装。将 `fs.openRead`、`fs.openWrite` 改为 `fs.createReadableStream`、`fs.createWritableStream`，新增 `fs.createReadWriteStream` 和 `fs.open`。仅文件层持有者可以关闭或提交，临时结果、作用域退出、循环跳转和返回的清理由编译器生成。读写方法共用文件位置，`rw` 原地更新已有文件，`w` 只在显式提交时发布。[示例](../examples/file.xts) · [接口与边界](../docs/spec.md#文件流)

- v80-r1 正向引导与 `seed-v3-switch` 恢复包的 159 项输入一致，四份编译器摘要均为 `a165ed77974f5fe58df164be2fe9475d2df96ac21547d7e84ca746ad245eea02`。完整门禁 71/71，用时 372.373 秒。Rust 测试 135 项、格式和 Clippy 通过。两代检查 73 个示例，只有预期越界负例被拒绝。
- 两代通过文件流、工作任务 I/O 及[资源生命周期](../bootstrap/verify_file_lifetime.py)的 ASan/UBSan 复验。64 个文件描述符上限下完成 256 轮循环，验证了临时结果、辅助函数转移、局部别名、提前返回、未提交放弃、跨挂起、读写位置和 11 个诊断。
- 扩展 0.1.67 的 83 项测试零跳过。两次直接启动应用未进入测试，改用 VS Code CLI 在隔离宿主 1.150.0 通过流方法提示、声明跳转和自动导入。已核对全局安装后的 VSIX 内容及编译器摘要。
- 仓库外运行 `file`、`fs-stream`、`task-io` 复制 16,777,476 字节并校验摘要。冷编译分别生成 5、5、6 个模块，第二次全部命中。单次 Release 复制 256 MiB 加 17 字节，独立缓冲区示例峰值 RSS 约 14.02 MiB，固定数组工作任务约 1.78 MiB。两者均逐字节校验摘要。[验收摘要](../bootstrap/results/2026-12-15-macos-arm64-v81.json)
- Windows 仅做公开 API 对照与 9 个 x64 COFF 交叉编译，原生留给用户。已在协作区请求独立复核。后续继续有效前缀借用、通用流组合和错误传播。暂不支持直接穿透 `FileOpenResult` 链式调用，消费后别名仍由运行时检查。

## 2026-12-15 · v82 · prof
从 v81 开始实现按需内存、GC 和资源采样及程序退出时的 --metrics。核对非统计程序开销、增量缓存、双路径自举、编辑器与安装。

### v82-r1 完成

- 新增 [prof](../stdlib/prof.xts) 三个只读采样函数与 [示例](../examples/prof.xts)。进程 RSS 独立于本线程的对象、字符串、集合分配及 GC 计数。对象分配次数不代表存活对象数。资源读取遍历当前入口表，包含在途文件传输。[口径](../docs/spec.md#运行时统计-prof)
- 编译和运行支持 `--metrics`，退出时向 stderr 输出 JSON。没有采样调用和开关时裁剪统计热路径。整程序、增量缓存与 Windows 构建分支分别纳入统计位。
- [双路径验收](../bootstrap/results/2026-12-15-macos-arm64-v82.json)记录 163 个源文件、四份相同的编译器和 72/72 套件，耗时 290.877 秒。两代检查 74 个示例，只有预期越界负例报错。prof 与工作池 I/O 的 ASan、UBSan 专项通过。Rust 135/135、格式与 Clippy 通过。
- 编辑器 83/83，扩展 0.1.68 在 VS Code 1.150.0 隔离宿主验证自动导入、签名和跳转。全局安装版本 `work-2-v82-r1-candidate-210357f6f76f`，安装后复核扩展清单与脚本。仓库外 16,777,476 字节复制冷编译 5 个模块、热命中 5 个。关掉开关后无报告。
- 四次复制的峰值 RSS 均与 wait4 一致。四个 Release 样例关闭统计后无统计符号，文件大小与 v81 相同。编译器自身开启统计后，检查 driver 的 stdout JSON 与普通构建逐字节相同。编译器大量使用手动分配，托管堆指标不包含这部分内存。
- Windows 驱动覆盖文件通过类型检查，使用 Release 交叉发射器生成驱动和 9 个示例的 x64 COFF。临时未优化发射器在默认栈生成驱动时失败，调为 32 MiB 后得到与 Release 相同的 C。尚未在 Windows 原生运行。已请其他 work 复核，待反馈。本轮未提交或推送。

## 2026-12-15 · v83 · 跨函数字符串返回

从 v82-r1 引导。先记录 [ADR 0009](../docs/adr/0009-static-ownership-and-string-returns.md)，再验证调用者持有短期结果、长期值安全回退、增量失效与峰值内存。

### v83-r2 完成

- 在 [ADR 0009](../docs/adr/0009-static-ownership-and-string-returns.md) 记录静态所有权、借用、分配区与显式共享的渐进方案。编译器为可证明短期使用的同步字符串结果传入局部存储，复用 64 个 UTF-16 码元的内联空间。支持直接转发、具体化泛型和紧邻返回的不可变绑定。r1 专项发现 `return (result)` 需要从外层分组读取绑定，r2 已修复。C ABI 继续拒绝托管字符串返回。无追踪 GC 构建保证仍待后续。
- [同一示例](../examples/string-return.xts) 50 万轮、两版 Release 交替 7 次，外部峰值 RSS 中位数同步 61.06 → 1.66 MiB，异步 7.14 → 1.64 MiB。累计托管分配 45,777,780 → 0 字节。长结果 200 万轮累计分配 345,777,780 字节，结束时托管堆使用量为 0。挂起闭包保存跨模块字符串，在真实 22 次 GC 后仍读取正确结果。保留 GC 和 prof 的真实压力用例。
- [v83-r2 验收记录](../bootstrap/results/2026-12-15-macos-arm64-v83.json) 包含 v82-r1 和固定 seed 的 164 个相同输入，四份编译器一致。完整门禁 73/73，耗时 316.439 秒。ASan 和 UBSan 字符串专项两代通过。75 个示例中只有预期的越界负例报错。Rust 135/135、格式、Clippy 通过。相同 v83 驱动源码无缓存发射 C，11 组成对中位数 206.047 → 205.655 毫秒，未测出明显变化。自举编译器增加 18,208 字节。
- 已安装 `work-2-v83-r2-candidate-2e51886c4a50` 和 VS Code 0.1.69。扩展 84/84，VS Code 1.150.0 隔离宿主验证补全、自动导入和返回值调用的定义跳转。仓库外冷编译 2 个模块、热命中 2 个，关闭统计后输出正确且 stderr 为空。Windows 驱动和 11 个示例生成 x64 COFF，原生复验由用户后续完成。已请求独立复核，未收到反馈。

## 2026-12-15 · v84 · 文件 Buffer 与局部集合

从 v83-r2 引导，验证异步读取的临时缓冲区转移、跨写入挂起的存活、退出清理和逃逸回退，扩大整数 Set、局部 Map 和 Set 的确定性清理范围。

- v84-r1 已交付。[ADR 0009](../docs/adr/0009-static-ownership-and-string-returns.md#v84-文件缓冲区与局部集合)记录文件读取缓冲区从 I/O 线程转交协程帧、写入挂起期间借用和提前退出清理。整数 Set 和不可变局部别名共享原始集合的释放点。闭包、外层存储和无法证明的调用保留原先的分配区策略。一般 Buffer 构造与跨用户函数所有权转移留待 v85。
- [专项](../bootstrap/verify_scoped_storage.py)与文件生命周期专项在两代编译器通过 ASan 和 UBSan，含多块并存、奇数补齐、逃逸、覆盖标准库引起增量缓存失效，以及进行写入时强制事件循环退出。两代各检查 76 个示例，仅预期的 `bounds.xts` 报 `invalid_index`。
- [验收数据](../bootstrap/results/2026-12-15-macos-arm64-v84.json)记录 165 项输入和四份一致的 stage2/stage3。门禁 74/74，322.902 秒，Rust 135/135，格式和 Clippy 通过。在相同 v84 驱动源码上交替测 11 组，无缓存发射 C 的中位数为 199.586 → 193.985 ms，未计 Clang 和链接。编译器从 1,226,744 增至 1,244,200 字节。
- 大文件复制每版一次，256 MiB 加 17 字节，进程峰值 RSS 12.66 → 1.92 MiB，GC 64 → 0 次，输出 SHA-256 相同。局部集合各 7 次，同步入口峰值 RSS 中位数 37.62 → 1.98 MiB，异步入口 5.78 → 1.98 MiB。两版使用同一同步集合函数。
- 已安装 `work-2-v84-r1-candidate-055073e016f8` 和扩展 0.1.70。编辑器 85/85，VS Code 1.150.0 隔离宿主验证集合别名补全与函数跳转。仓库外冷编译 3 个模块，热命中 3 个，关闭统计后无 stderr。另复制 16,777,475 字节，哈希相同，文件句柄与进行中传输归零。Windows 驱动和 12 个示例生成 x64 COFF，未原生运行。已请求独立复核，等待反馈。

## 2026-12-16 · v85 · Buffer 跨函数借用与返回转移

以 v84-r1 为基线。复用局部字符串存储与隐藏结果参数，分析具名同步函数的各个 Buffer 形参，覆盖跨模块转发、别名与异步挂起。未证明的用法保留入口分配。工作区已有 v81 至 v84 的修改，继续保留。

### v85-r4 实现与专项复核

- [分析模块](../compiler/buffer_storage.xts)按参数判定同步具名函数和活动泛型实例是否只借用 Buffer。为可证明的构造、切片和拼接提供调用方存储，跨挂起局部值由帧持有。C ABI 仍拒绝直接导出 Buffer。间接调用、闭包捕获与无法证明的用途保留原寿命。
- 开发版多层括号会使分析读错绑定，可能提前释放返回值。r4 沿整条分组表达式定位同一绑定，在[回归](../bootstrap/verify_buffer_return.py)覆盖返回、赋给外层变量、重叠存活和仅修改被调函数体的增量构建。额外在两代编译器验证泛型借用和跨挂起保留。
- 首轮门禁 74/75，唯一失败是 `prof` 样例仍期待分配 4 字节。v85 对 3 字节局部 Buffer 内联后实际分配为 0。macOS 和 Windows 验收脚本按冻结包能力分别断言旧值和新值。已用两版各自的 stage2、stage3 复验统计。v85 的 `prof`、`buffer_return`、`file_lifetime`、`scoped_storage` 另以 ASan 和 UBSan 验证。

### v85-r4 完成

- 以 v84-r1 和固定 `seed-v3-switch` 分别自编。167 项输入一致，四份 stage2/stage3 编译器 SHA-256 为 `6e8573a7c0a2ac06dbef9ce09c3bd19dab4212b8312d58d94f0f93e566680a6a`。重跑完整门禁 75/75，耗时 394.887 秒。Rust 135/135，编辑器 86/86，两个自举编译器各检查 77 个示例，仅拒绝预设的 `bounds.xts`。Windows 驱动及 13 个示例通过 COFF 交叉编译，未原生执行。
- [实测](../docs/adr/0009-static-ownership-and-string-returns.md#v85-实测)每版每场景交替运行 7 次。50 万轮短 Buffer 同步峰值 RSS 中位数 8.05 → 1.64 MiB，异步入口 7.11 → 1.66 MiB。5 万轮长 Buffer 同步入口 27.81 → 1.66 MiB，累计 19,700,000 字节不变，退出时占用归零。生成同一份驱动 C 的 11 组中位数 218.750 → 219.478 ms，编译器增加 17,504 字节。
- 已全局安装 v85-r4 和 VS Code 0.1.71。隔离宿主验证 `takeBuffer` 跳转和 `length: usize` 补全。仓库外冷编译 3 个模块，热命中 3 个，关闭统计后无 stderr。复制 16,777,475 字节哈希相同，文件、网络和进行中传输计数为 0。[验收摘要](../bootstrap/results/2026-12-16-macos-arm64-v85.json)

## 2026-12-16 · v86 · 记录与联合字段的存储

以 v85-r4 为对照。优先消除返回记录和 Result 中的临时字符串分配。字段独立判断，分别覆盖只读消费、部分字段被保留、整个记录逃逸、间接调用和跨模块增量编译。保持既有 ABI 和安全回退。

### v86-r2 完成

- [字段分析](../compiler/record_storage.xts)为同步函数直接返回的记录和联合字面量选择独立的可选目标。覆盖模板、拼接、数值转文本和具名函数新建的字符串及 Buffer。未知调用、捕获、外部保存和间接调用保守回退。联合各臂分别编号，原生导出限制保留。
- r1 在访问第九个字段时会撤销前八个目标。r2 区分未知访问和超出范围的已解析字段。每个宽度十次调用，8、9、12 个字段累计分配分别为 0、60、280 字节。正式[回归](../bootstrap/verify_record_return.py)还覆盖部分逃逸、泛型、跨模块、提前退出、原生导出与增量切换。压力测试让前一轮的记录实际存活至下一轮。
- 以 v85-r4 和固定 `seed-v3-switch` 引导，169 项输入一致，四份编译器 SHA-256 为 `d22b104676e1ace3e79ccd4dab44e517bffe7efe650d8909dd82f8f848da0ec4`。完整门禁 76/76，耗时 375.109 秒。Rust 135/135，编辑器 87/87，两代各检查 78 个示例，仅拒绝预设的 `bounds.xts`。两代均通过 prof 和返回字段专项的 ASan、UBSan。Windows 驱动和 14 个示例生成 COFF，未原生运行。
- 50 万次直接返回、记录包装和 Result 包装的 [内存对照](../docs/adr/0009-static-ownership-and-string-returns.md#v86-实测)各取 7 次中位数。记录和 Result 同步峰值 RSS 均为 61.08 → 1.66 MiB，异步入口调用同一同步函数时 GC 均为 11 → 0。同一份 v86 驱动源码分两轮预热后各交替运行 11 组，生成 C 的无缓存耗时中位数分别为 231.530 → 242.082 ms 和 192.516 → 193.719 ms。包含启动与写文件，不含 Clang 编译和链接。两轮均有小幅增加，增幅受环境波动影响。stage2 体积 1,261,704 → 1,262,600 字节。
- 全局 `work-2-v86-r2-candidate-7da48209c933` 和 VS Code 扩展 0.1.72 已安装。真实隔离宿主 1.150.0 完成 `makeLabel` 定义跳转和 `text: string` 补全并以 0 退出。隔离窗口关闭后，单独停止仍在等待的外部 CLI，退出码 143。仓库外冷编译 3 个模块，热命中 3 个，关闭统计后无 stderr。复制 16,777,475 字节哈希一致，资源计数归零。[验收摘要](../bootstrap/results/2026-12-16-macos-arm64-v86.json)
- 开发时用非优化驱动在默认约 8 MiB 栈下生成编译器自身 C 时出现栈溢出，旧版 v85 同样可复现。提高开发进程栈限制或使用 Release 驱动可完成。此项单独跟踪，未修改用户环境的栈设置。

## 2026-12-16 · v87 · 非逃逸闭包和捕获绑定

以 v86-r2 为基线，验证同步局部闭包环境和共享捕获变量的栈存储。保留逃逸闭包、跨调用存活及循环语义。

- [闭包存储分析](../compiler/closure_storage.xts)逆序遍历带捕获的模块。环境和共享绑定独立判断，支持未被捕获的不可变别名和多层括号。单个栈环境最多 32 个指针。保存、返回和作为实参传递的闭包继续使用入口分配区，取过地址的捕获变量保留稳定存储。
- 以 v86-r2 和固定 `seed-v3-switch` 引导 v87-r1，171 项输入一致，四份编译器 SHA-256 均为 `3149636d53682cd1106068d88ec7c1c20859245ad41b4af55ff46c0cd867e6d1`。完整门禁 77/77，耗时 343.036 秒。编辑器 88/88、Rust 135/135。两代各检查 79 个示例，仅拒绝预设的 `bounds.xts`。Windows 覆盖源码检查和 16 份 x64 COFF 交叉编译完成，原生复验待完成。
- [专项](../bootstrap/verify_local_closure.py)与 prof 双代 ASan/UBSan 通过。共享变量的读取闭包经历 3 次 GC 后仍读出 42，四组整包及分模块结果一致。50 万轮局部调用的托管对象分配 100 万次 → 0 次，峰值 RSS 中位数 11.45 → 1.64 MiB。函数返回闭包的对照保留 100 万次分配。同一份 v87 编译器驱动源码预热后交替执行 11 组，无缓存生成 C 的中位耗时为 206.436 → 212.549 ms。计入进程启动和写文件，不包含 Clang 编译和链接。stage2 编译器大小为 1,262,600 → 1,279,480 字节。
- 全局编译器和 VS Code 扩展 0.1.73 已安装。隔离宿主 1.150.0 验证 `: () => usize` 提示和 `localRead` 跳转，进程正常退出。仓库外热命中全部 2 个模块，关闭统计后 stderr 为空。复制 16,777,475 字节并核对哈希。与 v86 对照，两个原文件的 58 条缩进告警未增加，新模块和示例格式及 lint 通过。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v87.json)

## 2026-12-16 · v88 · 回调借用和最后使用点

从 v87-r1 推进同步回调按参数借用、最后使用点和多版本 CPU / 内存对照。

- [回调分析](../compiler/closure_storage.xts)对同步 XTS 实现逐参数传播不保留证明。支持跨模块、不可变别名和静态泛型，最多八轮。未知调用、返回和捕获保留原路径。[释放计划](../compiler/last_use.xts)对已有局部所有权的 Buffer 和读取块选择最后一条使用语句，保留提前退出及挂起恢复后的安全清理。
- r1 真实宿主发现模块函数结果缺少字段补全。r2 按模块源码中唯一导出的同步函数查找返回记录，验证 `bytes.slice`、`bytes.from`、`std.bytes.from` 和别名。重建后 174 项输入一致，四份编译器 SHA-256 为 `bbb16ae4ede83af731cbb523f11cab25382269622e04177952e445c4c215b9bc`。
- [验收](../bootstrap/results/2026-12-16-macos-arm64-v88.json)完整门禁 78/78，383.548 秒，Rust 135/135，编辑器 89/89，回调、局部闭包、Buffer 返回与文件读取存储四套专项双代 ASan/UBSan 通过。两代各检查 81 个示例，仅预设的 bounds.xts 被拒绝。新增模块和示例格式与 lint 通过，三个已有文件的 65 条缩进告警没有新增。Windows 18 份 COFF，待原生复验。
- 全局 v88-r2 与扩展 0.1.74 已安装。真实宿主 1.150.0 验证 `readTwice` 跳转和 `length: usize`，宿主退出 0，随后只停止仍等待的隔离 CLI，退出 143。仓库外增量热构建命中 2 个模块，关闭统计无 stderr，文件复制 16,777,475 字节后哈希一致。
- [四版负载对照](../docs/performance-v88.md)用普通 Release 测进程 CPU、峰值 RSS 和耗时，另开计数器复核。相对 v82，16 项中 11 项 CPU 中位数降低。跨函数回调 v87 → v88 从 7.42 降到 2.61 ms。顺序读取的堆存量改善，进程峰值基本不变。纯计算、HTTP、检查与热构建的 CPU 仍需要跟踪。未提交或推送，独立复核待反馈。

## 2026-12-16 · v89 · 同步回调和返回包装的所有权

从 v88-r2 推进返回值的跨函数存储转移，使用 HTTP 验证，不引入请求分配区。

- 已实现具名函数值适配、带捕获及无捕获箭头的可选结果参数。包装函数由唯一返回语句和输入引用证明转发，允许源字段与目的字段顺序不同。XTS 源码、公开 C ABI 和运行库保持不变。
- r1 对多层括号内的回调读取了缺少结果类型的内层调用节点，造成 C 参数数量不匹配。r2 按被调用函数的签名发射，在静态泛型、字符串和记录回调中复验。额外检查了函数记录字段、补充平面字符、保存返回记录的闭包、可空转换和无动态分配的普通回调。
- r2 正向及固定 seed 恢复路径的 176 项输入一致，四份 stage2/stage3 SHA-256 为 `f366b637cf49660e5ad146236710731b194792f2c0bb4e8ab545fc3c8f53b3fc`。两代各核对 82 个示例，只有预期的 `bounds.xts` 拒绝。回调返回、回调借用、记录及字符串返回四个专项均通过两代 ASan 和 UBSan。另用普通 Release 检查保存的 HTTP 正文在 4 次 GC 后仍可读，用内存检查工具单独检查同一场景。
- VS Code 0.1.75 在 1.150.0 的隔离宿主中验证 `wrapResult` 定义与 `body: string` 补全，宿主正常退出。Node 90/90，Rust 135/135、fmt 和 clippy 通过。Windows 驱动与 18 个示例通过 x64 COFF 交叉编译，未在 Windows 上运行。

- 完整门禁 79/79，362.99 秒。已安装 v89-r2 与扩展 0.1.75，核对全局编译器及包内源码哈希，校验 VSIX 内容及实际安装文件。仓库外 `callback-return.xts` 输出 5388890，冷编 2 个模块，热构建命中 2 个，关闭统计后无额外输出。复制 16,777,475 字节校验一致。
- [实测](../bootstrap/results/2026-12-16-macos-arm64-v89.json)中 50 万轮回调的进程 CPU 中位数 9.56 → 7.98 ms，峰值 RSS 15.44 → 1.63 MiB。动态 HTTP 每轮 8,193 次校验的峰值 RSS 7.20 → 1.78 MiB，服务端 CPU 245.57 → 237.04 ms，样本范围重叠。长正文仍有分配，释放提早。生成相同编译器 C 源码的中位数约 212.70 → 210.61 ms。独立复核待反馈，本轮未提交或推送。

## 2026-12-16 · v90 · 异步任务和跨挂起点存储

以 v89-r2 为基线，检查工作池任务结果的最后等待点，以及协程帧内固定字节数组的存储复用。重点验证循环、多个同时存活的缓冲区、工作线程迁移和 I/O 失败。

v90-r1 已完成并在 macOS arm64 全局安装。[编译器](../compiler/async_storage.xts)在挂起点分析之后收紧标量和同类型固定字节数组的存储区间。循环条件、增量、回边上的引用延至循环结束。复用字段仍按原声明初始化，挂起期间的传输保留缓冲区。最后一次等待复制结果后，按整个语句放弃调用方的任务引用。正常和提前退出保留幂等清理，调度器仍会完成未等待的任务。运行库 ABI 与语言语法保持不变。

- v89-r2 与固定 seed 的 178 项输入一致，四份编译器 SHA-256 为 `d4b122250981ff59f460e02c1ea415e02575ff68a6dda3694ee5851544efa64a`。完整门禁 80/80，368.74 秒。两代各检查 83 例，只有预设的 `bounds.xts` 越界反例被拒绝。异步生命周期、任务 I/O、回调借用、局部存储均通过两代 ASan 和 UBSan。Rust 135/135，fmt 和 Clippy 通过。`codegen.xts` 原有 50 条格式告警仍在，本轮没有增加。
- 编辑器 91/91，无跳过。VSIX 0.1.76 内 10 项文件逐一核对。隔离 VS Code 1.150.0 宿主显示 `Task<u8>`、`u8`、`u8` 并以 0 退出。只对仍等待的本轮隔离 CLI 发送 TERM，启动器退出码 143。全局安装后仓库外运行输出 42，冷编译 4 模块，热命中 4 模块。关闭指标后无额外输出，复制 16,777,475 字节哈希相同，未遗留打开的文件或套接字。Windows 仅完成覆盖源码检查、驱动及 19 个示例的 x64 COFF 交叉编译。
- [实测](../docs/adr/0009-static-ownership-and-string-returns.md#v90-实测)显示，96 个任务逐个等待时单独计数进程存活帧峰值从 96 降至 1。全部提交后再等待保留 96 帧。每帧从 131,192 降至 65,656 字节。无缓存生成 C 的中位数从 223.41 降至 213.65 ms。编译器增加 80 字节。独立复核已发出，待反馈。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v90.json)

## 2026-12-16 · v91 · 静态分配说明

从 v90-r1 开始实现 `--explain-alloc`，与代码生成共用存储决策，区分静态事实和运行时统计。

v91-r3 已完成全局安装。静态报告通过 C 发射路径记录结果存储、闭包、对象、集合、异步任务、文件缓冲和未知调用。文本与 JSON 共享位置和释放说明。只在显式请求时收集。VS Code 增加手动命令，保存流程不变。

- 最初在泛型 HTTP 管道发现崩溃。类型上下文清理时已释放实例节点，报告却还需要源码位置。r2 改为在释放前解析并回归泛型调用。r3 补齐查询输出错误及格式清理。旧候选没有晋升。
- 两条引导路径使用相同的 180 个输入，四份编译器 SHA-256 为 `749dc398b288ace64974d8d4020f7e7d385f6cf097f0b4aa99decd901526d0a2`。完整门禁 81/81，322.785 秒。Rust 135/135，fmt 和 Clippy 通过。XTS 格式与 lint 未新增差异，codegen 和 driver 原有的 50、8 条告警仍在。
- 使用同一标准库对 84 例及编译器入口比较 C 和诊断。有效输入 84 份 C 逐字节一致，越界反例被拒绝。两代及 ASan/UBSan 编译器的分配查询返回相同。平台验证仅含 macOS arm64 原生、Windows 覆盖源码检查和 21 个 x64 COFF 目标。
- VSIX 0.1.77 的 10 个文件逐一核对。编辑器 93/93，VS Code 1.150.0 真实隔离宿主验证新命令后正常退出。关闭测试窗口后仅终止仍等待的 CLI，启动器退出码 143。全局安装后仓库外示例输出 7，累计托管分配 14 字节，热构建全部命中。16,777,475 字节文件复制后哈希一致。
- 交替测 11 对无缓存 C 生成，v90 到 v91 中位数 193.43 → 197.39 ms，不含 Clang 和链接。编译器 1,297,912 → 1,325,656 字节。单独测报告查询，短示例 6.32 ms，编译器入口 188.84 ms。只读字符串函数的传参仍有可优化空间。见[对照](../docs/adr/0009-static-ownership-and-string-returns.md#从报告定位局部优化失效)及[验收](../bootstrap/results/2026-12-16-macos-arm64-v91.json)。独立复核待反馈。

## 2026-12-16 · v92 · 跨函数字符串借用

从 v91-r3 验证 measure(text) 的按形参借用、跨模块失效和逃逸边界。

### v92-r1 交付与验收

- [借用分析](../compiler/text_borrow.xts)逆序跟踪 `.length`、不可变别名、同步直接调用和活动泛型实例。最多 8 轮。调用点单独判断其他用途，未证明安全时保留原寿命。分配报告新增 `string-borrow`。无语法或 ABI 变更。
- [示例](../examples/string-borrow.xts)运行 5 万次仍输出 `488890`，累计托管分配 977,780 → 0 字节。直接读取长度仍为 0。长结果按实际码元数动态申请。将 [measure(text)](../examples/string-borrow.xts) 放大到 100 万次，v91 → v92 的 CPU 时间中位数为 12.84 → 8.37 ms，进程总耗时 16.51 → 14.51 ms，峰值 RSS 为 29.50 → 1.66 MiB。独立运行时统计显示累计托管分配为 21,777,780 → 0 字节。在 macOS arm64 上使用 Release 程序，预热一对后交替运行 9 对，包含启动和退出。计时关闭统计，另行使用 `--metrics` 测分配量。只代表这组短字符串。
- 相同源码交替测量 11 对无缓存 C 生成，含进程启动和写出，不含 Clang 和链接，中位数 222.00 → 215.72 ms。编译器体积 1,325,656 → 1,342,504 字节。固定相同输入比较新旧 C 输出，已有的 84 份有效输入不变，新增借用示例的 C 有变化，越界负例仍被拒绝。两代及 ASan/UBSan 编译器对 85 个例子与编译器入口的报告或诊断一致。
- 双路径 182 项输入一致，四份编译器 SHA-256 为 `6bedcd25ed21f11730ce29c3fdf55a4ef4da4f32ed8d8ebb351520f1ffae20cf`。完整门禁 82/82，388.152 秒。字符串借用、字符串返回、记录返回与回调返回在两代通过 ASan/UBSan。Rust 135/135，fmt 和 Clippy 通过。Windows 覆盖源码检查与 22 项 COFF 交叉编译通过，未做原生验证。
- VSIX 0.1.78 的 10 个文件逐一核对，94 项测试全绿。VS Code 1.150.0 隔离宿主验证分配说明，宿主与启动器均返回 0。编译器与扩展已全局安装，仓库外冷热构建、关闭指标输出和 16,777,475 字节复制校验通过。已请求独立复核，尚未收到反馈。[基线](../bootstrap/results/2026-12-16-macos-arm64-v92.json)

## 2026-12-16 · v93 · 静态无追踪 GC 检查

以 v92-r1 为基线，确认可达调用、返回目标、未知调用及编译缓存中的无 GC 约束。

### 2026-12-16 · v93-r2 验收与安装

- 已将上一批提交 `191e0db` 推送至 GitHub `origin/main`，并核对远端指向。本批 v93 留在工作区。
- [入口可达性分析](../compiler/no_gc.xts)按发射时选定的直接目标和实际存储决策建图。支持 `--no-gc` 检查、运行、整程序与分模块构建。拒绝未知调用或可能需要托管存储的操作，附有源码位置的最短调用链。通过时不发射追踪回收器。手动编辑器检查沿调用链定位。
- r1 通过 83 项后只调整三个新增表达式的缩进。r2 无新增格式或 lint 问题。从 v92-r1 和固定 seed 重建的 184 项源码摘要以 `5b41895c75b9` 开头，四份编译器摘要均以 `623a07486715` 开头。r2 完整门禁 83/83，耗时 426.44 秒。核对本机源码、套件脚本、验收脚本与四组产物。
- 双代 [专项](../bootstrap/verify_no_gc.py) 的 ASan 与 UBSan 均通过。两代及插桩构建对 87 份输入给出一致的检查输出。额外验证了 193 层调用、短路径优先、常量假分支和未引用函数。普通模式的 86 份有效 C 输出与 v92 一致。
- 26 个程序通过检查且受检 C 中无追踪回收入口。实际对比普通与受检程序的标准输出和退出状态，24 个正常结束的程序均无回收、最终堆用量为 0。两个运行时陷阱按预期触发。局部集合累计分配 65,444,000 字节。无动态分配需单独判定。
- 在 macOS arm64 上，普通和受检 [定时器示例](../examples/no-gc.xts) 均输出 `7890`。两份 Release 可执行文件分别为 52,104 和 51,640 字节，未启用运行时统计，未额外去符号。预热一次后交替测 21 对 `--check --json`，耗时中位数分别为 7.19 和 7.85 ms，含启动进程与读取结果。检查耗时与导入图及发射范围有关。 同一份驱动源码交替测 11 对普通模式无缓存 C 发射，v92 和 v93 的中位数分别为 192.70 和 195.85 ms，不含 Clang 和链接。
- Rust 135/135，fmt 和 Clippy 通过。Windows 覆盖源码检查与 23 项 COFF 交叉编译通过，其中五个示例使用受检模式，未做 Windows 原生运行。扩展 0.1.79 通过 96 项测试，真实 VS Code 1.150.0 宿主验证违规诊断、调用点和普通检查清理。已安装编译器和扩展，仓库外冷热增量构建、诊断、缓存切换和 16,777,475 字节复制校验通过。独立复核待反馈。[基线](../bootstrap/results/2026-12-16-macos-arm64-v93.json)

## 2026-12-18 · v94 · `--no-alloc`

以 v93-r2 为基线，复用入口可达图和 C 发射时的存储决策，增加更严格的无动态分配检查。

### v94-r1 交付与验收

- [入口可达性与分配检查](../compiler/no_gc.xts)在原有图上增加严格模式：`conditional`、`dynamic` 和 `unknown` 实际分配位置在 `--no-alloc` 下拒绝，诊断代码为 `no_alloc_violation`，消息以 `--no-alloc:` 开头，沿用最短调用链。`--no-gc` 的确定性释放语义保持不变。内部原生无分配契约覆盖标量数学、时钟/休眠、字符串查询和整数解析、向调用方缓冲区写入 UTF-8、`bytes.at` 和 `prof` 计数；用户原生和间接调用仍需证明。
- [分配报告](../compiler/allocation_report.xts)、驱动和 Windows 覆盖层加入严格模式。整程序、`run`、`--emit=c`、`--check [--json]` 均支持 `--no-alloc`，普通/`--no-gc`/`--no-alloc` 的 C/ABI 和分模块缓存键分离。检查失败不覆盖已有产物或写入成功缓存。Windows 严格入口通过 `XTS_NO_ALLOC` 跳过需要分配的 UTF-8 参数转换，只执行无分配的入口准备。
- [无动态分配示例](../examples/no-alloc.xts)覆盖固定数组、标量记录、递归、纯数学、字符串查询、时钟、`prof` 计数和无分配休眠。Release 运行输出 `xts`、`10`、`9`、`3`、`9`、`true`、`1`、`true`、`true`、`true`、`true`、`0`，`--metrics` 的 `allocatedBytes`、`heapUsed`、`objectAllocations` 和 GC 计数均为 0。两代及 ASan/UBSan 编译器均通过 [专项](../bootstrap/verify_no_alloc.py)，覆盖字符串拼接、JSON、Map、任务、定时器、文件/网络、未知原生和间接调用拒绝，以及三种模式缓存隔离和旧产物保护。
- 双路径 185 项源码摘要为 `b1cd6e39c3775c687cd6aa9d78590249382ea56a450e0f7802c32dd9b7bfba91`，四份编译器 SHA-256 为 `5ddbe2459936089d152559752e718a908de3d131b8cb9291bc08f2acbfa3c9ef`。从 v93-r2 和固定 `seed-v3-switch` 重建均成功。完整门禁 84/84，耗时 433.409 秒。Rust 135/135，fmt 和 Clippy 通过；普通模式的已有 C 输出未改变。
- 61 对交替检查 `examples/no-alloc.xts` 的 `--check --json` 中位数：普通 10.919 ms、`--no-gc` 13.395 ms、`--no-alloc` 13.493 ms，包含进程启动与 JSON 输出；Release 体积三者为 51,304 字节。`async-lifetime.xts` 普通与 `--no-gc` 体积为 53,192 和 36,376 字节。
- 扩展 0.1.80 通过 98 项 Node 测试，并在 VS Code 1.151.0 真实隔离宿主中验证 `XTS: Check No Alloc`、`no_alloc_violation` 调用链和普通检查清除旧诊断；VSIX 10 个文件逐字节核对。已全局安装 v94-r1 和扩展 0.1.80，仓库外冷热增量构建、模式切换、无分配统计和 16,777,475 字节复制校验通过。Windows 覆盖层 `--check` 成功，驱动及 22 个示例完成 23 个 x64 COFF 目标交叉编译；未做 Windows 原生运行。独立复核待反馈。见[验收记录](../bootstrap/results/2026-12-18-macos-arm64-v94.json)。

## 2026-12-18 · v95 · 有界无分配证明

### v95-r1 交付与验收

- 新增 [bounded_storage.xts](../compiler/bounded_storage.xts)：对不可变局部字符串模板/拼接计算 UTF-16 上界（数字、整数和布尔文本按 32 个码元上限），对固定 `Array<u8, N>`（N <= 128）、`bytes.fromUtf8`（UTF-8 <= 128 字节）、有界 `bytes.slice` 和 `bytes.concat` 计算 Buffer 上界；沿不可变别名和直接有界同步函数返回值传播。只有当前调用点确实传入局部 `xts_local_string` 时才放宽 `--no-alloc`，超过上界、未知参数、可变绑定、捕获逃逸、`bytes.toUtf8`、`strings.substring`/`trim`、动态集合、JSON、任务、定时器、文件和网络仍拒绝。普通构建、`--no-gc` 和 `--explain-alloc` 报告保持不变。
- [no-alloc-bounded.xts](../examples/no-alloc-bounded.xts) 覆盖字符串模板、数字格式化、函数返回、Buffer 固定数组构造、`fromUtf8`、`slice` 和 `concat`，输出 `xitem-7`、`2`、`5`、`4`，`--no-alloc --metrics` 的 `allocatedBytes`、`heapUsed`、`objectAllocations` 和 GC 次数均为 0。`verify_no_alloc.py` 覆盖 64 码元/128 字节边界、局部别名、函数返回、超限/未知参数反例和三种缓存隔离；两代及 ASan/UBSan 通过。另将 `string-borrow.xts`、`local-storage.xts` 的局部有界路径纳入正例。
- 双路径 187 项源码摘要为 `bf6e64795331fa5cbcf19fce93a5451c82dc35072c0ac39dec99472b696ca192`，四份编译器 SHA-256 为 `6b2d588c4fb34d3e0433c49e626dbfe31143a3e36706970c8c4ae8776da5fbb6`。完整门禁 84/84，耗时 449.648 秒。Rust 135/135，fmt 和 Clippy 通过。89 份普通模式 C 输出和 `--explain-alloc` 输出与 v94-r1 逐字节一致。
- 61 对交替 `examples/no-alloc-bounded.xts` 的 `--check --json` 中位数：普通 9.456 ms、`--no-gc` 11.947 ms、`--no-alloc` 11.685 ms，包含进程启动和 JSON 输出；Release 体积三者均为 50,792 字节。
- 扩展 0.1.81 通过 98 项 Node 测试，VS Code 1.151.0 真实隔离宿主验证 `no_alloc_violation` 与普通检查清理。已全局安装 v95-r1 和 0.1.81；仓库外验证有界示例零分配、冷热增量构建、模式切换和 16,777,475 字节复制。Windows 覆盖层 `--check` 成功，驱动及 23 个示例完成 24 个 x64 COFF 目标交叉编译，未做 Windows 原生运行。独立复核待反馈。[验收记录](../bootstrap/results/2026-12-18-macos-arm64-v95.json)
2026-12-29 · work-2 · 从 work-3-v96-init-r2 引导 v97，推进有界 substring、trim 系列和 bytes.toUtf8 的显式目标与严格验收。

## 2026-12-29 · v97-r2 有界文本与 UTF-8 解码

从 work-3 的 v96-init-r2 继续。主机工具链已升级，保留固定种子与原始锁，补充 Clang 23.1.8 的完整指纹和篡改拒绝测试。先重放 v96 的 188 个原始输入，再与固定种子独立生成 v97。r1 复核发现替换标准库能绕过输出初值和输入转发证明，r2 修复并加入两项替换及还原测试。严格路径只为有界且未逃逸的调用提供内联槽。普通模式 88 份 C 产物及 89 份分配报告和 v96 一致。

双路径四份编译器一致，全量 85/85，Rust 139 项、扩展 99 项及真实宿主通过。安装 v97-r2、0.1.82 后在仓库外验证冷热缓存、显式目标、16,777,475 字节复制和关闭指标。临时调试交叉发射器在默认栈上处理驱动时溢出，32 MiB 栈下与 Release 发射结果一致。24 个 Windows x64 COFF 文件通过，未做原生运行。详见[结果](../bootstrap/results/2026-12-29-macos-arm64-v97.json)。

2026-12-29 · v98 从 v97-r2 继续。验证同步裁剪、跨函数转移与局部解码。v97 中 10 万次 68 码元的 trim 返回在程序末尾仍持有 13,600,000 字节，--no-gc 拒绝原生调用。

## 2026-12-29 · v98-r1 同步动态文本的所有权

普通构建与 --no-gc 使用经过验证的裁剪和解码写入目标。独立复核覆盖局部别名、循环、闭包和替换标准库，未发现新的提前释放或误放行。直接跨 await 存活的字符串与解码联合仍受限制。90 个输入的两代严格检查和分配报告一致，相对上代 --no-alloc 通过情况不变，--no-gc 新增放行两个示例。

双路自举、85 项验收、139 项 Rust、100 项编辑器测试、VS Code 隔离宿主和仓库外安装复验通过。全局版本 v98-r1 与 0.1.83。Windows x64 交叉编译 25 个目标，未做原生测试。长文本 10 万轮退出前存活从 13,600,000 降到 0 字节，短文本累计分配从 800,000 降到 0 字节。[完整数据](../bootstrap/results/2026-12-29-macos-arm64-v98.json)

2026-12-29 · v99 从 v98-r1 继续。借用原始 Header/Query 字节，限定同步回调。只把已证明的局部目标放入同步请求区，长期值和跨挂起点的数据保持原寿命。

## 2026-12-29 · v99-r1 请求区与 HTTP 字段视图交付

同步 `headerView` 和 `queryView` 借用原始字节。编译器把已证明不逃逸的局部文本和 Buffer 放入 4 KiB 请求区，编码完成即释放。独立复核未发现阻塞项。插桩依赖标准库函数名和发射分支，后续保留请求区分配量回归。静态严格模式仍拒绝间接回调。

两代编译器、整程序及增量 HTTP 管道共 32 次满区请求均正确，额外 512 字节回退分配后释放。两代字段、视图和请求区整程序执行及严格模式专项通过 ASan、UBSan。带 sanitizer 的编译器包装器不能复用分模块链接计划，分模块使用原生 Clang 单独验证。90 个旧输入的严格模式状态和分配说明站点数不变。

双路自举一致，85/85 完整门禁，Rust 139 项，Node 100 项，隔离宿主默认配置与关闭常驻检查的复测均通过。首次禁用常驻检查时读取提示早于保存检查结束，后续测试应等待同一版本的提示。已安装 v99-r1、0.1.84，仓库外 8 个模块冷热缓存命中如预期。Windows 仅 27 项交叉编译。[实测和安装记录](../bootstrap/results/2026-12-29-macos-arm64-v99.json)

2026-12-29 · work-2 · 补齐 v100–v107 效果、流式 HTTP 和数据布局排期。G0 与语言主线并行，先验证 FP32 和 CPU 参考，Metal 原型后再做 XTS 自主算子、推理和训练。当前 xcrun 找不到 metal，尚未运行 GPU 测试。[计算路线图](../docs/roadmap.md#compute-roadmap)

2026-12-29 · work-2 · [轻量 FaaS](../docs/roadmap.md#faas-lite) 恢复设计。F0 与 v100 并行，明确调用身份、挂起恢复、一次终态和资源收尾。共享池密度与不互信代码分开验收。本轮仅更新设计与排期。

2026-12-29 · work-2 · 启动 v100。同步 nogc fn、回调效果约束、普通模式校验与检查服务一致性。F0 等待设计评审，本轮不实现。

## 2026-12-29 · v100-r1 同步 nogc 契约交付

普通检查、常驻服务和各构建模式验证显式声明与上下文箭头。静态泛型按实例验证。普通模式保留收集器，严格零分配检查不放行仅有 nogc 的间接调用。独立复核发现具名函数和局部别名的重载排名差异，已修复并测试。分模块泛型符号纳入效果，避免两个特化实例同名导致回退。

v99 与固定种子双路径自举，191 项输入一致，86/86 完整验收耗时 433.497 秒，Rust 139 项，Node 102 项。主机 VS Code 隔离宿主、安装和仓库外冷/热验证通过。两代三组专项通过 ASan、UBSan。Windows x64 仅交叉编译 28 个目标。自动推导与函数级效果缓存留给 v101。F0 待设计评审。[验收数据](../bootstrap/results/2026-12-29-macos-arm64-v100.json)

## 2026-12-29 · v101-r1 效果推导与增量检查

从 v100-r1 引导。按需验证同步函数和不可变别名，复用跨模块效果摘要，覆盖递归、实例化与撤销证明。F0 等待评审。

已全局安装 v101-r1 和扩展 0.1.86。推导仅在确定的回调上下文或已知目标的间接调用上生效。试探重载不建立证明义务，普通函数保留原签名。调用方未提供结果目标时可能依赖托管存储的实现拒绝提供保证。检查服务只为存储无关的标量函数复用有序直接调用边，每次重建检查根和跨模块可达性。独立复核覆盖重载、别名、递归和依赖变化，按建议显式排除了需要结果目标的函数。

双路径四份编译器一致。完整门禁 87/87，454.992 秒。两代四组专项 ASan、UBSan 通过，Rust 139 项，Node 103 项，VS Code 1.151.1 隔离宿主和仓库外安装验证通过。662 次编辑对照含 120 次效果违规，复用 1320 个摘要、91 次完整响应。两模块编辑合成样例各 205 对中位数，8 个辅助函数从 4.32 到 4.33 毫秒，500 个辅助函数从 16.18 到 15.87 毫秒。Windows 只完成 x64 交叉编译。F0 等待独立设计评审，下一项建议 v102 HTTP 借用接口。[记录](../bootstrap/results/2026-12-29-macos-arm64-v101.json)

## 2026-12-29 · v102-r2 HTTP 借用与字段整数（已验收并安装）

基于 v101-r1，保留普通回调，在严格检查中验证同步访问器的借用回调。扩展路径参数视图及 Header、Query、路径整数解析。F0 待评审。

- 兼容普通回调签名，按同步借用和每条直接调用边证明执行效果。独立复核发现形参经 `const` 别名后误拒，r2 补齐带括号的直接调用与转发。157 组探针符合预期，88 次常驻检查与单次 JSON 一致，复用 267 份摘要。原有 `borrowed-callback.xts` 由拒绝转为通过，编辑器反例改用可变别名，仍断言三层调用链。按更新的脚本重新启动完整验收。
- `http.paramView` 保留末段转义，`headerInt`、`queryInt`、`paramInt` 直接返回 `Result<i32, u8>`。真实路由、错误码、重复字段和借用逃逸已验收。附加对照 7,010 组输入，每代各 21,030 次解析结果与参考相同。完整示例通过 `--no-gc`，纯数字访问版本通过 `--no-alloc`。
- v101-r1 与固定种子双路径 194 项输入一致，四份编译器 `df8d5e735d5d…`。88/88（402.386 秒），Rust 139/139，Node 104/104，五项双代 ASan、UBSan。已全局安装编译器及扩展 0.1.87，真实隔离宿主通过。仓库外冷热复验输出 42、7、-3，热缓存 `xtsc: module objects: 8 hit, 0 compiled`。Windows 仅交叉编译 31 个对象。
- 同一台 macOS arm64 主机、同一候选 stage2、相同的请求头和输入，使用 `--release --metrics --no-cache` 构建两份程序。每份预热一次，随后交替运行 9 轮，每个进程对两个 Query 键各读取 10 万次，校验和均为 8,500,000。先取文本再调用 `strings.parseInt` 的累计分配为 800,000 字节，使用 `http.queryInt` 为 0 字节。进程 CPU 时间中位数从 37.160 ms 降至 22.094 ms，减少 40.5%。计时包括进程启动和退出，不含编译和网络 I/O，不能据此推算服务吞吐。
- [数据](../bootstrap/results/2026-12-29-macos-arm64-v102.json)。本轮未提交或推送。下一步 v103 流式请求体，F0 待设计评审。

## 2026-12-29 · v103-r1 流式 HTTP 请求体（已安装）

基于 v102-r2，沿用单一连接读循环与 HTTP/1.1 分帧规则。新增按请求创建的同步分块消费者、受读预算约束的异步暂停和提前响应，验证定长与 chunked、连接复用和异常收尾。保留现有缓冲接口。

- `http.serveStream` 按解码后字节数限制请求，`start / data / end / abort` 由每请求独立的消费者同步处理。网络读缓冲最多借用 512 字节。暂停会阻止新读和已缓冲数据的交付，仍受两秒总预算限制。提前响应会终止复用。响应仍缓冲至多 16 KiB。
- v102-r2 和 `seed-v3-switch` 引导，195 项冻结输入一致。源码摘要 `c44769dce5ac`，只改变 `stdlib/http.xts` 和示例。四份编译器与 v102 的 SHA-256 一致，前缀 `df8d5e735d5d`。全量门禁 89/89，375.313 秒。Rust 139 项，编辑器 105 项。两代流式专项均通过整程序、增量及 ASan/UBSan，原字段专项通过。
- 独立复核覆盖交错请求、每连接 16 请求上限、8 MiB 两种传输和超限、断连、暂停以及旧接口上限。暂停中的断连可能到下一次 I/O 才被感知。请求头超出 4096 字节时，收到 431 后可能出现 TCP reset，v102 也可复现。
- 两代、两种传输、四种正文大小的 Release 接收对照共 16 次。`start` 到 `end` 响应生成前托管分配增量均为 0，采样时进程峰值 RSS 1.47–1.50 MiB。未计消费者创建和响应编码。整个示例没有通过 `--no-gc` 或 `--no-alloc`。
- VS Code 1.151.1 隔离宿主通过签名和跳转验收。全局安装 v103-r1 与 0.1.88，复核 195 个源文件及扩展内容。仓库外增量构建首次编译 8 个模块，第二次全部命中，均完成 32,774 字节两种上传和复用。Windows x64 交叉编译 32 个 COFF 对象，Windows 和 Linux 本轮未原生执行。
- [原始测量与验收](../bootstrap/results/2026-12-29-macos-arm64-v103.json) · [使用示例](../examples/http-stream-server.xts)。本轮未提交、推送或发布扩展市场。下一步按路线图评估 `Set<u8>` 位图。F0 仍待设计评审。

## 2026-12-29 · v104-r1 `Set<u8>` 位图特化（已安装）

以 v103-r1 为固定对照。在相同 Release 源码下比较密集、稀疏、删除重插、短命小集合和有序遍历，同时核对别名、全键域、遍历中修改、作用域分配和增量缓存。依据实测收益与退化决定采用范围。

- 采纳无遍历的字节集合特化。`Set<u8>.forEach` 使同一程序的字节集合全部回到有序哈希布局，遍历其他类型不影响字节集合。普通 Release 下空对象由 40 增至 48 字节，首个非空键不必再分配 36 字节桶。
- 交替 12 轮，8 组特化共 96 对测量均胜出。查询快 1.69–9.71 倍，删除重插快 12.29 倍，1 KiB 分块去重快 5.33 倍。有序对照生成 C 相同。50 万轮逃逸与别名压力测试和 Python 参考结果相同，累计分配 46,002,096 → 24,000,048 字节，单轮 GC 次数 16 → 5，仍各分配 500,001 个对象。
- v103-r1 与 `seed-v3-switch` 引导，196 项源码一致，四份编译器摘要 `d099bc743ad3`。首轮唯一失败为局部清理数量旧断言，改为按对象核对，保留 v103 的四个清理，验证 v104 仅位图省去清理。专项已在两版通过。候选双代字节集合和局部存储专项均通过 ASan、UBSan。
- 重新全量验收 90/90，496.448 秒。Rust 139 项，编辑器 105 项，VS Code 1.151.1 独立宿主验证现有 0.1.88 的严格检查。仓库外全局示例冷构建 `module objects: 0 hit, 3 compiled`，热构建 `module objects: 3 hit, 0 compiled`，均输出 5 且无动态分配。94 份原有有效输入生成 C 不变，越界反例一致。Windows x64 仅交叉编译 33 个 COFF 对象，本轮未原生执行 Windows 或 Linux。
- [基准](../bench/set_u8.py) · [验收记录](../bootstrap/results/2026-12-29-macos-arm64-v104.json)。已请求协作复核，本轮未提交或推送。v105 先评估显式密集容器，F0 仍待评审。

## 2026-12-29 · v105 DenseMap 与 SparseSet 原型评估完成

- 在 [Python 驱动](../bench/dense_collections.py)与 [C 原型](../bench/dense_collections.c)中对照 v104-r1 的 u32 哈希表、DenseMap、SparseSet 和有界位图。初轮发现保序游标无法单独衡量紧密数组收益，增加紧凑哈希桶扫描、等内存点与跨扩容线的对照后重跑。最终在 Apple M1 Pro 上执行 14 组输入，95 个有效组合各 12 轮交错 Release 计时，1,140 份样本与 Python 结果一致。ASan、UBSan 校验和及后备存储计数均通过，三种有界原型在申请内存前均拒绝完整 32 位键域，实验键域上限为 2²²。
- 16,384 个键、50% 密度，DenseMap 与 SparseSet 半命中查询快 4.43 和 5.82 倍，删除重插快 27.73 和 23.21 倍。SparseSet 相对无序扫描快 3.17 倍，保序游标对照为 47.08 倍，二者不能混用。扫描轮数增至四倍时 SparseSet 总时间增至 3.98 倍。
- [取舍与数据](../docs/adr/0005-collections.md#v105-有界整数容器实验) · [复现](../bootstrap/README.md#v105-有界整数容器实验)。全局编译器与基线包的 SHA-256 同为 `d099bc743ad3` 开头。当前只做实验，不改编译器、标准库或编辑器，未重新安装、提交或推送。已请求独立复核。
