# work-8 XTS fmt/lint 自举移植

**状态** 已完成并集成 · 2026-11-30

**目标** 把 Rust seed 已有的 `xtsc fmt` 与 `xtsc lint` 接入 XTS 自举驱动，让 stage2/stage3 使用同一套命令行、格式化和诊断协议。完成后 VS Code 可以指向自举编译器使用格式化与 lint。

## 最终结果

- `compiler/driver.xts` 在解析普通构建参数前分派 `fmt` 和 `lint`，并在 usage 中登记两个子命令。
- `compiler/format.xts` 提供格式化、lint、stdin、原子替换、权限保留、受保护文本和稳定诊断代码。
- `compiler/parser.xts` 导出 `printSyntaxMessage`，格式化命令复用解析器的语法诊断。
- `compiler/format_cli.xts` 是开发期独立入口，主驱动接入后已删除。
- 最终集成快照为 `work-1-interface-replay`，当前工作区的 `compiler/format.xts`、`compiler/parser.xts` 和 `compiler/driver.xts` 与包内源码逐字节一致。

## 集成路径

| 快照 | 作用 | 关键摘要 |
| --- | --- | --- |
| `work-8-format-v3` | 格式工具首次双路径候选 | 源码树 `2402ec39…e380`，stage2/stage3 `e57e2b02…17b0` |
| `work-1-integer-format` | 纳入整数词法快路径和格式修复 | 源码树 `7de19884…4bd3`，stage2/stage3 `de71c97b…a841a3` |
| `work-1-interface-replay` | 当前集成基线，保留 fmt/lint | 源码树 `e1df084e…d93b`，stage2/stage3 `b6c884fd…6cc` |

v3 复核发现同一文件叠加行级告警、CRLF 和缺失末尾换行时，lint 组合告警可能超过已分配容量。修复后，同行缩进和尾随空白分别报告，文件级告警最多两项，末尾裸 CR 不计入诊断列范围。正式回归 `bootstrap/verify_format.py` 已覆盖该组合条件。

## 最终源码摘要

| 文件 | SHA-256 |
| --- | --- |
| `compiler/format.xts` | `27dff560ce803d7cb7f0d7f4032d400ac2f191815b5d982f7d65cb7caf56ae54` |
| `compiler/parser.xts` | `54a21bb127f9fd17138e571627aa085255360a88aaca8e59482bc71af3d903fd` |
| `compiler/driver.xts` | `bcf2640968dabeb784b01c717809413c52fcaa26aa7978e246ce6742c34a074c` |
| `bootstrap/verify_format.py` | `bf52f36e413f0a45d0fe9a217411e8ba596f1ed52ed55933f3b46b7aa9b5002a` |

## 验收

| 命令 | 结果 |
| --- | --- |
| `python3 bootstrap/verify_format.py --bundle target/self-host/work-1-interface-replay` | stage2/stage3 通过。覆盖 stdin、幂等、模板和块注释保护、行注释中的 `/*`、CRLF、空文件、原子替换、权限、lint JSON、组合告警和错误位置。 |
| `XTSC_TEST_BUNDLE=target/self-host/work-1-interface-replay node --test editors/vscode/test/*.test.js` | 19/19 通过。 |
| `python3 bootstrap/verify_driver.py --bundle target/self-host/work-1-interface-replay` | 两代通过原生构建、运行、发布、整程序和分模块缓存。 |
| `python3 bootstrap/verify_abi.py --bundle target/self-host/work-1-interface-replay` | 通过导出、对象、动态库、切片借用、声明和回滚。 |
| `python3 bootstrap/verify_std.py --bundle target/self-host/work-1-interface-replay` | 两代数学 API 通过。 |
| `python3 bootstrap/verify_time.py --bundle target/self-host/work-1-interface-replay` | 两代 UTC API 通过。 |
| `python3 bootstrap/verify_codegen.py --self-host --compiler target/self-host/work-1-interface-replay/stage2/xtsc` | 两代 C 发射一致，85 项语料和重定位输出通过。 |
| `python3 bootstrap/verify_bundle_resources.py target/self-host/work-1-interface-replay` | 两代包内资源定位、PATH、符号链接和回退通过。 |
| `cargo test`、`cargo fmt --check`、`cargo clippy --all-targets -- -D warnings` | 27 unit、67 CLI、15 records、6 unsafe，共 115 项通过；格式和 Clippy 通过。 |

