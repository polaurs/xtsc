# work-3 interface 与结构化组合

**状态** 已完成 · 2026-11-30

**目标** 扩展 TypeScript 风格的 `interface`，让记录和 `@value class` 通过字段与方法形状满足可继承的组合契约。接口保持静态见证和规范字段布局，不引入 vtable 或动态分派。

## 涉及文件

| 文件 | 计划 |
| --- | --- |
| [`compiler/parser.xts`](../compiler/parser.xts) | 解析 `interface` 声明、单基和多基 `extends`、字段和方法签名，保留精确 span。 |
| [`compiler/binder.xts`](../compiler/binder.xts) | 将接口作为类型符号绑定，并遍历接口方法签名。 |
| [`compiler/check_types.xts`](../compiler/check_types.xts) | 表示接口规范字段、方法和规范化继承深度。 |
| [`compiler/typecheck.xts`](../compiler/typecheck.xts) | 合并基接口、检测冲突与继承环，并检查字段形状、方法见证和结构化赋值。 |
| [`compiler/codegen.xts`](../compiler/codegen.xts) | 只生成已定义的表示，接口不能悄悄退化为空记录。 |
| [`compiler/c_abi.xts`](../compiler/c_abi.xts) | 保持 C ABI 与声明生成边界明确。 |
| `bootstrap/verify_*.py` | 增加接口正例、边界和失败用例，并核对 stage2/stage3。 |
| `examples/composition.xts` | 加入最小可运行组合示例。 |
| `docs/status.md`、`docs/spec.md`、`README.md` | 只记录已验收行为和明确限制。 |

## 边界

- 不修改 `work-1` 已认领的 `compiler/driver.xts`、`compiler/driver_posix.xts`、`bootstrap/verify_driver.py` 和 `bootstrap/benchmark.py`。
- 结构化匹配先作用于静态已知记录和值类。若接口值需要跨不同类型做动态分派，必须单独确定借用生命周期、vtable 和跨模块符号策略，不能复用记录布局后按值传递。
- Rust seed 继续承担引导，新语法先用 XTS 编译器构建出的工具验收。只有需要 seed 等价诊断的用例才扩展 Rust 实现。

## 验收

1. `interface` 字段、只读方法和重载声明可解析并绑定，重复成员、非法类型和函数体有稳定诊断。
2. 记录和值类按字段名与类型满足接口，额外字段允许；缺失字段、字段类型不符、字段可写性不符和方法签名不符均失败。
3. 接口可作为参数、返回值和局部注解时有明确且经代码生成验证的语义。若当前切片不开放某项，诊断必须说明限制。
4. 跨模块导入接口、接口方法调用和循环导入继续由加载器统一拒绝。
5. `--check --json` 与 VS Code 诊断可用，至少覆盖成功、缺字段和类型不匹配。
6. 通过 XTS 解析器、类型检查器、C 生成器定向验收，并运行 stage2/stage3 自举对比。

## 记录

- 2026-11-27：认领 interface 纵切。先调研值布局和动态分派边界，避免在 ABI 未定义时开放接口参数。
- 2026-11-27：六文件隔离切片完成，并由 work-1 重放到 `work-1-interface-replay`。接口只作为静态结构契约和规范字段布局存在，不含 vtable 或接口方法动态分派。
- 2026-11-27：work-1 在合流中补齐方法见证、`ptrWrite`/volatile 结构转换和依赖模块隐藏签名。当前工作区六个 compiler 文件与该包逐字节一致。
- 2026-11-30：完成单基、多基和钻石继承。基列表按从左到右 DFS 合并，继承字段先于派生字段，完全相同的字段或方法签名去重，派生接口不得重声明继承成员。
- 2026-11-30：独立复核发现方法见证曾忽略方法名，已改为先按名称和参数匹配，再比较返回类型。
- 2026-11-30：独立复核发现继承深度可能依赖声明顺序，部分实现又可能在诊断前递归耗尽栈。当前同时使用规范化的最长路径深度和独立递归栈守卫：128 条 `extends` 边成功，129 条边立即报告 `interface_inheritance_depth`。

## 最终语义

