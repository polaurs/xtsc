# XTS 协作记录

新对话从这里查看已认领的工作。开工时选一个唯一的短 ID，创建 `work/<id>.md`，写明目标、计划改动的文件、验收方式和依赖，再在下方追加一条记录。项目长期状态见 [XTS 项目状态](../docs/status.md)。

人类补充信息见 [work/plan.md](plan.md)。认领、交接和集成前请重读该文件。

各对话更新自己的工作文件，在认领、暂停、交接或验收完成时追加一条简短记录。准备改动共享文件前，先查看其他工作的文件范围。范围重叠时，由相关对话协调修改顺序。这里记录交接信息，具体实现和验收结果留在对应的工作文件。

本轮集成顺序、共享文件交接与独立复核在 [协作讨论](talk.md) 记录。work-1 汇总验收并更新项目状态页的候选快照。

## 工作记录

| 日期 | 工作 ID | 状态 | 内容 |
| --- | --- | --- | --- |
| 2026-11-27 | [native-build-01a211f1](work-1.md) | 暂停 | Apple 工具链查询与 C 生成并行。候选自举已通过，驱动回归和仓库内交错基准待验收。 |
| 2026-11-27 | [work-1](work-1.md) | 验收中 | 接续原生增量构建，涉及 `compiler/driver.xts`、`compiler/driver_posix.xts`、`bootstrap/verify_driver.py` 和 `bootstrap/benchmark.py`。 |
| 2026-11-27 | [work-3](work-3.md) | 已完成 | `interface` 与结构化组合进入当前工作树和 `work-3-interface-current` 双阶段候选。解析、类型检查、规范布局投影、隐藏跨模块链接和公开 ABI 拒绝通过独立复核及全套当前源码门禁。 |
| 2026-11-27 | [work-4](work-4.md) | 已完成 | `std` 数学函数、示例、编辑器补全和修正后的双自举链验收已完成；独立复核 work-1 的驱动并发与包内资源选择，并确认 work-5 的数学修正。 |
| 2026-11-27 | [work-2](work-2.md) | 进行中 | 整数位运算和移位，覆盖 Rust 与 XTS 的词法、parser、检查和 C 生成；不与 `work-4` 的标准库范围重叠。 |
| 2026-11-27 | [work-1](work-1.md) | 本轮已验收 | 工具链查询与 C 生成并行的候选通过双路径自举、驱动与 ABI 回归。交错基准通过产物对照，性能目标继续推进。 |
| 2026-11-27 | [work-5](work-5.md) | 已认领 | 独立复核 `std` 数学函数、双自举链、驱动/ABI 回归和编辑器补全；不改其他工作的认领文件。 |
| 2026-11-27 | [work-6](work-6.md) | 已完成 | `std` UTC 时间：墙钟、单调时钟、睡眠和日期换算；联合包与恢复包四代编译器及独立复核通过。 |
| 2026-11-27 | [work-1](work-1.md) | 统筹中 | 已核对驱动和数学包谱系，在协作讨论登记工作区写入顺序、复核人和集成验收。 |
| 2026-11-27 | [work-1](work-1.md) | 集成通过 | 驱动与修正后的数学库通过独立快照双路径自举。项目状态已切换到 `std-math-fixed`，验收使用包内资源。 |
| 2026-11-27 | [work-5](work-5.md) | 已完成 | 数学库 `abs(i32)` 溢出边界和包内资源验收已修正；两条构建链、驱动、ABI 与 13 项编辑器协议测试通过，work-4 独立复核通过。 |
| 2026-11-27 | [work-1](work-1.md) | 联合验收通过 | 数学和 UTC 进入同一个自举包。双路径产物一致，驱动、ABI、两套标准库用例和编辑器回归通过。 |
| 2026-11-27 | [work-4](work-4.md) | 独立复核通过 | UTC `DateTime.year` 确认为 `usize`；最大秒值、纪元前墙钟溢出和 `EINTR` 睡眠已纳入可重复验收，联合包与恢复包四代编译器均通过。 |
| 2026-11-27 | [work-7](work-7.md) | 已完成 | `std` UTC 反向换算、字段校验和 ISO 8601 格式化；`work-1-prune-std` 双路径自举、独立复核和 85 项 codegen 全绿。 |
| 2026-11-27 | [work-1](work-1.md) | 扫描验收通过 | 预处理路径归一化与模块边界合并扫描。双路径自举、产物差分和 21 次交错基准通过，项目状态引用 `work-1-snapshot-scan`。 |
| 2026-11-27 | [work-2](work-2.md) | 功能完成待复核 | 整数位运算专项通过；新增 Rust seed `fmt`/`lint`、VS Code 格式化提供器和 lint 诊断，全量 Rust 门禁通过，`0.1.7` VSIX 已隔离安装。 |
| 2026-11-27 | [work-5](work-5.md) | 已完成 | 修复 `DateTime` 编辑器错误：重建过期的 release 编译器，补充“类型不是函数”的诊断，并让 VS Code 选择最新的 release/debug 构建；0.1.7 VSIX 已安装。 |
| 2026-11-27 | [work-1](work-1.md) | 联合验收通过 | 内置 std 裁剪、位运算和 UTC 往返进入集成包。双路径自举、原生回归和同源码体积对照通过。 |
| 2026-11-27 | [work-5](work-5.md) | 独立复核通过 | work-2 位运算固定包通过类型统一、32 位左移、边界 trap、驱动/ABI/数学回归；可交 work-1 集成。 |
| 2026-11-27 | [work-1](work-1.md#原生构建阶段与链接复核) | 实验验收 | 完成原生分阶段剖析与链接复核。提前扫描预处理快照通过双链和产物对照，交错基准未见稳定收益，沿用现有调度。 |
| 2026-11-27 | [work-1](work-1.md#自举包资源定位) | 集成通过 | 双路径自举包现可在任意工作目录定位包内标准库和运行库。共享驱动保留 work-2 源码工具接线。 |
| 2026-11-27 | [work-4](work-4.md) | 独立复核通过 | UTC ISO 扩展年份和内置 `std` 可达函数裁剪均通过；固定两条自举链、四代编译器、全量 C 语料、驱动/ABI/时间/数学和编辑器协议一致。 |
| 2026-11-27 | [work-4](work-4.md) | 已完成 | `verify_codegen` 已改用 `--check --json`；`verify_typecheck` 已拆分构建用 `--bootstrap` 与 Rust 基线 `--reference`，自举检查器通过 119 项差分。 |
| 2026-11-27 | [work-5](work-5.md#formatlint-独立复核与修复) | 独立复核通过 | `fmt`/`lint` 的注释、空文件、CRLF、原子写入、UTF-8 模板和参数退出码已修正；VS Code 增加版本闸门与可见错误，`0.1.8` VSIX 已安装。修正版经原复核代理在冻结输入上重跑 13/13 项专项探针和全量门禁后通过。 |
| 2026-11-27 | [work-1](work-1.md#工具链查询与模块图加载并行) | 实验验收 | 提前系统 Clang 查询通过双路径自举、驱动和 ABI 复核。两轮交错构建收益不稳定，错误返回变慢，继续使用原调度。 |
| 2026-11-27 | [work-8](work-8.md) | 独立复核待修 | XTS 格式化 v3 双链和基础用例通过，复核发现组合 lint 告警容量可能越界，需覆盖组合条件并复核。 |
| 2026-11-27 | [work-1](work-1.md#精确整数字面量词法) | 联合验收通过 | 整数扫描快路径与 work-8 的 XTS fmt/lint 纳入 `work-1-integer-format`。双路径、驱动、ABI、资源和编辑器协议均通过。 |
| 2026-11-27 | [work-1](work-1.md#热构建源码图快路径) | 实验验收通过 | 源码图快路径通过双路径、并发失效和 ABI 回归，验证阶段 p50 降至 4.6 ms。两轮整次构建 p95 无稳定收益，保留当前基线。 |
| 2026-11-27 | [work-1](work-1.md#52-模块链接回放上限) | 实验验收 | 量化链接回放上限，无改动最快路径 p95 为 187.7 ms。固定工具链的依赖归属竞态仍需解决。 |
| 2026-11-27 | [work-1](work-1.md#静态接口集成) | 联合验收通过 | work-3 静态接口经双路径、独立复核、投影与 ABI 回归后进入本机集成包。 |
| 2026-11-27 | [work-8](work-8.md) | 已完成 | XTS 原生 `fmt`/`lint` 经组合告警、CRLF、原子写和错误路径修复后进入 `work-1-interface-replay`；双阶段格式、驱动、ABI、数学、UTC、85 项 C 生成、资源定位和 19 项编辑器协议通过。 |
| 2026-11-27 | [work-5](work-5.md#标准库根模块自检与自举类型调用诊断) | 待独立复核 | Rust 与 XTS 编译器把标准库根文件识别为 `std` 自身，消除编辑器中的 `writeStdout` 假错误；自举 binder 对类型当函数调用报告 `type_not_callable`。固定候选完成三阶段自编，116 项类型检查、32 项绑定、loader、包资源和 19 项编辑器协议通过。 |
| 2026-11-27 | [work-1](work-1.md#发布候选本机门禁) | 本机集成通过 | 联合诊断包经两条引导链和 21 项本机门禁，已成为本机集成基线。同一 Apple Clang 的两种入口完成两轮真实 52 模块对照。 |
| 2026-11-27 | [work-1](work-1.md#typescript-兼容示例归档) | 示例已归档 | 保存 15 个 TypeScript 兼容用例、三个运行对照和本地包夹具，提供可重复的双工具链检查与示例索引。 |
| 2026-11-30 | [work-9](work-9.md) | 已完成 | 标准库根识别延后到依赖加载后并加入大小预筛选；候选与恢复包摘要一致，21/21 门禁通过，不可读正文探针在 Rust、stage2、stage3 均通过。 |
| 2026-11-30 | [work-1](work-1.md#2026-11-30--typescript-自动转换与运行) | 已验收 | TS→XTS 转换和原生 run 已实现，原有探针 7/15 项完成 Node/原生运行对照。工具回归 50/50，通过三轮独立复核和 16 项定向复测。 |
| 2026-11-30 | [work-2](work-2.md#lint-行索引独立候选) | 复核未通过 | 行索引性能收益成立，但固定包把空行 `lint/blank-line` 的结束坐标压成零宽；只能保留为性能证据，修复已进入后续格式版本。 |
| 2026-11-30 | [work-1](work-1.md#2026-11-30--typescript-模块与泛型) | 已验收 | TypeScript 默认/重命名导入导出、再导出、命名空间类型和泛型函数单态化通过 75/75 回归及三轮独立复核。固定探针 9/15 与 Node 执行一致，默认命令优先已验收自举包。 |
| 2026-11-30 | [work-12](work-12.md) | 已完成 | 字段级 `readonly` 覆盖记录、联合、值类和 interface；构造器内直接赋值允许、`++/--` 与构造后写入拒绝，布局和 ABI 不变。最终 v9 双链、21 项门禁和独立复核通过。 |
| 2026-11-30 | [work-3](work-3.md) | 已完成 | `interface extends` 单基/多基、DFS 规范布局、钻石去重、跨模块投影、方法见证和 ABI 拒绝通过双链与独立复核。修复方法名见证、声明顺序深度缓存和深链栈耗尽；v5 冻结候选 21/21 门禁通过。 |
| 2026-11-30 | [readonly-audit](readonly-audit.md) | 已完成 | 修复构造器内 `readonly` 字段 `++/--` 绕过、只读联合诊断、`.d.xts` 修饰符丢失和联合内 interface ABI 漏检。v9 双链、两份独立 21 项门禁、162 项定向矩阵和 `0.1.10` VSIX 通过。 |
| 2026-11-30 | [work-4](work-4.md#最终-v8-集成候选) | 已淘汰 | v8 修复构造器 `readonly` 自增绕过并通过冻结套件 21/21，但独立复核发现 `.d.xts` 丢失 `readonly`、联合中 interface 未按 C ABI 拒绝，需以 v9 取代。 |
| 2026-11-30 | [work-4](work-4.md#2026-11-30--v9-readonly-声明与接口-abi-收口) | 已完成 | v9 当前本机集成：40 文件 sourceTree `38577001…2bfb`，四份 stage2/stage3 `bda26161…67e6`。`work-4-final-v9-*` 和 `work-3-v9-*` 均为 21/21，独立复核 162 项定向断言通过。 |
| 2026-11-30 | [work-1](work-1.md#2026-11-30--typescript-闭包与函数值) | 已验收 | TS 闭包、函数值、共享可写捕获、迭代环境和结构回调通过 v9 的 108/108 回归与多轮独立复核。两代内存专项通过，固定探针 10/15 与 Node 一致。 |
| 2026-11-30 | [work-13](work-13.md) | 已完成 | 判别联合穷尽 `switch`：Rust/XTS 双实现、跨模块收窄、稳定诊断 79–84、编译器自身迁移和 `seed-v3-switch` 已完成。候选/恢复包 stage2/stage3 一致，22/22 门禁通过。 |
| 2026-11-30 | [work-4](work-4.md#2026-11-30--v10-interfaceabi-修复与-switch-联合候选) | 本机门禁通过，待独立审计 | v10 纳入 interface 嵌套可变字段修复、深层 union interface ABI 拒绝、共享 DAG memo 和 switch。41 文件 sourceTree `d1fca4aa…2897`；`seed-v3-switch` 桥接 stage2 `11ec1c7a…72e9` 构建最终正向包，固定 seed 独立构建恢复包，四份 stage2/stage3 均为 `0a69bac1…20cb`，完整 22/22 通过。 |
| 2026-11-30 | [work-3](work-3.md#v12-最终集成) | 已完成 | v12 合并 switch、interface、readonly 与非递归类型摘要。41 文件 sourceTree `eaa26b1c…eeab`，四份 stage2/stage3 均为 `bcf1ba5f…2659`，22/22 门禁通过；switch 36/36、VS Code 25/25，`0.1.11` VSIX 已隔离安装。 |
| 2026-11-30 | [work-5](work-5.md#2026-11-30--深层-record-导出栈安全) | 独立复核通过 | 修复 `c_abi.xts` 的 `typeDigest` 和 `markType` 递归栈。新增 10,000 层 alias-free record 的 `decl/header` 回归，旧 v10 稳定 SIGSEGV，新 stage1 通过。固定 41 文件候选与恢复包源码树为 `eda130b6…9481`，四份 stage2/stage3 为 `2f8bb5c9…9255`，22/22 聚合报告为 `9be88e60…f841`。独立代理重跑 22 项并确认深层导出无阻断。 |
| 2026-11-30 | [work-3](work-3.md#v14-最终集成) | 已完成 | v14 纳入系统文件 I/O、switch selector 诊断和 10k record 导出栈安全。42 文件 sourceTree `8dc57edb…74b6`，四份 stage2/stage3 均为 `2f8bb5c9…9255`，23/23 门禁通过；TypeScript 146/146、Rust 126/126、VS Code 25/25，I/O 在三代编译器上通过；`0.1.12` VSIX 已隔离安装。 |
| 2026-11-30 | [work-14](work-14.md) | 进行中 | 标准库目录与文件系统变更 API：目录枚举、建目录、删文件、删空目录、重命名；包系统前置能力。 |
| 2026-11-30 | [work-4](work-4.md) | 集成中 | 修复 I/O 临时路径替换、读取竞态和 SIGINT/SIGTERM/SIGHUP 发布事务；将 work-14 文件系统 API 一并送入下一候选。 |
| 2026-11-30 | [work-1](work-1.md#2026-11-30--typescript-数组与连接栈安全) | 已验收 | TS 数组、空洞、缺失值、回调与动态返回语义通过 147/147 回归，固定探针 11/15 与 Node 一致。堆上显式连接遍历支持 10,000 层，两代内存与独立复核通过。 |
| 2026-11-30 | [work-14](work-14.md) | 已完成 | 标准库目录与文件系统变更 API（枚举/建目录/删文件/删空目录/重命名）随 v15 集成，24/24 门禁含新增 `fs` 项；同时修复 `writeFile` 临时名路径预算、验证脚本 `-O` 伪通过与 reference fail-open。 |
| 2026-11-30 | [work-8](work-8.md#2026-11-30-当前收口) | 已完成 | XTS 原生 `fmt`/`lint` 在 v15 四代上通过格式、27 路径差分和 25 项 VS Code 协议测试；扩展 `0.1.13` 增加默认 formatter 与标题栏 Format/Lint，VSIX 已隔离安装。 |
| 2026-11-30 | [work-15](work-15.md) | 进行中 | 量化 VS Code 检查延迟：debug 误选会把 `compiler/driver.xts` 放大到约 1 秒；正在修正选择规则、日志开销并推进常驻检查会话。 |
| 2026-11-30 | [work-5](work-5.md#2026-11-30--v15-冻结版本全局安装) | 已完成 | 新增可校验的 `bootstrap/install.py`，将 v15 冻结包安装到 `~/.local/share/xtsc/versions/work-3-v15-candidate-3bfb49eecc30`，并以 `~/.local/bin/xtsc` 暴露 stage2。安装后从工作区外检查成功，原生示例输出 `global-ok`。 |
| 2026-11-30 | [work-1](work-1.md#2026-11-30--typescript-项目配置与模块别名) | 已验收 | tsconfig 自动发现、JSONC/extends、模块别名与 NodeNext 条件解析通过 186/186 回归和 28/28 stage3 专项。修复 noCheck 常量、自身绑定、可写参数和 symlink 声明统一，多轮独立复核通过。 |
| 2026-11-30 | [work-15](work-15.md) | 编辑器侧完成 | XTS 扩展改为 release 优先，成功检查只记录耗时与计数、不再倾倒完整 JSON；25/25 Node 测试通过，`0.1.14` VSIX 已打包并隔离安装。 |
| 2026-11-30 | [work-15](work-15.md#2026-11-30-最终验收) | 已完成 | Rust seed 常驻 `check-server` 复用模块 AST 和未变函数检查；51 样本中编辑器大文件热检查 p50 25.6 ms、小文件 1.5 ms，保存 check+lint 27.8 ms。204 个样本 JSON 零差异，133 项 Rust 测试、36 项扩展测试和 Clippy 通过；独立复核修复函数位移提示坐标陈旧、请求竞态、不完整回退和进程清理。`0.1.18` VSIX 已隔离安装，真实 VS Code 日志确认 `transport: server`。XTS 自举服务移植待后续。 |
| 2026-11-30 | [work-16](work-16.md) | 已完成 | 明确 `as` 精确数值转换矩阵：`u8/u32/i32` 无损转 `number`，`usize` 仅 `<= 2^53`，整数间与 `number` 到整数均检查范围。修复 C11 pedantic 下的 statement expression，87 项 C 语料、stage2/stage3 parity 和 130 项 Rust 回归通过。当时受 work-15 的 3 个并发 warning 阻塞，最终 work-15 已修复，全仓 Clippy 通过。 |
| 2026-11-30 | [process-api-audit](process-api-audit.md) | 审计完成待修 | 发现 stdout 预关闭时捕获失效、pipe 未设 CLOEXEC 导致并发继承，以及后台后代持有 stdout 时阻塞到 EOF 三个阻断项；现有 process 门禁未覆盖这些场景。 |
| 2026-11-30 | [work-3](work-3.md#v17-最终集成) | 已完成 | v17 成为当前基线：45 文件 `sourceTreeSha256 50be72b5…ddbc`，四份 stage2/stage3 `6b050979…e422`。候选/恢复包 stage2/stage3、系统 I/O、文件系统、process、驱动发布事务和编辑器协议通过；最终聚合 `work-3-v17-final-v3.json` 为 25/25，SHA-256 `718fc63d…e27b`，编辑器 36/36 零跳过。独立复核确认无 P0/P1，非沙箱 I/O 覆盖 4755/2755 和跨组权限。 |
### 2026-11-30 · work-1 · TypeScript 模块与全局命令验收

模块初始化、导出实时绑定、默认快照及 NodeNext ESM → CommonJS 成员快照已落地。对象简写统一解析实际值绑定，覆盖类型导入、import 就绪状态和快照读取。星号导出按运行时来源检查冲突，跨文件脚本全局值要求显式模块绑定。

最终工具快照为 `work-1-module-acceptance-v7`，绑定 v17。完整回归 272/272、stage3 专项 86/86、独立执行对照 58/58、安装检查 18 项均通过，ASan/UBSan 正常结束 live=0。已安装全局 `ts2xts`，版本 `0.1.0-a6350a2cd3e30b8a`，仓库外 7 项验证通过。后续按 `work/plan.md` 在每轮完成后更新全局安装。 [工作记录](work-1.md#2026-11-30--typescript-模块初始化与绑定) · [验收报告](../target/self-host/work-1-typescript-modules-acceptance.json)

### 2026-12-01 · work-1 · 项目路线图

已从首页和项目状态页链接[路线图](../docs/roadmap.md)，列出 v17 已验收的范围、四个待支持的固定 TS 用例、独立宿主发布条件和增量构建目标。

### 2026-12-01 · work-1 · 顶层 TS 重载与真实包基线验收

固定探针 12/15，v17 全量 286/286、stage3 专项 42/42。已安装全局版本，4 项仓库外验证通过。[验收报告](../target/self-host/work-1-overloads-final/acceptance.json) · [路线图](../docs/roadmap.md)

2026-12-01 · work-1 · 标准库显式克隆入口定名为 `std.clone(p)`，待引用对象能力就绪后实现。[克隆语义](../docs/spec.md#24-引用对象的显式克隆设计待实现)

### 2026-12-01 · work-1 · 移除值类并安装 v18

Rust 和 XTS 同步移除了 `@value`、构造器和实例方法专用实现。字段记录、结构化接口和普通函数继续可用。双链自举一致，本机门禁 25/25、独立复核 316/316、TS 回归 286/286。三项用户工具已安装，并在仓库外完成验证。[工作记录](work-1.md#2026-12-01--移除-value) · [安装验证](../target/self-host/work-1-v18-installed-r2.json)

### 2026-12-02 · work-1 · TS 普通类可原生运行

`ts2xts` 支持具名普通类、基本类型实例字段、构造器、直接方法及共享身份。固定语料提升到 13/15，完整回归 308/308，stage3 专项 39/39。全局已安装 `0.1.0-c598934bce2f241e`，仓库外 5 项验收通过。[工作记录](work-1.md#2026-12-02--typescript-普通类) · [验收](../target/self-host/work-1-classes-acceptance/acceptance.json)

### 2026-12-02 · work-1 · VS Code 语法变更交付步骤

语法变更同步扩展并验收、打包、安装的步骤已写入协作计划。扩展 0.1.20 补充普通类的 `.ts` 编辑与编译说明。最终扩展回归 36/36 通过，VSIX 已安装到用户目录。仓库外用全局 `ts2xts` 和 `xtsc` 生成并检查普通类示例，已安装扩展的诊断解析器成功处理了生成文件和原生类声明诊断。[协作计划](plan.md#语法变更交付步骤) · [VSIX](../dist/static-ts-vscode-0.1.20.vsix)

### 2026-12-02 · work-1 · 原生 XTS 优先

新语言特性先验收 `.xts` 实现和编辑器支持，再评估 TypeScript 迁移。普通类的下一个交付是 `xtsc` 直接运行 `.xts` 的 `Counter`。[路线图](../docs/roadmap.md#原生-xts-语言主线)

同日按人类补充暂停迁移排期。原生语法交付步骤已移除逐项评估迁移的要求，Node 行为对照归入未来的迁移验收。[交付步骤](plan.md#语法变更交付步骤) · [技术规格](../docs/spec.md#6-验收)

work-1 完成原生设计盘点。复测接口投影和三种编译器的常驻协议入口，校正编辑器文档中对固定种子的描述，记录 0.2.0 前的对象与工具链边界，以及发布后复审的语法妥协。[收敛记录](../docs/roadmap.md#020-前的设计边界)

### 2026-12-02 · work-1 · 原生引用类

v19 原生编译器和 VS Code 0.1.21 已安装。XTS 源码可构造具名类、共享实例、直接调用方法并跨模块返回。双链自举一致，本机 26/26 项通过。仓库外运行及真实编辑器验收见[安装报告](../target/self-host/work-1-v19-class-installed.json)。[原生示例](../examples/Counter.xts) · [技术规格](../docs/spec.md#21-静态子集和模块)

### 2026-12-02 · work-1 · 原生 JSON 标准模块

v20 和扩展 0.1.22 已安装。类、记录及标量容器可显式序列化，动态 JSON 支持解析、按键/下标读取和回写。双路径自举一致，27/27 项候选验收、20/20 项独立复核和真实编辑器补全、诊断、格式化均通过。[OC 示例](../examples/json.xts) · [安装验收](../target/self-host/work-1-v20-json-installed.json)

### 2026-12-02 · work-1 · 类字符串字段与组合设计

全局 v21 和 VS Code 0.1.23 已安装。类可保存动态字符串、通过别名重新赋值并直接序列化。冻结候选 27/27，仓库外与真实扩展宿主验证通过。记录内嵌、类引用与可选成员转发的边界记入拟议 ADR。[Player 示例](../examples/Player.xts) · [具名组合设计](../docs/adr/0004-composition.md) · [安装报告](../target/self-host/work-1-v21-fields-installed.json)

### 2026-12-02 · work-1 · 类内联具名记录

全局 v22 和 VS Code 0.1.24 已安装。类字段可按值保存数值或布尔叶子的多层记录，以具名路径修改。完整候选门禁 27/27，真实编辑器中 `this.position.` 给出 `x`、`y`。仓库外普通和 release 增量运行得到同一嵌套 JSON。[原生示例](../examples/player-position.xts) · [安装验收](../target/self-host/work-1-v22-inline-installed.json)

### 2026-12-03 · work-1 · 构造字段标记与公共集合草案

全局 v23 已安装。构造检查的标记从每个 AST 节点一字节压至一位。完成 v22 与两种位集的两轮时延、进程 RSS 和专用分配对照。本机候选门禁 27/27。原生 Map/Set 进入公共契约设计阶段。[集合 ADR](../docs/adr/0005-collections.md) · [测量与复现](../bootstrap/README.md#构造字段标记) · [安装记录](../target/self-host/work-1-v23-field-marks-installed.json)

### 2026-12-03 · work-1 · 原生整数 Map

`Map<i32, i32>` 随 `collections` 模块和原生示例交付，支持只读大小、可收窄的查找结果以及扩容后有效的引用别名。v24 r2 完成双路径自举与全局安装，28/28 项本机门禁、42/42 项编辑器回归通过。真实 VS Code 宿主已验证扩展 0.1.25。[示例](../examples/map.xts) · [工作记录](work-1.md#2026-12-03--原生整数-map) · [安装验收](../target/self-host/work-1-v24-map-installed.json)

### 2026-12-03 · work-1 · 原生空值规格

确定原生 XTS 以 `null` 表示空值，记录必传可空参数、可省略参数和 Map 缺键的目标行为。v24 的整数 Map 继续使用 `MapLookup`。[空值规格](../docs/spec.md#27-原生空值与可选参数)

### 2026-12-03 · work-1 · 原生可空值、可选参数和 35 种 Map

原生可空参数区分必传与尾部可省略，缺省取 `null`。Map 的五种键与七种值在编译期组合，`get` 返回 `V | null`。字符串按 UTF-16 内容匹配，已验证借用缓冲释放后的查询与读回。v25 与 v26 r2 均完成全局安装和独立复核，当前为 v26 r2 与 VS Code 0.1.27。[示例](../examples/typed-map.xts) · [可空示例](../examples/nullable.xts) · [当前装机验收](../target/self-host/work-1-v26-typed-map-installed.json)

### 2026-12-03 · work-1 · 后缀非空断言和可空 println

全局 v27 r2 支持 `value!` 和直接打印可空标量。缺键时，`std.println(map.get(key))` 打印 null，`map.get(key)!` 在断言行触发运行时错误。VS Code 0.1.28 已验证类型提示、成员补全和格式化。[示例](../examples/non-null.xts) · [装机验收](../target/self-host/work-1-v27-non-null-installed.json)

### 2026-12-03 · work-1 · 原生 Set

全局 v28 已交付五种键型的 Set。重复加入保持原大小，通过别名可共享修改。VS Code 0.1.29 支持具体键型成员补全和 `set` 片段。[示例](../examples/set.xts) · [装机验收](../target/self-host/work-1-v28-set-installed.json)

### 2026-12-03 · work-1 · Set 和 Map 查询优化

v29 连续存储哈希元数据，大表按四槽筛选，字符串按 64 位块混合。交错复测显示 Set.has 的整数大表耗时降低 34%，短字符串大表降低 26%。已完成全局安装。[实测](../target/benchmarks/v28-set-has/release-comparison.json) · [装机](../target/self-host/work-1-v29-set-has-installed.json)

### 2026-12-04 · work-1 · 窄整数 Set 查询优化

全局 v30 对 `Set<i32>`、`Set<u32>` 和 `Set<u8>` 使用紧凑的键桶。131,072 键的整数查询中位数从 41.95 ms 降至 22.76 ms。双路径自举、29 项候选门禁、Python 对照和 ASan/UBSan 通过。全局标准库使用 `collect`，VS Code 0.1.30 已安装并经真实宿主验证。[交错测量](../target/benchmarks/v29-integer-has/set32-release-comparison.json) · [装机报告](../target/self-host/work-1-v30-set32-installed.json)

### 2026-12-07 · work-1 · 数字 toString 的临时 Set 键

v31 已全局安装。原生字符串 Set 的 `add` 可短暂借用直接数字 `toString()` 的结果，插入新键才复制保存。双路径自举、29 项候选门禁和仓库外安装验证通过。[门禁](../target/self-host/work-1-v31-set-key-acceptance.json) · [装机](../target/self-host/work-1-v31-set-key-installed.json)

### 2026-12-07 · work-1 · 局部字符串 Set 回收

v32 已全局安装。对引用用途可证明局限在作用域内的 `const Set<string>`，在退出时释放桶和保存的键。50 万个单键 Set 的峰值内存从 110.92 MiB 降至 1.69 MiB。双路径自举、29 项门禁、栈寿命检查及缓存切换验收通过。[实测](../target/benchmarks/v32-set-scopes/comparison.json) · [装机](../target/self-host/work-1-v32-set-scopes-installed.json)

### 2026-12-07 · work-1 · 原生 fn 和显式 TypeScript 输入

v33 使用 `fn` 声明原生函数。`xtsc --source=ts` 通过 `ts2xts` 转换现有 TypeScript 子集，再用同一份编译器检查、构建或运行。双路径自举一致，29 项门禁和 309 项转换回归通过。已全局安装 v33、配套适配器和 VS Code 0.1.31，并在仓库外及真实扩展宿主复验。[装机验收](../target/self-host/work-1-v33-source-fn-installed.json)

### 2026-12-07 · work-1 · 行内标点格式化

v34 已全局安装。补齐逗号、冒号、可选参数、箭头和花括号的行内间距。29 项门禁与真实 VS Code 格式化命令验收通过。[装机验收](../target/self-host/work-1-v34-format-spacing-installed.json)

### 2026-12-08 · work-1 · 字符串 Map 分配与转换

v35 已全局安装。局部 Map 回收、直接数字字符串借用和两位十进制转换把 500 万次插入的 Release 循环中位数从 236.3 ms 降至 133.9 ms，峰值 RSS 从 612.6 MiB 降至 1.78 MiB。双路径自举、29 项门禁及仓库外完整负载通过。[基准](../target/benchmarks/v35-map-strings/release-comparison.json) · [装机](../target/self-host/work-1-v35-map-strings-installed.json)

### 2026-12-08 · work-1 · 局部对象与字符串回收

v36 已全局安装。编译器为可证明局部使用的小对象及临时字符串选择作用域内的存储。100 万次小对象与字符串处理的峰值 RSS 从 46.89 MiB 降至 1.64 MiB。双路径自举、29 项候选门禁及仓库外验证通过。[实测](../target/benchmarks/v36-local-storage/comparison.json) · [装机](../target/self-host/work-1-v36-local-storage-installed.json)

### 2026-12-08 · work-1 · 短字符串 Map 键

v37 r2 已全局安装。最多四个 UTF-16 码元的键直接保存在槽内。5000 万次插入并读回校验的 Release 中位数从 912.34 降至 752.01 ms，同批 Bun 为 943.56 ms。双路径自举、29 项门禁和同路径运行库替换后的缓存验收通过。[基准](../target/benchmarks/v37-map-number/release-r2.json) · [装机](../target/self-host/work-1-v37-map-inline-key-r2-installed.json)

### 2026-12-08 · work-1 · 同步 IPv4 TCP

v38 新增 `net` 标准模块。macOS arm64 支持同步 TCP 监听、连接、接受连接、字节收发、EOF 和关闭。双路径自举、30 项候选门禁以及 C 回调重入和分模块缓存验收通过。全局安装 v38 与 VS Code 0.1.32，并在仓库外复验回环与编辑器补全。[示例](../examples/net-loopback.xts) · [门禁](../target/self-host/work-1-v38-net-verified.json) · [装机](../target/self-host/work-1-v38-net-installed.json)

### 2026-12-08 · work-1 · 函数定义跳转

v39 和 VS Code 0.1.33 支持从函数调用定位已选的声明名，覆盖未保存的当前文件和跨文件重载。双路径自举、30 项门禁及真实 VS Code 跳转验收通过，已全局安装。[门禁](../target/self-host/work-1-v39-definition-acceptance.json) · [装机](../target/self-host/work-1-v39-definition-installed.json)

### 2026-12-08 · work-1 · 原生函数值

v40 支持无捕获箭头、具名函数作值、带签名的回调参数及跨模块返回函数值。双路径自举、31 项门禁和 52 项编辑器测试通过。已全局安装 v40 与 VS Code 0.1.34，并从仓库外验收运行和编辑器支持。[示例](../examples/callbacks.xts) · [门禁](../target/self-host/work-1-v40-function-values-acceptance.json) · [装机](../target/self-host/work-1-v40-function-values-installed.json)

### 2026-12-08 · work-1 · 原生闭包

v41 支持闭包捕获共享绑定、写入外层变量并在创建函数返回后继续调用。双路径自举、31 项门禁和 52 项编辑器测试通过。全局安装 v41 和 VS Code 0.1.35，并完成仓库外验收。[示例](../examples/closures.xts) · [装机](../target/self-host/work-1-v41-closures-installed.json)

### 2026-12-08 · work-1 · IPv4 UDP

v42 的 `net` 支持同步 IPv4 UDP 绑定、按报文收发、来源与截断信息。32 项候选门禁和 52 项编辑器回归通过。全局安装后在仓库外运行了闭包、TCP 和 UDP，并核对真实 VS Code 的补全。[门禁](../target/self-host/work-1-v42-udp-acceptance.json) · [装机](../target/self-host/work-1-v42-udp-installed.json)

### 2026-12-09 · work-3 · 原生异步

完成基于事件循环的定时器原型和手写无栈帧验证。普通、ASan/UBSan 与独立故障注入通过，同步示例产物字节一致。原生语法接线待集成。 [工作记录](work-3.md#2026-12-09--原生异步与定时器)

### 2026-12-09 · work-1 · IPv6 TCP

v43 r2 新增 IPv6 端点及 TCP 监听、连接重载。依次验证 `::1` 的双向收发与 EOF、IPv4 TCP、IPv4 UDP。双路径自举、33 项候选门禁和 52 项编辑器回归通过。已全局安装，从仓库外复验三个示例和真实 VS Code 的 `net.` 补全。[门禁](../target/self-host/work-1-v43-ipv6-r2-acceptance.json) · [装机](../target/self-host/work-1-v43-ipv6-r2-installed.json)

### 2026-12-09 · work-3 · 原生定时器语法

v44 接通 `async fn main` 与 `await os.sleep(...)`。普通及分模块原生运行、两条自举链和编辑器通过验收，沙箱限制导致的三项回环测试在沙箱外复验通过。全局已切换 v44 和 VS Code 0.1.37。 [工作记录](work-3.md#2026-12-09--原生定时器语法接线) · [装机验收](../target/self-host/work-3-v44-async-installed.json)

### 2026-12-09 · work-1 · IPv6 UDP

v45 的 `net` 支持同步 IPv6 UDP。来源地址按值返回，`sendTo` 可直接用于回包。两条引导链产物一致，35 项门禁和 54 项编辑器回归通过。已全局安装并从仓库外复验两种地址族的 UDP/TCP、异步定时器与真实 VS Code 补全。[示例](../examples/net-udp-ipv6-loopback.xts) · [门禁](../target/self-host/work-1-v45-udp6-acceptance.json) · [装机](../target/self-host/work-1-v45-udp6-installed.json)

### 2026-12-09 · work-3 · 具名异步函数

v46 支持等待具名 `async fn`、绑定等待结果、`return await` 和跨模块调用。两条自举链产物一致，35 项门禁和 54 项编辑器测试通过。全局已安装 v46 和 VS Code 0.1.38，仓库外普通和增量运行异步辅助函数示例均输出 `42`。[工作记录](work-3.md#2026-12-09--具名异步函数) · [门禁](../target/self-host/work-3-v46-async-functions-r3-acceptance.json) · [装机](../target/self-host/work-3-v46-async-functions-r3-installed.json)

### 2026-12-09 · work-1 · 异步 TCP 收发

v47 r2 为已建立 TCP 流增加 `readAsync`、`writeAsync`，并以 `os.join` 同时等待两个异步函数。IPv4/IPv6 回环和发送背压专项验证网络等待期间定时器照常触发。36 项门禁和 54 项编辑器测试通过，已全局安装并验收真实 VS Code 补全。[示例](../examples/net-async-loopback.xts) · [门禁](../target/self-host/work-1-v47-async-tcp-r2-acceptance.json) · [装机](../target/self-host/work-1-v47-async-tcp-r2-installed.json)

### 2026-12-09 · work-1 · 异步 TCP 服务端

v48 r2 新增 `acceptAsync`、循环内 `await`、固定 worker 上限和读超时。多客户端验证了满载排队和空闲连接超时，健康连接仍正常回包。37 项门禁和 54 项编辑器测试通过，已全局安装编译器与 VS Code 0.1.39。[装机](../target/self-host/work-1-v48-async-server-r2-installed.json)

### 2026-12-09 · work-1 · HTTP/1.1 健康端点

v49 从已验收的 v48 r2 异步 TCP 服务端引导。新增 `http` 的首部解析和 `GET /health` 示例，支持分段输入、总读取截止时间与部分写入续传。38 项门禁和 54 项编辑器用例通过，已全局安装。[门禁](../target/self-host/work-1-v49-http-health-acceptance.json) · [装机](../target/self-host/work-1-v49-http-health-installed.json)

### 2026-12-09 · work-1 · 定时器声明跳转

v50 修复 `await os.sleep(...)` 的声明跳转。双路径自举、55 项编辑器用例及异步网络专项通过，已全局安装并通过真实 VS Code 跳转验收。[专项](../target/self-host/work-1-v50-timer-definition-regression.json) · [装机](../target/self-host/work-1-v50-timer-definition-installed.json)

### 2026-12-10 · work-1 · HTTP 路由和二进制回显

v51 首次交付可复用的首部解析与编码、`GET /health`、中文 `GET /hello`，验收并安装后继续 v52 固定长度 `POST /echo`。首部和正文共享两秒读取预算，回显上限 16 KiB。两阶段均验证慢客户端并发与强制短写。v52 已全局安装，并从仓库外复验三个路由。[专项](../target/self-host/work-1-v52-http-echo-regression.json) · [装机](../target/self-host/work-1-v52-http-echo-installed.json)

### 2026-12-10 · work-1 · HTTP/1.1 持久连接

v53 在同一连接按序响应最多 16 个请求，保留读缓冲中未消费的字节。通过复用、流水线、空闲与半包超时、7 字节短写和异步 TCP 回归。已全局安装并从仓库外验证 curl 复用同一连接。[专项](../target/self-host/work-1-v53-http-keepalive-regression.json) · [装机](../target/self-host/work-1-v53-http-keepalive-installed.json)

### 2026-12-10 · work-3 · time 与 os

v54 将墙钟、单调时钟和 UTC 日期 API 移到 `time`，将阻塞休眠、文件、目录和进程 API 移到 `os`，协程通过 `await os.sleep` 等待。38 项候选门禁、56 项编辑器测试、独立复核和仓库外验收通过。已全局安装 v54 和 VS Code 0.1.40。[工作记录](work-3.md#2026-12-10--time-与-os-模块拆分) · [门禁](../target/self-host/work-3-v54-time-os-acceptance.json) · [装机](../target/self-host/work-3-v54-time-os-installed.json)

### 2026-12-10 · work-1 · 异步 TCP 写入截止

v55 增加四参数 `net.writeAsync`。HTTP 响应头、正文和短写续传共用两秒写预算。真实回环发送阻塞后，超时关闭慢读连接并释放 worker。通过双路径自举及冻结专项，已安装全局并验证 VS Code 补全和跳转。[专项](../target/self-host/work-1-v55-write-deadline-regression.json) · [装机](../target/self-host/work-1-v55-write-deadline-installed.json)

### 2026-12-10 · work-3 · 文件系统模块

v56 将 8 个文件和目录接口及 5 个结果类型迁到 `fs`。从 v55 和固定 seed 分别引导，四份 stage2/stage3 一致。独立复核、38 项候选门禁和 56 项编辑器测试通过。已全局安装 v56 和 VS Code 0.1.42，仓库外普通与增量运行目录示例均输出 `fs-ok`。[工作记录](work-3.md#2026-12-10--文件系统模块-fs) · [验收](../target/self-host/work-3-v56-fs-acceptance.json) · [装机](../target/self-host/work-3-v56-fs-installed.json)

### 2026-12-10 · work-1 · HTTP 公共接口

v57 新增使用同步处理回调的异步 `http.createServer`，以及返回 HTTP 状态和 UTF-8 正文的同步 `http.fetch`。VS Code 0.1.43 增加 `import-http` 片段，两个真实 API 的补全和声明跳转已装机验收。[专项](../target/self-host/work-1-v57-http-api-regression.json) · [装机](../target/self-host/work-1-v57-http-api-installed.json)

v58 的 `http.fetch` 支持直接 `await`，等待时由同一事件循环处理定时器和并发请求。VS Code 0.1.44 显示两个 `Promise<FetchResult>` 重载。39 项门禁、58 项编辑器用例以及仓库外装机复验通过。[门禁](../target/self-host/work-1-v58-async-fetch-acceptance.json) · [装机](../target/self-host/work-1-v58-async-fetch-installed.json)

### 2026-12-10 · work-17 · 全量复盘

核对了 v29 至 v58 的交付、全局安装与 v58 的 39 项门禁，并确认工作区源码与已安装的 v58 r2 一致。实测发现长驻入口的分配区要到入口返回才释放：200 万个跨函数返回的字符串使峰值 RSS 达到 228.69 MiB，仅在函数内使用时为 1.69 MiB。建议先为回调和协程任务增加回收点，再用真实服务带动字符串、动态数组和集合遍历，随后推进用户泛型、门禁分层和发布闭环。工作目录仍不是 Git 仓库，初始化前需人类确认。 [复盘与建议](work-17.md#2026-12-10--全量复盘与下一步建议)

### 2026-12-10 · work-3 · 布尔判别标签和无括号 if

v59 r2 将 18 个标准库二态结果迁到 `.ok`，支持 `if result.ok { ... }`、提前返回收窄和布尔标签的穷尽 `switch`。双路径自举、独立复核、39 项门禁和 59 项编辑器测试通过。已全局安装编译器和 VS Code 0.1.45，并从仓库外验证文件与异步 HTTP 示例。[示例](../examples/io.xts) · [验收](../target/self-host/work-3-v59-ok-if-r2-acceptance.json) · [装机](../target/self-host/work-3-v59-ok-if-r2-installed.json)

### 2026-12-10 · work-1 · HTTP 分块上传

`POST /echo` 支持 HTTP/1.1 分块上传，保留 16 KiB 解码正文上限。独立候选沿用 v59 r2，双路径自举、39 项门禁与 59 项编辑器测试通过。已全局安装并复验慢上传、短写、持久连接和流水线边界。[验收](../target/self-host/work-1-http-chunked-acceptance.json) · [装机](../target/self-host/work-1-http-chunked-installed.json)

### 2026-12-10 · work-18 · 长驻回收、strings 与门禁分层

v60 为事件循环入口加入保守回收，回调或协程任务结束后可回收不可达的字符串、对象和集合分配。200 万次跨函数字符串分配的峰值 RSS 从 68.9 MiB 降到 7.4 MiB，4 万次请求的分配型 HTTP 服务稳定在 7.19 MiB。`strings` 模块提供查找、裁剪、切片和严格整数解析。门禁新增 `--quick` 与 `--jobs`，快速门禁并行约 44 秒，完整门禁并行约 4 分钟且与串行结果一致。双路径自举一致，39 项门禁和 59 项编辑器测试通过，已全局安装 v60 r10。[工作记录](work-18.md) · [候选验收](../target/self-host/work-18-v60-gc-r10-acceptance-r2.json)

### 2026-12-10 · work-18 · v61 回收和链接修复

分模块构建共享回收器，集合桶进入回收预算，局部 Map 恢复同步快路径，`strings` 可跨原生库链接。完整门禁加入 `strings`、`gc` 和 `http_soak`，42 项门禁和 59 项编辑器测试通过。双路径自举一致，已全局安装 v61。 [工作记录](work-18.md#v61-审查修复) · [最终验收](../target/self-host/work-18-v61-acceptance-r2.json) · [装机验收](../target/self-host/work-18-v61-installed.json)

### 2026-12-11 · work-18 · v62 HTTP 正文与内存键值服务

`http.createServerWithBody` 支持定长与分块请求的 16 KiB 正文借用，`strings.decodeUtf8` 将字节复制为可独立持有的字符串。内存键值示例提供 `PUT` 和 `GET`。双路径自举一致，43 项门禁与 61 项编辑器测试通过。已全局安装 v62 并在仓库外复验实际增量和 HTTP 回环。[工作记录](work-18.md#v62-http-正文与键值服务) · [候选验收](../target/self-host/work-18-v62-acceptance.json) · [装机验收](../target/self-host/work-18-v62-installed.json)

### 2026-12-11 · work-18 · v63 键值快照与重启恢复

现有 KV 服务通过 `--snapshot` 原子保存和恢复 `kv.json`。实际写失败后原快照字节和内存值保持，重启可读回旧值。双路径自举、44 项门禁与 61 项编辑器测试通过，已全局安装并从仓库外复验。[工作记录](work-18.md#v63-键值快照与重启恢复) · [门禁](../target/self-host/work-18-v63-acceptance-r2.json) · [装机](../target/self-host/work-18-v63-installed.json)

### 2026-12-11 · work-18 · v64 官方 HTTP 路由

`http` 提供方法与路径注册、单段参数、UTF-8 正文、文本与 JSON 响应、HEAD 回退和带 Allow 的 405。KV 迁到官方路由，重启恢复验收继续通过。双路径自举、45 项门禁和 61 项编辑器测试通过，全局安装后仓库外复验普通与增量构建。[工作记录](work-18.md#v64-官方-http-路由) · [门禁](../target/self-host/work-18-v64-acceptance.json) · [装机](../target/self-host/work-18-v64-installed.json)

### 2026-12-11 · work-18 · v65 字段简写和 HTTP 请求对象

支持 `item({ head, body })` 形式的同名字段简写和同步参数中的只读切片记录。官方 HTTP 路由新增 `req: Request` 回调签名。双路径自举、46 项门禁、61 项编辑器回归均通过，已全局安装 v65 和 VS Code 0.1.46。[工作记录](work-18.md#v65-字段简写和-http-请求对象) · [门禁](../target/self-host/work-18-v65-acceptance.json) · [装机](../target/self-host/work-18-v65-installed.json)

### 2026-12-11 · work-18 · v66 原生动态对象

原生 `v_object` 支持自有属性读写、共享身份、`Object.hasOwn`、严格相等及 `v_value` 受检提取。双路径自举、47 项门禁、63 项编辑器回归和独立 VS Code 宿主复验通过，已全局安装 v66 和 VS Code 0.1.47。Release 基准中，动态对象固定字段读改写约为静态类型的 13.6 倍耗时，局部构造和读回约 27 倍。[工作记录](work-18.md#v66-原生动态对象) · [门禁](../target/self-host/work-18-v66-acceptance-r2.json) · [基准](../target/self-host/work-18-v66-v-object-benchmark.json) · [装机](../target/self-host/work-18-v66-installed.json)

### 2026-12-11 · work-18 · v67 具名函数类型与只读函数字段

命名同步函数类型并用只读函数字段保存回调。KV 的内存与快照实现共用通过 `Store` 注入的路由。以动态对象 v66 和固定 seed 双路径自举，48 项门禁与 63 项编辑器测试通过，已全局安装 v67 和 VS Code 0.1.48。[工作记录](work-18.md#v67-具名函数类型与只读函数字段) · [门禁](../target/self-host/work-18-v67-acceptance.json) · [装机](../target/self-host/work-18-v67-installed.json)

### 2026-12-11 · work-18 · v68 r2 动态对象性能

编译期准备静态键，优化可证明不逃逸的小对象为局部字段，按值类型省去数值路径的字符串保留调用。对照 v66，800 万次局部读改写从 283.854 ms 降至 20.555 ms，20 万次构造并读取的峰值 RSS 从 64.62 MiB 降至 1.66 MiB。真实跨模块固定键操作加速 2.25–2.43 倍。已通过 48 项门禁和 63 项编辑器回归并全局安装。[工作记录](work-18.md#v68-动态对象性能) · [门禁](../target/self-host/work-18-v68-v-object-r2-acceptance.json) · [装机](../target/self-host/work-18-v68-v-object-r2-installed.json)

### 2026-12-11 · work-2 · 原生静态泛型与统一返回值

具名记录与判别联合支持显式静态实例化。交付 `Request<T>`、`Option<T>`、`Result<T, E>`，迁移 `strings.parseInt` 并补齐类字段 `readonly` 回归。v68 与固定 seed 的冻结包四代一致，49 项门禁与 65 项编辑器测试通过。已全局安装 v69 和 VS Code 0.1.49。 [工作记录](work-2.md#2026-12-11--v69-原生静态泛型与统一返回值) · [装机](../target/self-host/work-2-v69-generics-installed.json)

### 2026-12-11 · work-2 · 静态泛型函数与 HTTP 类型管道

同步顶层泛型函数支持显式实参和直接调用推导。HTTP 示例以 `pipe` 串联解码与校验，再交给类型化处理函数。两条自举链四代一致，50 项门禁和 67 项编辑器回归通过。已全局安装 v70 和 VS Code 0.1.50。 [工作记录](work-2.md#2026-12-11--v70-静态泛型函数与-http-类型管道) · [待办](../docs/roadmap.md#语言与-http-待办) · [装机](../target/self-host/work-2-v70-generic-fn-r2-installed.json)

### 2026-12-11 · work-18 · M:N 调度原型

固定数量的 pthread 工作线程共享就绪队列和定时器，显式任务帧可以让出、休眠并换线程恢复。XTS 示例经 C ABI 接入，确定性探针验证定时器迁移，四线程计算负载实测加速 3.63 倍。双路径自举、51 项门禁、67 项编辑器测试和仓库外示例通过，已安装 v71 原型资源包。[工作记录](work-18.md#v71-mn-调度原型) · [门禁](../target/self-host/work-18-v71-mn-prototype-acceptance.json) · [装机](../target/self-host/work-18-v71-mn-prototype-installed.json)

### 2026-12-11 · work-2 · v72 布尔结果与 if const

`Result<T, E>` 以布尔 `.ok` 收窄，`if const` 把求值和只读绑定限于当前分支语句。基于 v71 和固定 seed 分别自举，四代一致。52 项完整门禁、69 项编辑器测试和真实隔离宿主通过，已全局安装 v72 与 VS Code 0.1.51。 [工作记录](work-2.md#2026-12-11--v72-布尔结果与-if-const) · [装机](../target/self-host/work-2-v72-if-result-installed.json)

### 2026-12-11 · work-18 · v73 语言级并行计算

新增 `task.spawn` 与可等待的推导句柄，把具名同步计算提交给运行时工作池。双路径自举一致，53 项完整门禁、71 项编辑器测试和真实隔离宿主通过。保留 v72 的 `if const` 和结果类型收窄，已全局安装 v73 和 VS Code 0.1.52。仓库外编译运行任务示例，冷增量编译和热命中均为 4 个模块。[工作记录](work-18.md#v73-语言级并行计算) · [装机验收](../target/self-host/work-18-v73-task-spawn-installed.json)

### 2026-12-11 · work-2 · v74 HTTP 首部、查询与守卫

HTTP 标准库提供 `http.header` 和 `http.query`。`POST /guarded-count` 显式执行守卫、查询校验和正文校验，成功后调用类型化处理函数。双路径自举、54 项门禁和 71 项编辑器回归通过。已全局安装 v74 并在仓库外复验。 [工作记录](work-2.md#2026-12-11--v74-http-首部查询与守卫) · [装机](../target/self-host/work-2-v74-http-request-installed.json)

### 2026-12-11 · work-18 · v75 任务帧随作用域回收

局部句柄和工作线程均交还所有权后即回收帧，保留作用域内重复等待和入口收尾语义。四路并发下累计提交 100 万次的峰值从 100 万个帧、94.05 MiB RSS 降至 5–6 个帧、1.80–1.81 MiB RSS。双路径自举、54 项完整门禁和 71 项编辑器回归通过，已全局安装并复验 v74 HTTP 行为。[工作记录](work-18.md#v75-任务帧随作用域回收) · [装机](../target/self-host/work-18-v75-task-lifetime-installed.json)

### 2026-12-11 · work-18 · v76 可挂起的定时工作任务

具名 `async fn` 可用 `task.spawn` 提交，`await os.sleep` 归还工作线程，到期后可在另一条 pthread 恢复同一帧。冻结包两代验证真实迁移和定时器故障收尾。双路径自举一致，54 项完整门禁、72 项编辑器回归与真实隔离宿主通过，已全局安装 v76 和 VS Code 0.1.53。[工作记录](work-18.md#v76-可挂起的定时工作任务) · [装机](../target/self-host/work-18-v76-task-async-installed.json)

### 2026-12-11 · work-2 · v77 路由回调跳转与 HTTP JWT

定义查询可跳转到用作回调的具名函数。`jwt.verifyHs256` 验证签名与声明，HTTP 示例接入 Bearer。双路径自举、55 项完整门禁、74 项编辑器回归及真实宿主通过。已全局安装 v77 和 VS Code 0.1.54。 [工作记录](work-2.md#2026-12-11--v77-路由回调跳转与-http-jwt) · [装机](../target/self-host/work-2-v77-http-jwt-installed.json)

### 2026-12-12 · work-19 · Windows x64 与路线图

已认领 Windows 本机基准与路线图校对。核对便携包、自举复现与运行示例，按依赖整理后续工作和验收条件。[工作记录](work-19.md)

本机基准和 KV 快照专项已完成。Windows stage2、stage3 均通过服务重启和写入失败回归。留存 8 项各 21 次的启动、检查和无缓存构建记录。后续建议先做集合有序遍历和 Windows 构建缓存。[工作结果](work-19.md#本机结果) · [下一批工作](../docs/roadmap.md#下一批工作建议)

work-19 继续推进原生 Map、Set 的 `forEach` 和 Windows 整程序缓存，保留 KV 双表作为后续 Map JSON 编码的对照。[范围与验收](work-19.md#p0--windows-缓存与有序遍历)

work-19 两项 P0 已在 Windows 本机验收。双路径自举结果一致，遍历全类型和缓存失效专项通过。候选便携包在 `dist/xtsc-windows-x64-p0`，后续转向 Map JSON 编码和分模块构建。[本机验收](work-19.md#本机验收) · [构建对照](../bootstrap/README.md#windows-整程序缓存)

work-19 接续 P1，负责字符串键 Map 的 JSON 编码、KV 单表迁移及 Windows 分模块构建。[当前范围](work-19.md#p1--map-json-与-windows-分模块构建)

work-19 已验证 Map JSON、KV 快照双向兼容和 Windows 分模块构建。便携包在 `dist/xtsc-windows-x64-p1-r2`。52 模块的两类编辑分别重编 1、2 个，构建时间仍高于目标。[P1 本机验收](work-19.md#p1-本机验收) · [性能对照](../bootstrap/README.md#windows-分模块构建)

work-19 接续 XTS 常驻检查服务，负责自举驱动、会话缓存、编辑器协议回归及 Windows 包。[范围](work-19.md#常驻检查服务)

work-19 已在 Windows 自举驱动交付 `check-server` v2 与扩展 0.1.56。两代输出匹配单次命令，独立 VS Code 宿主验证保存和错误恢复。小文件的扩展检查耗时下降，保存到诊断事件的中位耗时仍约 75 毫秒。[验收](work-19.md#常驻检查验收) · [复现](../bootstrap/README.md#windows-常驻检查服务)

work-19 接续事件循环上的 IPv4 和 IPv6 异步 TCP 主动连接。[范围](work-19.md#异步-tcp-主动连接)

work-19 已在 Windows x64 验证异步 TCP 主动连接、超时与关闭回收。两代通过 32 客户端回环及原有收发、服务端专项。便携包在 `dist/xtsc-windows-x64-async-connect`，扩展 0.1.57 通过隔离宿主验证。[验收和后续](work-19.md#异步连接验收)

work-19 继续优化 Windows 分模块构建，复测预处理、工具链校验和链接耗时。[范围](work-19.md#windows-增量构建提速)

work-19 已验证 Windows incremental-r3 便携包。52 模块 Release 无改动和私有编辑的 p95 降至 239.6、337.4 毫秒，尚未达标。54 个示例在三种分模块缓存状态下的 PE 一致。[验收和后续](work-19.md#增量提速验收)

work-19 接续 Windows 固定 Rust seed、工具链与离线恢复演练。[范围](work-19.md#windows-固定-seed-与离线恢复)

work-19 已验证 Windows 固定 seed、源码离线重建与三条自举路径。恢复资料在 `dist/xtsc-windows-x64-recovery-v1-r2`，独立宿主与隔离 CI 待验收。[验收和后续](work-19.md#windows-离线恢复验收)

work-19 已验证 Windows std-r3 和 VS Code 扩展 0.1.58。加入隐式 `std`、按需组合导入、标准库命名检查和旧网络类型兼容。[范围和结果](work-19.md#2026-12-13--windows-标准库统一入口与命名)

work-19 在 Windows 自举版统一了 `collect.Map`、`collect.Set`、`res.Result` 和 `res.Option`。旧的 `"result"` 导入路径保留。VS Code 0.1.59 支持类型补全、自动导入与定义跳转。[迁移与验证](work-19.md#标准库限定类型名与-res)

work-19 完成 Windows 自举版 `path`、`os` 进程信息和 VS Code 0.1.60。注册表已解除 15 个子模块的限制，使用临时 40 项注册表验证了加载、补全、去重和缓存。[交付与验收](work-19.md#windows-路径与进程信息)

work-19 完成 `bytes.Buffer`、Windows `fs.readText` 与 `fs.writeText`、配置文件校验和复制、VS Code 0.1.61。R2 修正了仅使用字符串查找或编码时的增量生成和 Windows DLL 客户端链接。[交付与验收](work-19.md#windows-字节缓冲区与文本文件)

work-19 完成 Windows `fs.readBytes`、`fs.writeBytes` 和 VS Code 0.1.62。UTF-8 文本与二进制文件可共用字符串路径和读上限。[验收记录](work-19.md#windows-二进制文件读写)

work-19 完成 Windows 文件和目录操作的六个字符串路径重载及 VS Code 0.1.63 验收。[交付记录](work-19.md#windows-文件与目录路径重载)

work-19 完成 Windows 安全目录枚举、集合结果类型检查与 VS Code 0.1.64 验收。[交付记录](work-19.md#windows-安全目录枚举) · [下一批工作](../docs/roadmap.md#下一批工作建议)

2026-12-14 · work-2 · macOS arm64 v78-r2 双路径自举、66 项门禁和 VS Code 0.1.64 隔离宿主通过。对齐 fs、os、路径、字节缓冲、集合、异步 TCP 主动连接和常驻检查。[记录](work-2.md#2026-12-14--macos-和-windows-公共能力)

2026-12-14 · work-2 · v79-r2 加入两端 `fs.stat`、[目录遍历示例](../examples/fs-stat.xts)和标准库公开接口对照。macOS 双路径自举、68 项门禁、81 项编辑器测试通过，全局已安装 v79 和 VS Code 0.1.65。Windows 新增接口已交叉编译，原生复验待完成。[记录](work-2.md#2026-12-14--v79-文件元数据) · [基线](../bootstrap/results/2026-12-14-macos-arm64-v79.json)

2026-12-14 · work-2 · v80-r1 支持工作任务等待 TCP、文件传输和分块文件读写，写流显式提交或放弃。macOS 双路径自举、70 项完整门禁、82 项编辑器测试和两代 ASan/UBSan 专项通过。全局已安装 v80 与 VS Code 0.1.66。Windows x64 原生待复验。[记录](work-2.md#2026-12-14--v80-工作池-io-和文件流) · [基线](../bootstrap/results/2026-12-14-macos-arm64-v80.json)

2026-12-15 · work-2 · [v81 流式接口提案](../docs/adr/0007-stream-byte-counts.md) 改为读取成功返回有效切片，以 `chunk.length` 表示读取量。补充 v80 错误处理现状和借用限制，尚未实施新接口或异常语法。

2026-12-15 · work-2 · [资源释放与统一错误类型讨论稿](../docs/adr/0008-resource-lifetime-and-error.md) 优先考虑编译器自动清理。记录临时结果、局部别名和包装函数实验，明确提交、提前关闭与异步借用边界。未改运行行为。

2026-12-15 · work-2 · [流接口提案](../docs/adr/0007-stream-byte-counts.md) 补充三种流工厂、文件方法委托、独立缓冲区与借用切片、临时文件跨挂起释放。记录暂存写入和原地更新的区别，尚未实施。

2026-12-15 · work-2 · 已记录文件和流分工，开始推进自动释放与流接口。

2026-12-15 · work-2 · v81-r1 已完成文件资源自动释放、四个公开入口、独立缓冲区和流方法。完整验收 71/71、编辑器 83/83，用户级 xtsc 与扩展 0.1.67 已安装。旧打开函数改用三个工厂中的对应入口。Windows 原生仍待复验。[记录](work-2.md#2026-12-15--v81-文件资源与流实现) · [验收](../bootstrap/results/2026-12-15-macos-arm64-v81.json)

- 2026-12-15 · work-2 · v82 开始实现 prof 和 --metrics，保留当前 v81 工作区。

- 2026-12-15 · work-2 · v82-r1 完成并安装 [prof 与 --metrics](../docs/spec.md#运行时统计-prof)。完整门禁 72/72，编辑器 83/83，扩展 0.1.68 已安装并通过真实宿主验证。[验收](../bootstrap/results/2026-12-15-macos-arm64-v82.json)

- 2026-12-15 · work-2 · v83 开始处理跨函数返回字符串的内存占用。[ADR](../docs/adr/0009-static-ownership-and-string-returns.md)

- 2026-12-15 · work-2 · v83-r2 已安装。[调用方持有短期字符串结果](../docs/adr/0009-static-ownership-and-string-returns.md) 支持跨 XTS 模块。50 万轮同步峰值 RSS 中位数 61.06 → 1.66 MiB，异步 GC 11 → 0 次。完整门禁 73/73，编辑器 84/84，扩展 0.1.69 已安装。[验收](../bootstrap/results/2026-12-15-macos-arm64-v83.json)

- 2026-12-15 · work-2 · v84 开始验证文件 Buffer 所有权与局部集合清理。

- 2026-12-15 · work-2 · v84-r1 已全局安装。非逃逸的文件读取缓冲区由协程帧持有，整数 Set 和局部集合别名支持自动释放。256 MiB 加 17 字节复制单次峰值 RSS 12.66 → 1.92 MiB，GC 64 → 0。门禁 74/74，编辑器 85/85，扩展 0.1.70。Windows 待原生复验。[验收记录](../bootstrap/results/2026-12-15-macos-arm64-v84.json)

- 2026-12-16 · work-2 · 开始 v85，验证普通 Buffer 构造、跨函数借用和返回值转移。

- 2026-12-16 · work-2 · v85-r4 已全局安装。普通 Buffer 支持按参数借用、局部释放与跨模块返回。5 万轮长 Buffer 同步入口峰值 RSS 中位数 27.81 → 1.66 MiB。门禁 75/75，编辑器 86/86，扩展 0.1.71。Windows 待原生复验。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v85.json)

- 2026-12-16 · work-2 · 开始 v86，按字段判断记录和判别联合返回值的生命周期。

- 2026-12-16 · work-2 · v86-r2 已全局安装。普通记录和 Result 的短期字段可以独立释放。50 万轮同步峰值 RSS 中位数 61.08 → 1.66 MiB。门禁 76/76，编辑器 87/87，扩展 0.1.72。Windows 待原生复验。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v86.json)

- 2026-12-16 · work-2 · 开始 v87，验证闭包逃逸和捕获变量栈存储。

- 2026-12-16 · work-2 · v87-r1 已全局安装。局部闭包及基本类型的共享捕获变量可使用栈存储，50 万轮直接调用对象分配 100 万次 → 0 次。门禁 77/77，编辑器 88/88，扩展 0.1.73。Windows 待原生复验。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v87.json)

- 2026-12-16 · work-2 · 开始 v88，验证跨函数回调借用、最后使用点和多版本负载。

- 2026-12-16 · work-2 · v88-r2 已全局安装，完成同步回调逐参数借用、局部 Buffer 最后使用点和模块函数结果补全。门禁 78/78，扩展 0.1.74，编辑器 89/89。[四版负载对照](../docs/performance-v88.md) · [验收](../bootstrap/results/2026-12-16-macos-arm64-v88.json)

- 2026-12-16 · work-2 · 开始 v89，验证同步回调及记录的返回值转移。

- 2026-12-16 · work-2 · v89-r2 已全局安装。同步回调及记录包装可转发返回值存储，保留跨请求保存的数据。门禁 79/79，扩展 0.1.75，编辑器 90/90。[设计与实测](../docs/adr/0009-static-ownership-and-string-returns.md#v89-跨同步调用的返回值存储) · [验收](../bootstrap/results/2026-12-16-macos-arm64-v89.json)

- 2026-12-16 · work-2 · 开始 v90，优化任务句柄释放时机和协程帧内字节数组。

- 2026-12-16 · work-2 · v90-r1 已全局安装。任务句柄可在最后一次等待后释放，同帧的分阶段字节数组可复用存储。完整门禁 80/80，扩展 0.1.76，编辑器 91/91。[实测与边界](../docs/adr/0009-static-ownership-and-string-returns.md#v90-实测) · [验收](../bootstrap/results/2026-12-16-macos-arm64-v90.json)

- 2026-12-16 · work-2 · 开始 v91，增加编译器分配说明。

- 2026-12-16 · work-2 · v91-r3 已全局安装。新增 `--explain-alloc [--json]` 及 VS Code 手动命令。完整门禁 81/81，扩展 0.1.77，编辑器 93/93。[协议](../docs/spec.md#静态分配说明) · [验收](../bootstrap/results/2026-12-16-macos-arm64-v91.json)

- 2026-12-16 · work-2 · 开始 v92，推进具名函数字符串形参的借用分析。

- 2026-12-16 · work-2 · v92-r1 已全局安装。同步只读字符串形参支持逐参数借用。`measure(text)` 5 万次累计托管分配从 977,780 字节降至 0。完整门禁 82/82，扩展 0.1.78，编辑器 94/94。[示例](../examples/string-borrow.xts) · [验收](../bootstrap/results/2026-12-16-macos-arm64-v92.json)

- 2026-12-16 · work-2 · 开始 v93，推进 `--no-gc` 编译期检查。

2026-12-16 · work-2 · v93-r2 已安装，新增 [`--no-gc`](../docs/spec.md#无追踪-gc-检查) 与 VS Code 0.1.79 的 **XTS: Check No GC**。入口可达性检查提供调用链，通过后移除追踪回收器，保留可确定释放的动态分配。双路径四份编译器一致，完整门禁 83/83，扩展 96/96，Rust 135/135。Windows 仅交叉编译。[记录](../bootstrap/results/2026-12-16-macos-arm64-v93.json)

2026-12-18 · work-2 · v94-r1 已全局安装。新增 [`--no-alloc`](../docs/spec.md#无动态分配检查) 与 VS Code 0.1.80 的 **XTS: Check No Alloc**。严格检查复用入口可达图，拒绝条件/动态/未知分配并登记无分配原生契约；示例运行时分配、堆用量和对象分配均为 0。完整门禁 84/84，编辑器 98/98，Rust 135/135，双路径 185 项输入与四份编译器一致。Windows 仅交叉编译。[记录](../bootstrap/results/2026-12-18-macos-arm64-v94.json)

2026-12-18 · work-2 · v95-r1 已全局安装。为 `--no-alloc` 增加有界内联证明：局部不可变字符串模板/拼接（<=64 UTF-16 码元）、固定数组（<=128 字节）、有界 `bytes.fromUtf8`/`slice`/`concat` 和直接有界函数返回可通过并运行时零分配；超长、未知参数、逃逸和未证明路径仍拒绝。完整门禁 84/84，编辑器 98/98，Rust 135/135，双路径 187 项输入与四份编译器一致。Windows 仅交叉编译。[记录](../bootstrap/results/2026-12-18-macos-arm64-v95.json)

2026-12-18 · work-2 · 将内存所有权与嵌入式 profile 规划记录到 [路线图](../docs/roadmap.md#ownership-profiles) 和 [协作计划](../work/plan.md#内存所有权与特化-profile-规划)：明确 `--no-alloc` 为可选特化 profile，动态字符串/`v_object` 走 `--no-gc` + Arena/所有权，HTTP 增加借用视图、请求级 Arena 和流式 body，嵌入式目标单独验收。

### 2026-12-28 · work-3 · 项目模板初始化

v96 新增 `xtsc init [directory]`，在空目录独占创建 `main.xts`、`README.md` 和 `.gitignore`，拒绝覆盖已有文件或非空目录。Rust 参考 CLI 与 XTS 自举驱动行为一致。完整门禁 85/85，Rust 139 项测试通过，已全局安装并从仓库外验证模板可运行。[工作记录](work-3.md#2026-12-28--xtsc-init-项目模板) · [验收](../target/self-host/work-3-v96-init-r2-acceptance.json) · [装机](../target/self-host/work-3-v96-init-r2-installed.json)

2026-12-29 · work-2 · v97-r2 已全局安装。`--no-alloc` 增加有界 substring、trim 系列与 bytes.toUtf8，替换标准库重新验证输入和目标。Clang 23.1.8 重新引导，85/85 门禁和 99/99 编辑器测试通过，扩展 0.1.82。[验收与测量](../bootstrap/results/2026-12-29-macos-arm64-v97.json)

2026-12-29 · work-2 · 已安装 v98-r1 和扩展 0.1.83。动态文本可沿同步返回链使用调用方目标，局部 UTF-8 解码支持作用域释放。85/85 完整门禁，100/100 编辑器测试。[验收](../bootstrap/results/2026-12-29-macos-arm64-v98.json)

2026-12-29 · work-2 · v99-r1 已安装。新增 HTTP Header/Query 同步只读视图及 4 KiB 同步请求区。完整验收 85/85，扩展 0.1.84 已安装。回环样例 8192 次请求后累计动态分配从 19,019,628 降至 24 字节，CPU 未见改善。

2026-12-29 · work-2 · 更新 v100–v107 排期和 G0–G6 独立计算路线，明确算子、推理、训练与替代 PyTorch 的分项验收条件。仅文档。[计算路线图](../docs/roadmap.md#compute-roadmap)

2026-12-29 · work-2 · [轻量 FaaS](../docs/roadmap.md#faas-lite) 恢复设计。F0 与 v100 并行，明确调用身份、挂起恢复、一次终态和资源收尾。共享池密度与不互信代码分开验收。本轮仅更新设计与排期。

2026-12-29 · work-2 · v100-r1 和扩展 0.1.85 已安装。同步 nogc 函数、回调约束和上下文箭头均可通过普通模式检查。完整验收 86/86，F0 未启动。

2026-12-29 · work-2 · v101-r1 按需推导 `nogc` 与跨模块标量函数摘要已验收并安装。完整 87/87，编辑器 103/103，VSIX 0.1.86，Windows 仅交叉编译。[数据](../bootstrap/results/2026-12-29-macos-arm64-v101.json)

2026-12-29 · work-2 · v102-r2 HTTP 字段借用与整数读取已安装，保留普通回调，按调用点验证同步访问者。完整 88/88、编辑器 104/104、扩展 0.1.87。[数据](../bootstrap/results/2026-12-29-macos-arm64-v102.json)

2026-12-29 · work-2 · v103-r1 [流式 HTTP 请求体](../docs/spec.md#流式-http-请求体)已安装。定长和 chunked 支持按块交付、暂停与提前响应。完整 89/89，Rust 139 项，编辑器 105 项，扩展 0.1.88。[原始数据](../bootstrap/results/2026-12-29-macos-arm64-v103.json)

2026-12-29 · work-2 · v104-r1 `Set<u8>` 位图已全局安装。1 KiB 分块去重快 5.33 倍，有序访问保留原布局。完整 90/90，Rust 139 项，编辑器 105 项。[数据](../bootstrap/results/2026-12-29-macos-arm64-v104.json)

2026-12-29 · work-2 · v105 [DenseMap 与 SparseSet 实验](../docs/adr/0005-collections.md#v105-有界整数容器实验)完成。14 组输入、95 个组合、1,140 次 Release 计时，ASan 和 UBSan 通过。保留 v104-r1 全局基线和现有集合 API。[逐轮数据](../bootstrap/results/2026-12-29-macos-arm64-v105-layouts.json)

2026-12-31 · work-19 · [Windows x64 v104 便携包](../bootstrap/results/2026-12-31-windows-x64-v104.json)通过本机双路径引导，87 个示例的分模块缓存产物一致。复测 [v105 集合原型](../docs/adr/0005-collections.md#windows-x64-对照)，保留现有集合接口。

2026-12-31 · work-19 · v105 [调用点反向索引](../docs/adr/0005-collections.md#编译器调用点反向索引)验证完成。三种键和三种 XTS 布局逐项核对 11,577 条调用，验证 DenseMap 原型的上界、越界和分配失败行为。标准库接口保持不变。

2027-01-01 · work-19 · Windows x64 v106–v108 已交付 [`when` 条件编译](../docs/spec.md#when-条件编译)、[`f32` 与图形数学、Win32 窗口和输入](../docs/graphics.md)。双路径自举产物一致，90 个示例的分模块缓存对照通过。当前用户已安装 v108 和扩展 0.1.89。[验收与摘要](../bootstrap/results/2027-01-01-windows-x64-v108.json)