## 已知差异

- 七个负例的语法诊断代码、坐标、退出状态和 JSON 结构一致。XTS 的纯文本语法错误措辞，以及两条 JSON 的 `message` 文案，仍与 Rust seed 不同。
- lint 目前对每条告警从文件起点重扫位置，告警很多时开销随数量增长。2,000、4,000、8,000 行带尾随空白的单行注释中位数为 51.8、151.3、571.6 ms。复用行索引是后续性能项。
- VS Code 协议测试和真实扩展参数解析通过；未运行真实 Extension Development Host 的 UI 级格式化和 Problems panel。

## 独立复核

work-1 对 v3 候选做了独立复核，发现组合 lint 告警容量问题并推动修复；work-5 复核了 Rust 参考的注释、空文件、CRLF、原子写入、UTF-8 模板和参数退出码。修复后在 `work-1-integer-format` 和 `work-1-interface-replay` 上完成双路径、驱动、ABI、标准库、UTC、资源、格式工具和编辑器协议验收。

## 2026-11-30 当前收口

fmt/lint 已不依赖 Rust seed，当前 v15 的 stage2/stage3 均支持文件写回、`--check`、`--stdin` 和 `lint --json`。

- 六项稳定规则为 `lint/indentation`、`lint/operator-spacing`、`lint/trailing-whitespace`、`lint/blank-line`、`lint/final-newline` 和 `lint/line-ending`。
- `compiler/format.xts` 为 `0268d0cb…ebd2e`，包含行索引复用、UTF-8 列、纯空白行精确范围、模板与块注释保护区以及 OOM 的 `internal` 错误。
- v15 正向包 `work-3-v15-candidate` 与固定 seed 恢复包 `work-3-v15-recovery` 的 sourceTree 为 `3bfb49ee…9556`，四份 stage2/stage3 均为 `c0f4bbdc…dfe57`。
- `verify_format.py --bundle` 在两包、四代上通过。27 种文件参数的解析、目录入口、符号链接、非法扩展名和写回行为与 Rust reference 差分通过。
- 编辑器扩展升级到 `0.1.13`，默认 formatter 为 `static-ts.static-ts-vscode`，标题栏提供 Format 与 Lint。绑定 v15 的协议测试为 25/25，无跳过。
- 可安装包为 [`static-ts-vscode-0.1.13.vsix`](../dist/static-ts-vscode-0.1.13.vsix)，SHA-256 为 `e85b86f3a7b157245da6a93f1e187e863a92571ee2b201f09fde2f9c1364beda`，已在隔离扩展目录安装并显示 `static-ts.static-ts-vscode@0.1.13`。

formatter 只规范结构性空白、花括号缩进和同行运算符间距，不重排 token、不自动折行、不处理复杂续行排版。VSIX 尚未发布 Marketplace。真实 VS Code 1.148.0 已加载 `0.1.13`，验证了标题栏 Format/Lint、Option+Shift+F 改写和 Problems 中的 `lint/*` 诊断；独立的 format-on-save 设置未另行验收。

格式与编辑器两个独立复核均为 PASS。格式复核重跑了两包四代 `verify_format.py`、27 种文件参数差分和 Rust/stage2/stage3 直接探针，12,000 条 lint 诊断的完整 JSON 一致；8,002 行样本单次测量为 Rust 359.4 ms、stage2 138.6 ms、stage3 107.2 ms。编辑器复核确认默认 formatter ID、命令和菜单接线正确，25/25 测试及隔离安装通过；已运行的 VS Code 安装新版后需执行一次 Developer: Reload Window。