- 记录和 `@value class` 按字段名、完全相同的字段类型、方法重载和只读接收者满足 interface。额外字段和额外方法允许。
- `interface Child extends Base {}` 和 `interface C extends A, B {}` 受支持。基列表按从左到右 DFS 展开，共同基字段只在第一次出现处保留，派生字段追加到最后。规范化字段顺序由源码声明决定。
- 同一字段名和完全相同的声明类型在不同继承路径中去重。完全相同的继承方法签名去重，同名不同参数的方法形成重载。非接口基、直接重复基、成员冲突、继承环和超过 128 条 `extends` 边分别有稳定诊断。
- 进入接口类型时，值按解析后的规范字段布局投影。额外字段被丢弃，每个来源表达式只求值一次。
- 接口字段在接口静态类型上只读。纯字段接口可由对象字面量构造，含方法的接口必须有满足方法形状的具名值，接口不能使用 `new`。
- 方法签名只做编译期见证。通过接口值调用方法和可选字段未开放；字段级 `readonly` 已在后续 v9 切片实现。
- 跨模块 interface 签名通过隐藏 C 符号链接。公开 `.d.xts`、header、object、普通 dylib 和增量 dylib 都拒绝接口跨 C ABI。
- 非公开分模块可执行文件保留隐藏接口辅助符号。两个模块同名 interface 使用模块限定 C 名，不产生布局或链接冲突。

## 最终验收

冻结候选为 [`work-3-interface-extends-v5`](../target/self-host/work-3-interface-extends-v5/report.json)，固定 seed 恢复包为 [`work-3-interface-extends-v5-recovery`](../target/self-host/work-3-interface-extends-v5-recovery/report.json)。两包源码树均为 `af081a5e6a2a28ba1dae3d6acd8729e5aaf206d784f314e01c68b5e3632cba6f`，stage2/stage3 均为 `9c5ec1dc7e63735acfd07ef3a9fd5385cfa44d069821bfb457d18d58ac385ac2`。两个候选各有 40 项源码清单，冻结时与工作区逐字节一致。完整本机候选门禁 [`work-3-interface-extends-final-v3.json`](../target/self-host/work-3-interface-extends-final-v3.json) 为 21/21 通过，报告 SHA-256 为 `85802eff8a60d46b7a8158660e098c5a242930755dfd63d9128d98bdc1ddd1c6`。

| 门禁 | 结果 |
| --- | --- |
| [`verify_interface.py`](../bootstrap/verify_interface.py) | stage2/stage3 均通过。覆盖单基、多基、钻石、字段重排、继承方法见证、跨模块普通与增量构建、公开 ABI 拒绝、派生优先 10,000 层深链和 128/129 条边边界。 |
| [`verify_abi.py`](../bootstrap/verify_abi.py) | bundle 通过可执行文件、object、dylib、声明、隐藏符号、回滚和双阶段 parity。 |
| [`verify_driver.py`](../bootstrap/verify_driver.py) | bundle 通过原生 build/run/check、发布、整程序缓存和模块缓存。 |
| [`verify_loader.py`](../bootstrap/verify_loader.py) | 20 项通过，包含循环依赖和路径解析诊断。 |
| [`verify_binder.py`](../bootstrap/verify_binder.py) | 33 项通过，自项目覆盖 7 模块、19 条边和 1,968 个绑定。 |
| [`verify_parser.py`](../bootstrap/verify_parser.py) | 82 项通过，包含 19 个编译器模块。 |
| [`verify_typecheck.py`](../bootstrap/verify_typecheck.py) | 119 项与 Rust reference 一致。 |
| [`verify_codegen.py`](../bootstrap/verify_codegen.py) | 85 项通过，stage2/stage3 的 1,582,753 字节 C 输出一致。 |
| VS Code Node 协议 | 绑定 v5 bundle 时 21/21 通过，无跳过。 |
| VSIX `0.1.9` | grammar、单基和多基 snippet、`extends` 关键字及 manifest 测试通过，隔离扩展目录安装成功，SHA-256 为 `048e9e30a621e62b8179f4b83d4ad33a802631d42c9a9f9a5607e0fcb373c45f`。 |

独立复核确认方法名见证修复、钻石布局、跨模块投影、隐藏符号和 C ABI 边界。深度专项在正式和恢复包的 stage2/stage3 上均验证了基底优先、派生优先、随机顺序、跨模块、最长路径和 50,000 条边深链。128 条边成功，129 条及以上立即报告 `interface_inheritance_depth`，没有依赖声明顺序或发生栈崩溃。

v5 冻结后，work-12 开始并行增加字段级 `readonly`，修改了主工作区的 `compiler/parser.xts` 和 `compiler/typecheck.xts`。这部分属于另一纵向切片，不在 v5 的源码树和 21 项结果内。后续合并 work-12 时需要基于新的源码树重建候选并重新跑聚合门禁。

## v9 集成（历史）

字段级 `readonly`、联合诊断和公开声明修正在 v9 冻结时进入源码。最终 v9 的 40 文件 `sourceTreeSha256` 为 `38577001229565949bc9617f79d5eda8dab78bf7deef7aafdccaf22bf52a2bfb`，四份 stage2/stage3 为 `bda261617c105e7888653d270d9131bc29fb56fd2bb8d961670f25a8ac9767e6`。`work-4-final-v9-*` 和独立重建的 `work-3-v9-*` 均与 v9 冻结树逐字节一致，完整门禁都是 21/21。独立复核覆盖 162 项 readonly/interface 断言、imported native、多基钻石、跨模块增量构建和公开 ABI 拒绝。 [最终证据](integration-v9.md)

## v12 最终集成

判别联合穷尽 `switch`、`interface extends`、字段级 `readonly` 和非递归 C ABI 类型摘要已进入同一自举基线。最终包为 [`work-3-v12-candidate`](../target/self-host/work-3-v12-candidate/report.json) 与固定 `seed-v3-switch` 恢复包 [`work-3-v12-recovery`](../target/self-host/work-3-v12-recovery/report.json)，两包各有 41 个相同源码文件。源码树摘要为 `eaa26b1c89ad4c6425436dab5ce58dbd921d0e5669e2601fde09ad5d540beeab`，运行库摘要为 `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8`，四份 stage2/stage3 均为 `bcf1ba5f93a731dfb5690603fb60671051baa117373f51f5c45f59ca76ff2659`。

完整门禁 [`work-3-v12-final.json`](../target/self-host/work-3-v12-final.json) 为 22/22，报告 SHA-256 为 `3318917723a1538b861bd943c529697b162508e3428001d4036556c0c3cdb54c`。门禁覆盖包资源、ABI、确定性、驱动与缓存、格式、接口、标准库、switch、时间、两代 binder/codegen/lexer/loader/parser/typecheck 和编辑器协议。

switch 修复把 case 标签的解析文件与联合定义文件分离，并在普通成员收窄前验证 selector 形状。Rust reference、stage2 和 stage3 的 8 个正例、10 个负例均一致，共 36 项编译器检查。跨模块联合输出 `7\n99\n`，非判别 selector 稳定返回 `invalid_switch_selector`。

并行加入的非递归 `typeDigest` 使用显式 `TypeHashState`、`frames` 和多阶段栈，避免合法深类型链消耗调用栈。该版本最初只改了摘要核心，旧调用点尚未迁移，编译器会在 `c_abi.xts:332` 报 `argument_count`。最终迁移了导出名、header 类型、布局和声明输出的全部调用点。120 层记录链生成的 header 与 v11 逐字节一致，SHA-256 都是 `b3cd6346e9d516a339662e7e88dbc8017a94b042e3657f672c190ca8d4f86684`。

VS Code 扩展新增 switch 关键字着色、`switch`/`switch-case` 片段和 28/79–84 诊断 code 覆盖。绑定 v12 的两代编译器测试为 25/25，无跳过；隔离扩展目录安装成功。可安装包为 [`static-ts-vscode-0.1.11.vsix`](../dist/static-ts-vscode-0.1.11.vsix)，SHA-256 为 `b6145df9825054914c1e4f41c7bed162ad86682d23f6619837668f8c09608bd3`。尚未运行真实 Extension Development Host，也未发布 Marketplace。

## v14 最终集成

v13 修复了 switch selector 的诊断顺序，并让 C ABI 工作队列在入队时立即去重。冻结后 `stdlib/std.xts` 的 `stat` 元数据缓冲改为 8 字节对齐的 `usize` 存储，`examples/io.xts` 同步格式修正，因此 v13 不再代表当前源码；v14 是包含该 I/O 收口的当前候选。

最终包为 [`work-3-v14-candidate`](../target/self-host/work-3-v14-candidate/report.json) 与固定 `seed-v3-switch` 恢复包 [`work-3-v14-recovery`](../target/self-host/work-3-v14-recovery/report.json)，两包各有 42 个相同源码文件。源码树摘要为 `8dc57edbd1b69f6cd6bfb144766fae0db04a2949cef6afe765741e7b8fbc74b6`，运行库摘要为 `3d645e469a437d976275a8826a24e6bbe96594593975fe93d590c25a77f4ca61`，四份 stage2/stage3 均为 `2f8bb5c9cfd60bc8103dd697a01c6bab62b8a3ffbe90c10f615db66ba01f9255`。正向候选由 v13 stage2 重建，恢复包独立从 `seed-v3-switch` 构建；恢复 stage1 为 `9df69bb9d151718147ad48cb5209d57088f7c154ab04809408008907cb0b8e2d`。v14 冻结时，候选源码清单与工作区逐字节一致，唯一额外文件是包标记 `.xtsc-bundle-resources-v1`。随后 work-14 开始向 `stdlib/std.xts` 增加目录与文件系统变更 API，属于下一候选，不在这 42 文件快照内。

完整门禁 [`work-3-v14-final.json`](../target/self-host/work-3-v14-final.json) 为 23/23 通过，报告 SHA-256 为 `d6c5fc0c2e6d4d0f206efc28f821267e46b9d905d2e6e8efa4fbbc0d0ff0e0b3`，验收脚本摘要为 `83bf0faf8663044e76fa9089ab657d0d45fd88afcb4f9c926c05359855df7f61`。门禁覆盖包资源、ABI、确定性、驱动与缓存、格式、接口、系统文件 I/O、标准库、switch、时间、两代 binder/codegen/lexer/loader/parser/typecheck 和编辑器协议。switch 为 8 个正例、12 个负例，stage2/stage3 共 40 项。

定向复验中，`verify_io.py` 在 stage2、stage3 和重建后的 Rust reference 上全部通过，覆盖二进制往返、截断、权限、原子替换、符号链接替换、信号重试和并发发布。Rust `cargo test` 为 37 单元、68 CLI、15 records 和 6 unsafe，共 126 项；`cargo fmt --check`、Clippy 和 release build 通过。TypeScript 适配器全量 146 项通过。绑定 v14 的 VS Code 协议测试为 25/25，无跳过。可安装包为 [`static-ts-vscode-0.1.12.vsix`](../dist/static-ts-vscode-0.1.12.vsix)，SHA-256 为 `025a2e43543135859cb49b2a433a4d7a3da158fa84abe1bd5218d724f34f7dd1`，已在隔离扩展目录安装成功。VS Code CLI 仍会为应用日志目录输出本机沙箱 EPERM，扩展安装本身成功。

## v17 最终集成

v17 是当前的编译器集成基线，包含 v16 的系统 I/O、文件系统、进程和驱动发布加固，以及冻结后的两个示例收口。最终包为 [`work-3-v17-candidate`](../target/self-host/work-3-v17-candidate/report.json) 和固定 `seed-v3-switch` 恢复包 [`work-3-v17-recovery`](../target/self-host/work-3-v17-recovery/report.json)，两包各有 45 个相同源码文件。

| 项目 | 摘要 |
| --- | --- |
| `sourceTreeSha256` | `50be72b5dee099dd6f4f53ace7b562cd9087ff7b871189ca4157aec82a34ddbc` |
| `runtimeSha256` | `00362fc20bbbef5545be479a6129e0eb04fe71ee8538fa0684759bb70e088a08` |
| 四份 stage2/stage3 `xtsc` | `6b050979da730914fe2709bcd90de32b01c48330cb6e286d563252989537e422` |
| 候选报告 | `1da0a5f70e5d816440c24c3a717784eccec919c45e962af85ee178c9ad4205bb` |
| 恢复报告 | `7aa96752308c67f6063190cf162b27bc9e23c391f3211fc3cc49bf36b1cc949e` |

候选由 v16 stage2 重建，恢复包由固定 seed 独立构建。两包源码、运行库、stage2/stage3 产物一致，候选源码清单与工作区逐字节相同。完整门禁 [`work-3-v17-final-v3.json`](../target/self-host/work-3-v17-final-v3.json) 为 25/25 通过，报告 SHA-256 为 `718fc63d00b0e3d6dfb7518bec409c755f02cf63bcf3c50d4be76d00595ae27b`。编辑器套件为 36/36、零跳过；聚合记录的 40 个 suite 文件在结束时与工作区一致。

系统切片覆盖 NUL 分隔目录枚举、私有暂存目录、完整权限位保留、发布身份检查、FIFO 非阻塞文件检查、SIGHUP/SIGINT/SIGTERM 发布事务和 `runCommand`/`runCommandCapture`。独立非沙箱复核确认 `4755`、`2755` 和跨组 owner/group/mode 实际保留，两个暂存项泄漏故障注入均通过。两位独立复核者均确认 v17 无 P0/P1。

本机用户安装已切到 `~/.local/share/xtsc/versions/work-3-v17-candidate-50be72b5dee0`，`~/.local/bin/xtsc` 指向其 stage2。从仓库外执行安装后检查返回协议版本 1、成功和 0 条诊断，`examples/main.xts` 的原生运行输出 `sum=15`。

另以 v17 stage2 从包内源码快照重建到 `/private/tmp/xts-v17-next`，stage2/stage3 仍为 `6b050979…e422`，证明当前冻结包可作为下一次自编入口。该临时输出不属于仓库交付。

## 边界与残余风险

- 动态方法分派、可选字段和 interface 方法显式 `this` 仍未实现。
- 接口嵌套字段当前要求声明类型完全相同。未来支持字段级递归结构转换时，转换复制逻辑必须同步扩展。
- 精确记录重载与 interface 重载同时可接受上下文对象字面量时，仍可能报告 `ambiguous_overload`。现有正式实现值和具名字面量场景已通过。
- 隐藏符号与动态符号表目前只在 Darwin arm64 验证，Linux/ELF 需要同等级检查。
- 当前公开 ABI 规则以模块 1 为入口模块。改变公开模块选择规则时需要重新审查边界。
- VSIX 通过 CLI 安装和协议测试，尚未运行真实 Extension Development Host，也未发布 Marketplace。
- 文件 I/O 只在 macOS arm64 普通文件上验收。追加、流式与偏移读写、目录操作、删除、元数据、父目录同步和 Linux/Windows 平台仍未实现或验收。
- Unix socket 的 `fileSize`/`readFileInto` 当前返回通用 I/O 错误 7，规范对 socket 是否属于“非普通文件返回 4”仍待澄清。
- 固定 seed 生成的 stage1 可执行文件仍含临时目录路径和 Mach-O UUID，因此 stage1 二进制摘要跨 scratch 目录不稳定；stage1 头文件、stage2/stage3 的六件产物和 stage2/stage3 二进制在独立重建中一致。按 ADR，当前发布门禁要求的 stage2/stage3 parity 已满足，但若未来要求 stage1 跨目录字节复现，需要单独规范化或消除该元数据。

## 2026-12-09 · 原生异步与定时器

work-3 认领原生异步设计和第一段定时器运行时验证。范围是独立的事件循环、定时器、就绪队列和协程帧验证。语言接线涉及共享编译器与编辑器，沿用原生语法交付约定，在运行时边界验证后集成。

原型完成于 `src/runtime/async_loop.c` 和 `src/runtime/async_loop.h`。[ADR 0006](../docs/adr/0006-native-async-runtime.md) 记录事件循环、定时器和无栈帧的分工。定时器和就绪队列复用帧内节点，单调时钟和最早截止时间决定休眠，取消时立即解除排队关系。

本机 macOS arm64 使用 Clang 22.1.6。普通测试和 ASan/UBSan 均完成三轮，每轮登记 10,000 个定时器，再取消 5,000 个并恢复 5,000 个。调度节点 40 B，样本帧 48 B，均为结构体大小。固定时钟用例验证相同截止时间、取消后重插、时钟及分配失败、等待失败和 EINTR 重试。独立复核通过。用全局 `xtsc` 对比含原型资源和排除原型资源的同步构建，生成的 C、50,648 B 可执行文件及 `sum=15` 输出逐字节一致。自举源码清单已自动包含原型文件。

当前验收入口为 `python3 bootstrap/verify_async_loop.py --sanitize`。语法、编译器接线、VS Code 和终端发布属于后续原生纵切。所用恢复状态机是手写 C 验收夹具。

## 2026-12-09 · 原生定时器语法接线

用户确认首批使用 `async fn` 和 `await os.sleep(...)`，通过 `xtsc run` 验收。第一段为异步程序入口、顶层定时等待及跨挂起的标量值。改动覆盖编译器、`os` 内置模块、示例、编辑器和自举验收。

候选 `work-3-v44-async-candidate` 由 v43 IPv6 r2 stage2 引导，`work-3-v44-async-recovery` 由固定 `seed-v3-switch` 引导。73 个源码文件与验收时的工作区一致，源码树 SHA-256 为 `942ab5b73853c0b3730d8787b09a2aa99cab9fa7807c95169babc11a73c23d17`。四份 stage2/stage3 编译器一致，SHA-256 为 `d666dd2ba5dfbea72e321047535f096bd65fa5f96b92c62fb15f46fb7c08abd3`。

两包的两个阶段均通过 `verify_async.py`。独立复核覆盖同名局部变量、跨两次挂起、普通循环、提前返回、退出码、生成 C 的 ASan/UBSan、定时器登记和循环故障、公开 ABI 拒绝。VS Code 0.1.37 通过 54 项测试且零跳过，隔离安装的真实扩展宿主验证了语言识别、补全、格式化和参数类型诊断。[宿主证据](../target/async-work-3/editor-extension-host.json)

v44 聚合报告在沙箱通过 31/34 项。沙箱阻止 `127.0.0.1` 和 `::1` 的绑定，报告中的三项只涉及 TCP/UDP 回环。按同一候选、同一 Homebrew Clang 和经报告摘要核对的专项脚本，在沙箱外对 stage2 和 stage3 补跑 IPv6 TCP、IPv4 TCP 和 IPv4 UDP，全部通过。保留原聚合报告的环境失败记录。[聚合报告](../target/self-host/work-3-v44-async-acceptance.json)

本机已全局安装 v44 和 VS Code 0.1.37。由全局命令从临时目录直接运行安装包内的异步示例，获得 `before timer` 和 `after timer: 42`，同步示例与三个网络回环也重新通过。[装机验收](../target/self-host/work-3-v44-async-installed.json) · [VSIX](../dist/static-ts-vscode-0.1.37.vsix)

## 2026-12-09 · 具名异步函数

从 v45 IPv6 UDP 基线继续。支持直接等待具名异步函数、`const` 和 `let` 初始化、`return await` 以及跨 XTS 模块的布尔和数值结果。子帧和续体都由同一事件循环派发。子函数完成时将结果写入调用方帧，再由调度器恢复调用方。运行时失败会清理等待链。入口和直接定时器沿用已交付的语义。

[原生示例](../examples/async-functions.xts) 输出 `42`。独立复核验证所有标量返回类型、跨模块隐藏链接、生成 C 的 ASan/UBSan 及注入故障后的帧回收。候选及独立种子恢复包的四份编译器一致，均通过 [异步专项](../bootstrap/verify_async.py)。真实 VS Code 扩展宿主验证补全、格式化及诊断。 [候选](../target/self-host/work-3-v46-async-functions-r3-candidate/report.json) · [编辑器](../target/self-host/work-3-v46-async-functions-editor.json)

v46 r3 候选由 v45 stage2 引导，恢复包由固定 `seed-v3-switch` 引导。两包的 75 个源码文件与工作区逐字节一致，源码树 SHA-256 为 `568be5c4112743d6072863105607c1580eea83c39c31a10c6073a708b8e5e419`。两条链四份 stage2/stage3 的 SHA-256 均为 `e0af0668e1cdcd8542ca57e48cf3efe1d8920bc0e4adf1a55de8f6191d36ab54`。最终报告使用同一冻结门禁的并行副本及 v45 的 Rust 参考编译器，35 项门禁通过，包含沙箱外 IPv4/IPv6 TCP 和 UDP，编辑器 54 项零跳过。[恢复包](../target/self-host/work-3-v46-async-functions-r3-recovery/report.json) · [最终门禁](../target/self-host/work-3-v46-async-functions-r3-acceptance.json) · [并行验收脚本](../target/async-functions-dev/verify_candidate_parallel.py)

全局 `xtsc` 与 VS Code 0.1.38 已安装。仓库外用 `~/.local/bin/xtsc` 普通和增量运行异步辅助函数示例，均输出 `42`。异步定时器、同步示例、IPv6 UDP 回环、检查和格式化通过复验。[装机验收](../target/self-host/work-3-v46-async-functions-r3-installed.json) · [VSIX](../dist/static-ts-vscode-0.1.38.vsix)

## 2026-12-10 · time 与 os 模块拆分

从 v53 引导。`time` 提供 Unix 毫秒、单调纳秒、UTC 换算、日期类型和文本格式化。`os` 提供阻塞休眠 `sleepMillis`、文件、目录和子进程接口，`await os.sleep` 继续挂起协程。现有调用点和 HTTP 示例已迁移。`std` 提供打印和数学。

XTS 和 Rust 参考编译器均支持这两个模块的同步 API。原生输出只发射已用到的库函数。独立复核覆盖整程序与增量动态库导出、`DateTime` 布局、函数值间接调用与两个模块的定义跳转。候选与固定 seed 恢复包各有 82 个源码文件，源码树 SHA-256 为 `e19453f3548763a53775f1feb297f1fcd2c6302c54175de1b3473d1476910f9e`。四份 stage2/stage3 的 SHA-256 均为 `b68ca887e685d223aec4abdc3c0196565f4b84f1136e814e9be1734755606906`。[候选](../target/self-host/work-3-v54-time-os-candidate/report.json) · [恢复包](../target/self-host/work-3-v54-time-os-recovery/report.json)

VS Code 0.1.40 新增 `import-time` 和 `import-os`。56 项编辑器回归通过，真实隔离扩展宿主核对了两个模块的补全、定义跳转和诊断。[编辑器验收](../target/self-host/work-3-v54-time-os-editor.json)

冻结门禁 38/38 通过，包含双地址族网络、HTTP、文件、目录、进程和 UTC 专项。Rust 参考编译器 131 项测试、格式检查和 Clippy 通过。已全局安装 v54 和 VS Code 0.1.40。仓库外复验时间示例的普通与增量运行、异步定时器、目录和进程。旧 `std.sleepMillis` 导入路径已拒绝。[最终门禁](../target/self-host/work-3-v54-time-os-acceptance.json) · [装机验收](../target/self-host/work-3-v54-time-os-installed.json)

## 2026-12-10 · 文件系统模块 fs

从 v55 写入截止包引导 v56。文件读写、大小查询、目录枚举、创建、移除和重命名共 8 个函数，连同 5 个结果类型，从 `os` 迁到 `fs`。`os` 提供休眠和进程执行。文件与目录示例改用 `fs`，参数、返回值和错误码沿用原实现。

候选和固定 seed 恢复包各含 83 个源码文件。源码树 SHA-256 为 `8686a6699730cdae14999e76ce6c9894d059f3f4466ce0556077a96503c8cdc6`。四份 stage2/stage3 的 SHA-256 均为 `c9140eb3552dc035a864aa46af089c547a0eef0c60a96e110232494c2bad8a2b`。独立复核比较了原实现，验证普通与增量动态库中 `fs` 与 `os` 共用同名 libc 绑定、函数值、内置模块和同名相对模块的定义跳转，以及只导出用户包装函数。[候选](../target/self-host/work-3-v56-fs-candidate/report.json) · [恢复包](../target/self-host/work-3-v56-fs-recovery/report.json)

VS Code 0.1.42 新增 `import-fs`。56 项编辑器回归通过，真实扩展宿主验证了 `fs.` 补全、定义跳转和旧 `os.fileSize` 的诊断。[编辑器验收](../target/self-host/work-3-v56-fs-editor.json) · [VSIX](../dist/static-ts-vscode-0.1.42.vsix)

冻结门禁 38/38 通过。本机使用冻结验收脚本的并行副本，保持用例和校验规则一致。Rust 格式检查、131 项测试及 Clippy 通过。v56 和 VS Code 0.1.42 已全局安装。仓库外普通与增量运行目录示例均输出 `fs-ok`，文件示例输出 `written=6 size=6`，进程与异步定时器通过复验。[完整验收](../target/self-host/work-3-v56-fs-acceptance.json) · [装机验收](../target/self-host/work-3-v56-fs-installed.json)

## 2026-12-10 · 布尔判别标签与可省括号的 if

v59 r2 为 XTS 和 Rust 参考编译器增加 `true`、`false` 判别字段。不可变绑定使用直接判断、取反、等号和不等号收窄，支持短路和提前返回后的剩余路径。`switch` 支持穷尽匹配布尔标签。生成 C 用既有整数标签读取 `.ok`，无需额外存储。标准库 18 个二态结果迁移为只读 `.ok`，TCP 读取 `eof` 和 JSON 查找 `missing` 保留字符串标签。[规格](../docs/spec.md#21-静态子集和模块) · [文件示例](../examples/io.xts)

`if` 和 `else if` 可在花括号块前省略圆括号。独立复核验证直接、分组比较、跨模块、错误分支和异步 HTTP/TCP 结果发射，发现条件以括号开头再接成员或运算符及 `case (false):` 的解析歧义，r2 修复并加入回归。支持原有带括号的单语句分支。VS Code 0.1.45 增加 `if-bare` 片段，真实隔离宿主通过格式化、收窄和错分支诊断。[编辑器验收](../target/self-host/work-3-v59-ok-if-r2-editor.json)

候选从 v58 r2 引导，恢复包从固定 seed 引导。87 个源码的源码树 SHA-256 为 `fe79170e3d0368f1c363e1f44dcfc57301085f226ed09eb829495693ae647131`。四份 stage2/stage3 的 SHA-256 为 `a279fe74d8d0e2bb14e2bd1a29a7e03fecd260042ed212b3a6d7e946b49366dc`。[候选](../target/self-host/work-3-v59-ok-if-r2-candidate/report.json) · [恢复包](../target/self-host/work-3-v59-ok-if-r2-recovery/report.json)

冻结门禁 39/39、编辑器 59/59、Rust 134 项测试和 Clippy 通过。门禁使用同套脚本的并行副本。最终 VSIX 补齐了布尔 `switch` 帮助，扩展代码与冻结门禁一致，重打包后在真实宿主重验。已全局安装 v59 r2 和 VS Code 0.1.45。仓库外普通和增量运行文件示例均输出 `written=6 size=6`，成功和失败收窄、两种 `if` 格式化及异步 HTTP 示例复验通过。[门禁](../target/self-host/work-3-v59-ok-if-r2-acceptance.json) · [装机验收](../target/self-host/work-3-v59-ok-if-r2-installed.json)

## 2026-12-28 · xtsc init 项目模板

Rust 参考 CLI 与 XTS 自举驱动都新增 `xtsc init [directory]`。无参数时初始化当前空目录，指定目录不存在时创建单层目录；目标必须是空目录。命令以独占创建方式写入 `main.xts`、`README.md` 和 `.gitignore`，拒绝覆盖已有文件或非空目录，并在写入失败时只清理本次创建的文件与新建空目录。成功输出 `Initialized XTS project in <target>`。

Windows 使用 `xtsc_prepare_init_directory` 与 `xtsc_create_init_file`，空目录的 `FindFirstFileW` 返回 `ERROR_FILE_NOT_FOUND` 时正确视为空；Linux 使用对应的 glibc 实现。两套实现生成逐字节相同的模板，任意位置的 `-h`/`--help` 返回帮助和退出码 0，未知参数、空路径和多余参数返回 2。

独立复核覆盖了非空目录与已有文件保护、只读目录失败清理、Unicode/空格路径、符号链接目录和帮助参数。固定 `seed-v3-switch` 引导恢复包，再由恢复包 stage2 自举生成候选包。两包各含 188 个源码文件，源码树 SHA-256 为 `f6ab5500bd81acfc9cfd31fe53f1569bcb273271128a45cfcc5a1e4b3c600c1c`，四份 stage2/stage3 的 SHA-256 均为 `e7671bc83568abe03759be557c52f17e234a13f5fefe7e243712e34ddf0a0ac5`。完整候选门禁 85/85，Rust 139 项测试、格式检查和 Clippy 通过。[候选](../target/self-host/work-3-v96-init-r2-candidate/report.json) · [恢复包](../target/self-host/work-3-v96-init-r2-recovery/report.json) · [验收](../target/self-host/work-3-v96-init-r2-acceptance.json)

已全局安装 v96 r2。仓库外验证 `xtsc init` 生成模板、`xtsc run main.xts` 输出 `Hello, XTS!`、帮助输出及非空目录保护。[装机记录](../target/self-host/work-3-v96-init-r2-installed.json)
