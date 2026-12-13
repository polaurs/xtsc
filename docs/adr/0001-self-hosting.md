# ADR 0001 固定 Rust Seed 引导 XTS 自举

## Status

Accepted

## Date

2026-11-25

## Context

XTS (`xtsc`) 当前由仓库内的 Rust seed 实现。`src/ast.rs`、`src/lexer.rs`、`src/parser.rs`、`src/typecheck.rs`、`src/codegen.rs` 和 `src/driver.rs` 完成词法、语法、静态检查、C11 生成、Clang 调用与构建缓存。`.xts` 承载实现和原生声明。现有 CLI 已提供原生可执行文件、目标文件、动态库、C 源输出、`--emit=decl` 和 `--check --json`。VS Code 扩展直接消费该 JSON 协议。

需要区分三类成本。

- **Rust seed 的源码构建成本**。仓库当前有约 8,500 行 Rust 实现，另有约 2,600 行 Rust 集成测试。贡献者修改实现后，需要 Rust 工具链重新构建编译器。`Cargo.toml` 的 release profile 使用 ThinLTO 和单一 codegen unit，这是发布质量配置，也会放大完整构建成本。仓库当前没有提交 Rust 源码构建的 p50/p95 基准，M0 必须补测。该成本属于编译器和发布基础设施，发布后的原生 `xtsc` 用户不需要承担。
- **用户的编译成本**。发布二进制编译普通 XTS 项目时，成本由前端、C 生成、Clang、链接和缓存决定。当前 Rust 运行时二进制的性能与源码构建时间没有直接关系。优化算法、缓存或后端可能降低用户编译时间，自举带来的性能变化需要按阶段单独测量。
- **自举的 stage 构建成本**。固定 seed 生成 stage1，stage1 生成 stage2，stage2 生成 stage3。这条链同时测量编译器能否自建、产物是否稳定以及 build-to-build 开销。现有 39.9 ms 中位、49.7 ms p95 是单文件热缓存命中，不包含类型检查、C 生成或 Clang，也不能代表 10k/100k 行编译或任何 stage 自建。

把 XTS 编译器自举是最终产品约束。动机是消除日常编译器开发对 Rust 源码重编的依赖，同时保留一个可审计、可恢复的引导信任根。2026-11-25 的源码审计显示，当前语言离这个目标仍有很大距离，`docs/spec.md` 中记录的对象、用户泛型、可变切片、包清单等条目属于规范目标，不能当作当前已实现能力。

首个自举验收目标沿用当前 v0.1 的 macOS arm64 宿主范围。Linux 和 Windows 需要各自的文件、进程、动态库和链接验收，不能用 macOS 结果替代。

## Decision

### 1. 固定 seed 与三阶段引导链

Rust seed 只用于首次引导、发布验收和灾难恢复。正常开发和发布构建最终使用已验证的 XTS 编译器。

引导链固定为以下四步。

```text
pinned Rust seed or verified previous XTS stage2
  -> compile compiler sources -> stage1
  -> stage1 compile compiler sources -> stage2
  -> stage2 compile compiler sources -> stage3
  -> compare stage2 and stage3, then promote stage2 only on parity
```

stage1 是由固定 seed 或上一版已验证的 XTS stage2 生成的新候选编译器。stage2 是新 stage1 自编的结果，stage3 是新 stage2 再次自编的结果。两份待比较的产物都由当前源码实现的后端生成，因此后端变更可沿用旧 XTS 升级。只有 stage2 和 stage3 通过同一语料、产物比较和性能记录后，stage2 才能被提升为下一轮 bootstrap compiler。任何阶段失败都回到固定 seed，禁止用未经验证的中间产物继续链式构建。

seed 的固定需要同时约束源码、二进制、工具链和目标。实现时增加 `bootstrap/seed.lock`，最少记录以下内容。

- seed 版本、`xtsc` 版本和目标三元组。
- Rust seed 源码归档的 SHA-256。
- 每个受支持宿主的 seed 可执行文件 SHA-256。
- `rustc -vV`、`cargo -V`、Clang 版本和关键编译选项。
- Cargo.lock 摘要、生成的 C runtime 摘要和构建时间基准标识。

首次使用和每次 bootstrap CI 都必须先校验 seed 摘要。摘要不匹配时中止，不自动下载另一个版本，不静默回退到本地旧二进制。

M0 冻结 `seed-v0`。随着编译器开始使用新语法，按词法器、parser、checker 与 driver 的实际需求更新固定 seed。macOS arm64 完整源码引导使用加入判别联合穷尽 `switch` 的 `seed-v3-switch`，旧版本保留用于审计。该 seed 已从源码归档离线重建并核对完整二进制摘要。后续 seed 更新继续使用新版本，并保留 bootstrap 验证与旧版本恢复材料。

Windows x64 使用 `seed-windows-x64-v1-r2` 和固定的 LLVM-MinGW 20261202 UCRT 归档。Windows seed 从独立的 Rust 源码归档离线构建，启用静态 C 运行库和 MSVC `/Brepro`，比较完整的 PE 摘要。最初的 v1 依赖 `VCRUNTIME140.dll`，保留其归档、可执行文件和语料以便审计。恢复/升级对照必须保留各自真实的 seed 来源，并在同一份 XTS 源码上核对运行库、诊断与 stage2、stage3 产物。[Windows 恢复流程](../../bootstrap/README.md#windows-离线恢复)

这里的“固定”是每个发布版本和每次 bootstrap 使用的 seed 身份固定、可复现、可核验。引导信任根本身不能凭空消失。一个没有任何已编译 XTS 编译器的干净环境，首次建立编译器仍然需要固定 seed，或者需要另一个等价的可信解释器或预编译引导产物。

M5 之后的常规流程如下。

- 开发者使用已验证的 bootstrap XTS 编译器，或者上一发布的 stage2 自编当前源码。
- 发布流程使用已验证的 stage2，执行一次 stage3 校验后发布 stage2 和对应源码摘要。
- 独立 bootstrap CI 定期从固定 seed 重新走完整链路，证明恢复路径仍然有效。
- 常规构建和发布不再调用 `cargo` 或 `rustc`，Rust seed 源码、lockfile 和受支持宿主的二进制仍保留。

### 2. 语言能力审计

当前已能支撑一个小型原生纵切，包括函数、标量、局部单向类型推导、固定 `Array<T, N>`、只读 `Slice<T>` 参数、C ABI 声明、显式 `unsafe`、primitive `Ptr<T>` 和相对模块导入。这些能力不足以编写当前规模的编译器。

下表只按 2026-11-25 仓库中的解析器、类型系统、CLI、规范和测试记录。标为“缺失”的能力必须通过新的实现和验收测试，不能只修改规范。

| 能力 | 当前仓库事实 | 自举前必须补齐 |
| --- | --- | --- |
| 动态字符串 | `string` 只支持字符串字面量、`.length` 和打印。字面量在类型检查后转成 UTF-16 码元。没有拼接、切片、追加、格式化、可变缓冲或拥有型字符串 API。 | 提供有明确所有权的动态字符串或 StringBuilder，支持追加、切片、按 UTF-8 字节读取和写出，并覆盖无效 UTF-8、NUL、换行与转义。源码读取还需要字节缓冲。 |
| 可增长数组与内存分配 | `Array<T, N>` 是固定长度的局部值，不能从函数返回，元素类型限于 primitive。可以用 `declare function` 声明 `malloc` 并在 `unsafe` 中调用。通用容器仍需要安全分配、类型化分配和扩容操作。 | 提供 `Vec<T>`、容量与长度、越界和乘法溢出检查、`realloc` 语义、OOM 错误、arena 或区域分配，以及释放策略。编译器 AST 和符号表不能依赖无限栈空间。 |
| 记录、结构体和布局 | AST 的顶层项只有 import 和 function。表达式没有对象字面量，成员访问只接受 `.length`。规范中的 record 尚未实现。 | 提供命名字段记录或 struct、嵌套字段、明确的 size/align、稳定的结构布局、跨模块类型声明，以及作为参数和返回值时的复制或引用语义。 |
| 枚举、tagged union 和模式匹配 | 没有 enum、union、match 或 switch 的解析与类型规则，控制流只有 if、while 和 for。 | 提供可判别联合或 enum、携带载荷的 variant、穷尽性模式匹配和解构。解析结果、AST 节点类别、错误类别和 token 类别都需要清晰的 sum type。 |
| Map 和 Set | 仓库没有标准容器库，也没有 Map、Set、哈希表或有序树类型。 | 提供字符串、路径和整数可用的 Map/Set。编译器符号表需要确定性遍历。可以选固定种子的哈希容器，也可以选有序容器，但输出不得依赖随机哈希顺序。 |
| Result 与错误传播 | XTS 没有 `Result`、`Option`、`?`、throw 或 try。当前 Rust 内部错误类型和 CLI 字符串不构成语言能力。 | 提供 `Result<T, E>`、显式错误传播或 `?` 等价语法，区分用户诊断、I/O 失败、子进程失败和内部不变量失败。不可恢复错误必须有 trap 边界，不能依赖隐式异常展开。 |
| 文件 I/O | 没有文件读写、目录遍历、stat、canonicalize 或原子替换内建。可以通过 unsafe C extern 到达 libc，但没有受支持封装、错误映射或测试。 | 提供 read、write、open、stat、readDir、canonicalize、createDir、rename 和原子替换。路径需要区分原始字节与展示文本，错误需要保留操作系统码和源位置。 |
| 进程与管道 | 没有 argv/env/cwd、子进程、stdout/stderr 捕获、管道、退出码或信号 API。 | 提供无 shell 参数数组的 spawn、stdio 重定向、管道读取、等待、退出状态、信号或异常终止、超时和清理。自举驱动需要调用 Clang、读取 stderr 并传播链接失败。 |
| 稳定的模块和包系统 | 支持从单根文件出发的相对 ESM 导入，解析 `.xts` 和目录 `index.xts`，拒绝循环。包名、版本、依赖和链接元数据待实现。 | 完善导入种类、包身份、版本和锁文件、确定性的模块图、稳定模块 ID 和依赖缓存规则。编译器自身和 runtime 必须作为可锁定、可复现的包构建。 |
| 可自举的格式化与诊断 | `--check --json` 已输出 `version: 1`、`success`、诊断位置、消息和推断提示。诊断没有稳定 code 或 severity，消息由各调用点手工拼接。人类可读诊断和 JSON 共用分散的格式化逻辑。 | 先冻结 v1 wire format 和排序规则，再在内部引入稳定 diagnostic code、severity、模板和参数。提供 JSON 转义与确定性序列化，编辑器协议不复制类型规则。新增字段必须提升协议版本。 |
| 泛型与容器复用 | 解析器能读取类型实参，但类型检查只接受内建 primitive、`Ptr`、`Slice`、`MutSlice` 和 `Array`。没有用户声明泛型函数、泛型记录、泛型 enum 或泛型容器。 | 支持有限、可实例化的泛型记录、enum、函数和容器。自举编译器应采用编译期单态化，建立实例集合并去重。至少需要 `Vec<T>`、`Map<K, V>`、`Set<T>`、`Result<T, E>` 和通用的诊断列表。 |
| 构建脚本和链接输入 | CLI 只接受一个根输入，提供输出、emit、优化、Clang 路径和缓存选项。驱动固定处理生成 C、`-lm`、动态库参数和可选头文件，没有通用 target、外部对象、归档、库搜索路径或构建脚本。 | 增加版本化包清单和受限构建脚本接口，描述入口、模块、输出类型、C runtime、额外对象或归档、库、链接器选项和目标。常规构建必须通过参数数组启动工具，不依赖用户 shell 展开。 |
| C runtime 与缓存实现 | 当前 C runtime 以 Rust 源码中的字符串常量生成。构建缓存、depfile 解析、Clang 身份探测和原子发布全部由 Rust 实现。 | 把 runtime 变成版本化、可审查的 C 或 XTS 产物，并定义 ABI。把缓存键、clang `-M` 依赖预检、manifest、事务发布和工具链指纹移植到 XTS 驱动，或者明确在 bootstrap 中禁用缓存并在 M5 前补齐。 |

M1 的最低判据要求上述能力被编译器自身源码实际使用并通过运行时测试。语法解析通过属于前提。标准库可以使用 `.xts` 原生声明绑定平台 API，编译器业务逻辑必须用 XTS 实现。C runtime 可以继续存在，Clang 可以继续负责 C11 到机器码的后端。

### 3. 编译器架构

首个自编版本继续生成 C11，避免同时更换前端、运行时和后端。实现边界如下。

```text
.xts compiler sources and native declarations
  -> source manager and package loader
  -> lexer
  -> parser AST
  -> module resolution and symbol tables
  -> type checker
  -> typed HIR/IR with source spans
  -> deterministic C11 emitter and headers
  -> Clang and system linker
```

前端和驱动全部使用 XTS。Rust seed 只负责生成 stage1。C runtime、libc、系统链接器和 Clang 是外部构建依赖。M4 前若 stage 调用 Rust helper 完成解析、检查、代码生成、缓存或链接决策，该 stage 不算自举。

AST 和 HIR 使用索引标识节点，避免把内存地址当作身份。`SourceId`、`ModuleId`、`NodeId`、`TypeId`、`FunctionId` 和 `LocalId` 都由确定性分配器产生。每个节点保留源文件、起止字节、行号和列号。模块加载顺序采用稳定的深度优先顺序或排序后的导入顺序，不能用 map 的遍历结果决定诊断、符号或代码生成顺序。

HIR 保存已解析的类型、控制流、求值顺序、检查点和原生 ABI 信息。代码生成器只消费 typed HIR，不重新推断类型，也不通过字符串匹配猜测表达式类别。这样可以分别对 parser、checker 和 C emitter 做 seed/stage 差分。

诊断使用结构化中间表示。至少包含 code、severity、主 span、可选 notes、消息模板和类型化参数。人类可读文本和 JSON 都由同一个表示渲染。`--check --json` 继续作为编辑器协议。M0 保存当前 `version: 1` 的 golden files。协议字段、1-based 位置、路径规范、转义和排序一旦冻结，stage2/stage3 必须逐字节比较 JSON。新增 code 或 severity 时提升版本并同步修改 VS Code 解析器，禁止两个编译器对同名版本输出不同字段。

确定性输出采用以下硬规则。

- 类型定义、函数原型、extern、字符串表、模块和诊断按稳定键排序，或者保留稳定的源顺序。
- 不遍历随机 seed 的 HashMap 来生成 C、头部、诊断或缓存键。
- C 源和公开头文件不得嵌入当前时间、进程号、临时目录、绝对源码路径或对象地址。编译器自己的路径只出现在诊断协议允许的字段里。
- 符号名只依赖包身份、规范化模块路径、声明名和稳定哈希。
- 相同编译器、输入字节、选项、目标、Clang 身份和构建环境重复构建，应得到相同的 C、XTS 声明、JSON 和规范化二进制。
- 缓存键覆盖所有影响产物的输入，包括 stage 身份、runtime、编译器源码、工具链和链接输入。

stage 验证由独立于编译器“成功退出码”的脚本执行。每次 bootstrap 记录 seed 摘要、stage1/2/3 摘要、每一步的源码树摘要、生成 C 摘要、头文件摘要、check JSON 摘要、测试结果和耗时。stage2 与 stage3 的生成物、诊断、退出码和测试输出必须一致。发布门禁只接受 stage2/stage3 parity 成功的候选。

构建接口包含版本化包清单和首选声明式配置。确需逻辑时，使用 `.xts` 构建脚本，由编译器提供文件、目录、环境、spawn 和缓存 API。模块图、链接输入和目标选项先解析为结构化数据，再转换成 Clang 参数数组。bootstrap 自己也必须用这套构建接口生成 stage1，不能由 Cargo 的长脚本绕过 XTS 模块和链接语义。

### 4. 初始性能口径

性能验收分项记录自举、用户编译和运行时性能。M0 先采集 Rust seed 的 clean build 和增量 build 基线。下表给出首轮目标。XTS stage2 的完整构建和热缓存实测见[自举基准](../../bootstrap/README.md#2026-11-27-xts-原生构建基准)。

| 指标 | 测量方式 | 初始目标 |
| --- | --- | --- |
| Rust seed 源码构建 | 清空 target 后 `cargo build --release`，以及与一次编译器源码修改后的增量构建，记录 p50/p95 | 只建立基线，不作为自举成功条件 |
| seed 到 stage1 | 固定 seed、干净 stage 输出、包含 C 编译和链接 | p50 ≤ 90 s，p95 ≤ 120 s |
| stage1 到 stage2 | stage1 自编完整编译器，不使用产物缓存 | p50 ≤ 60 s，p95 ≤ 90 s |
| stage2 到 stage3 | stage2 自编同一源码，配置与上一步相同 | p50 ≤ 60 s，p95 ≤ 90 s |
| 冷启动 | 新进程执行 `xtsc --version`，以及一次空项目 `--check` | p95 ≤ 50 ms |
| 10k 行 cold check | 固定约 10k 行、50 模块，无缓存，只执行 `--check` | p95 ≤ 500 ms |
| 100k 行 cold check | 固定约 100k 行、多模块，无缓存，只执行 `--check` | p95 ≤ 5 s |
| 10k 行 cold full build | 无缓存，含 C 生成、Clang 和链接 | p95 ≤ 2 s |
| 100k 行 cold full build | 无缓存，含 C 生成、Clang 和链接 | p95 ≤ 20 s |
| 10k 行热缓存 | 内容命中，包含进程启动和输入校验 | p95 ≤ 100 ms |

参考环境至少记录 CPU、内存、OS 版本、Clang 版本、文件系统和电源策略。每个样本预热后至少测量 21 次，报告 p50、p95、最大值、峰值 RSS 和产物大小。10k 与 100k 语料必须固定并纳入版本控制。`--check`、完整构建和热缓存命中分别报告，不能互相替代。

当前单文件热命中 39.9 ms 中位、49.7 ms p95 只用于说明现有 cache 路径，不覆盖 10k 行编译或自举 stage 时间。

## Alternatives

| 方案 | 收益 | 代价与结论 |
| --- | --- | --- |
| 继续只维护 Rust 编译器 | 保持现有正确性、工具链和增量开发体验。没有语言扩张和双实现风险。 | 无法满足 XTS 自举这一硬目标。Rust 源码重编成本和 Rust 工具链依赖永久存在。只在自举目标被明确取消时成立。 |
| 保持 Rust 前端，直接改生成 LLVM IR | 有机会减少 C 文本和 Clang C 前端开销，更直接控制布局、ABI 和优化。 | 需要引入 LLVM 库、绑定和一套更大的后端测试矩阵。首个 XTS 编译器仍要处理另一套后端。当前 C11 路径已有测试和性能数据，先保留并在测得 C 生成或 Clang 为瓶颈后再评估。 |
| 一次性重写并丢弃 Rust seed | 表面上能最快减少日常 Rust 构建。 | 缺少可信引导、stage parity 和灾难恢复，无法区分编译器 bug 与自举污染。大型重写会同时引入语言、前端、runtime 和 backend 风险。拒绝这条路径。 |
| 先写 XTS 解释器，再用解释器运行编译器 | 可以用较小的宿主实现启动自举，语言扩张速度可能更快。 | 解释器本身仍是信任根，通常更慢，且需要额外实现对象、动态分派和 runtime。没有 seed/stage 校验时仍然无法证明编译器一致。只能作为调试工具，不能替代 M5 的构建边界。 |
| 改用另一个简化宿主语言实现 seed | 可能降低宿主源码构建时间。 | 仍需维护 XTS 编译器和宿主两套实现，信任根没有消失，还增加迁移成本。它不能替代 XTS 自举验收。 |

选择分阶段 seed 加三 stage 验证，因为它复用现有 C11 backend，允许逐模块移植前端，并把不可逆的大爆炸改动拆成可测门禁。直接 LLVM 和解释器方案保留为后续按测量结果评估的选项。

## Consequences

### 正面影响

- 编译器用 XTS 实现，后续工具可以检查、格式化和编辑编译器自身。
- 日常编译器开发最终不再依赖 Rust 源码重建，固定 seed 只保留为首次引导和恢复路径。
- stage2/stage3 parity 把自编确定性、诊断稳定性和 C 产物稳定性变成持续门禁。
- 语言、runtime、模块、构建和诊断能力会按自举实际需求落地，避免只增加边缘语法。

### 风险与控制

- **语言最小化与自举需求的冲突**。记录、enum、泛型和动态容器会扩大原本刻意收窄的语言。控制方式是冻结 M1 能力预算，只为编译器、runtime 和测试语料增加特性。完整 TypeScript 兼容、动态对象、闭包和 npm 语义不随之自动进入自举范围。
- **编译器复杂度快速上升**。自编编译器会同时引入 parser、类型系统、布局、容器和 C emitter。控制方式是保持字符、token、AST、HIR 和 codegen 的独立模块，先让 `--check` 完全对齐，再移植后端和缓存。
- **seed 升级期间的固定性**。M1 必须让 seed 理解新增 substrate，否则 stage1 无法编译。控制方式是把这次升级命名为独立 seed 版本，记录源码与二进制摘要，M2 开始后冻结，后续只通过完整 bootstrap 门禁更新。
- **双实现维护**。M2 到 M5 之间固定 Rust seed 负责恢复，Rust 工作区构建作为共同子集的差分参考。v19 起，新增用户语法可只实现于 XTS，验收必须覆盖固定 seed 和上一版 stage2 两条引导路线、所得 stage2/stage3 的相同产物和原生行为。编译器和标准库源码继续使用固定种子可编译的子集；如要在这两者使用更新语法，需要先按固定种子升级流程验收。
- **运行时依赖**。动态字符串、容器、文件、进程和分配器需要 libc 或平台层。控制方式是先限定 macOS arm64，再为 Linux 和 Windows 建立各自 ABI 与失败测试。平台差异集中在 runtime 和原生声明模块。
- **C 后端和 Clang 依赖**。自举后仍需要 C11 编译器、系统链接器和 C runtime，发布产物仍带有这些外部依赖。控制方式是在 bootstrap manifest 中固定 Clang 身份和链接输入，并把直接 LLVM 后端作为有测量依据的后续选择。
- **seed 可信性**。固定 SHA-256 只能证明使用了同一份 seed，不能证明 seed 本身安全。控制方式是保留可重编的 Rust 源码、锁定工具链、发布 provenance、在干净环境重建并比较摘要。stage2/stage3 相同也不能替代 seed 审查和功能测试。
- **性能和正确性回归**。更抽象的自编编译器可能比当前 Rust 二进制慢，也更难优化。控制方式是持续报告 seed、stage、冷启动、10k/100k、热缓存和峰值 RSS，任何宣称的加速都必须附对应工作负载。自举验收覆盖构建依赖路径改变，性能收益另行测量。
- **确定性脆弱点**。随机哈希、绝对路径、临时目录、链接器 UUID、locale 和并发遍历都可能破坏 stage parity。控制方式是稳定 ID、显式排序、路径归一化和固定工具链，并在不同 cwd、locale 和并发度下跑重复构建。
- **离线恢复**。没有预编译 bootstrap 产物的新机器无法从零开始。控制方式是发布受支持宿主的 seed 与已验证 stage2，保留离线包和 `seed -> stage1 -> stage2 -> stage3` 恢复流程。需要从源码建立完全新的宿主时，仍可能需要旧宿主工具链和相应 seed。

## Milestones

### 2026-11-26 首个实现闭环

`bootstrap/seed.lock` 和 `bootstrap/bootstrap.py` 已建立源码、归档、二进制、工具链校验与离线重建。`seed-v0` 保留新增记录语法之前的实现，`seed-v1-lexer-r2` 是支持词法器的候选版本。Rust seed 保留 Mach-O UUID，将其固定为产物内容派生值并重新进行 ad-hoc 签名。跨隔离源码目录的恢复随后使用完整二进制 SHA-256 比较和实际启动验证。

`compiler/lexer.xts` 实现独立词法器，`compiler/buffer.xts` 提供显式释放、检查与扩容的字节缓冲区，`compiler/platform.xts` 提供 libc 声明。新语言能力包括命名记录、值复制、嵌套字段、类型导入、记录 ABI、checked 整数转换、unsafe 指针转换、进程参数和目标大小查询。差分语料核对 token 值、位置、诊断与退出状态，另有 AddressSanitizer/UndefinedBehaviorSanitizer 验证。

通用所有权与借用、泛型 Vec/Map/Set、enum/match、Result、文件写入、进程管道、包系统、parser/checker 移植与 stage2/stage3 验证继续由后续里程碑处理。独立词法器的运行代表该模块闭环完成，整个 M1 和完整自举继续按下列退出条件验收。

### XTS parser 解析自举源码

`compiler/parser.xts` 复用 XTS lexer 和字节位置。验收覆盖导入、记录与判别联合、嵌套类型实参、原生声明、循环及循环控制。AST 节点通过缓冲区下标互相引用，子节点列表共用同一链接缓冲区。

`compiler/loader.xts` 在同一进程内复用 parser，沿 import 遍历自身项目。当前入口可达五个编译器源码和 `std`。模块按发现顺序分配 ID，以规范化路径去重，遍历栈由父模块 ID 维护。指回正在访问的模块时，诊断保留关闭环的 import 位置和完整环路。自举 loader 的 `std` 读取仓库源码，可通过 `--std` 指定路径。

`compiler/binder.xts` 复用内存模块图，建立各模块的声明和导出索引，解析命名导入、命名空间导入、类型名称与函数调用候选。以 binder 为入口已验证全部六个编译器源码和 `std`。诊断可定位到冲突的声明、不可见的导入或命名空间成员，以及未知或无效的类型引用。

`compiler/typecheck.xts` 消费已绑定的模块，解析类型标注、推导局部变量、为调用选择重载、检查判别联合收窄及自举所用的内建函数。差分用例比较 Rust seed 的提示、退出状态和诊断类别。独立的 XTS 检查器已通过自身源码与导入依赖的检查。完整语义和诊断差分继续按 M2 验收，代码生成和 stage 自编分别按 M3、M4 验收。

### M0 固定 seed 与 bootstrap 语料

范围包括冻结 `seed-v0`、保存源码和二进制摘要、建立 bootstrap 命令、记录当前 Rust 构建与用户编译基线，以及冻结诊断和 C 输出语料。

退出条件如下。

- 干净环境从固定 Rust 源码和 lockfile 连续构建两次，得到可比较的 seed 身份。若宿主元数据导致二进制不逐字节一致，必须先记录规范化规则并证明规范化只删除已知非语义字段。
- `bootstrap/seed.lock` 能验证源码、二进制、Rust、Clang 和目标身份。摘要错误时 bootstrap 非零退出。
- 当前 unit、CLI、unsafe、`.xts` 模块解析、对象、动态库、缓存和 `--check --json` 测试组成固定语料。
- 保存成功与失败的诊断 golden files，包含路径、位置、消息、提示和退出码规范。
- 保存 seed clean build、增量 build、单文件冷构建、单文件热缓存和当前 10k/100k 样本基线。
- 文档化 `seed -> stage1` 的首次 bootstrap 和回退步骤，并实际演练一次。

### M1 语言 substrate

范围包括动态字符串、可增长容器、分配器、记录与布局、enum/match、Map/Set、Result、文件、进程、模块与包、格式化与诊断、受限泛型，以及构建清单和链接输入。该阶段同时冻结能编译这套 substrate 的 `seed-v1`。

退出条件如下。

- 第 2 节能力表中的每一行都有正面测试、失败测试和 ABI 或错误语义测试。仅解析成功不算完成。
- `Vec<T>` 覆盖扩容、溢出、OOM 和释放。记录和 enum 覆盖嵌套、递归、布局和跨模块使用。泛型实例集合可稳定排序和去重。
- Map/Set 使用固定规则遍历，重复运行和不同进程环境产生相同顺序。
- 一个 `.xts` substrate 程序能读取多个源码文件，建立字符串与符号表，写出确定性 JSON，创建目录并原子写文件。
- 同一程序能通过无 shell 的 spawn 调用 Clang 或测试 helper，捕获 stdout/stderr、退出码和失败状态。
- `seed-v1` 能编译该程序。seed-v1 源码、lockfile、二进制摘要和工具链身份进入 bootstrap lock。
- 自举源码不使用 Rust helper、Cargo build script 或未声明的 native API。平台调用通过 `.xts` 原生声明和受审计 runtime 进入。

### M2 用 XTS 实现词法、语法和类型检查

范围包括 source manager、模块加载、lexer、parser、符号解析、type checker、hint 和诊断输出。stage1 本身仍由 seed 生成 C 并调用 Clang 构建，`--check` 验收不经过 stage1 的后端。

退出条件如下。

- XTS 前端支持 M1 substrate 和 v0.1 的 `.xts` 语法，模块循环、重复声明、导入解析和路径规则与届时固定的 seed 对齐。
- stage1 的 `--check --json` 在固定语料上与 seed 逐字段一致。路径按 bootstrap 工作区固定，位置继续使用 seed 的 1-based 行列计算规则。
- 成功、失败和推断提示的排序稳定。重复执行、改变 locale 和改变并发环境不改变输出。
- `--check` 不写原生产物，不启动 Clang，不依赖 Rust 类型检查器。
- VS Code 扩展能在不修改 parser 的情况下消费 stage1 输出。
- 10k/100k 行 check corpus 通过阈值测试并记录性能，未达到目标时不得宣称 M2 性能完成。

### M3 用 XTS 实现 C 后端和驱动

范围包括 typed HIR、C11 生成、C 头文件、XTS 声明输出、extern ABI、链接参数、构建清单、缓存、Clang 调用、错误传播和原子发布。Clang 继续作为宿主后端。

`compiler/codegen.xts` 已用带类型标注的 AST 生成 C11 可执行子集，覆盖标量、数组、只读和可写切片、记录、判别联合、固定布局值类及其构造和方法、UTF-16 字符串字面量、字符串拼接、模板插值和基本类型的 `.toString()`、指针、限定的 `asm` 空模板与 `nop`、标准输出及控制流。`bootstrap/verify_codegen.py --self-host` 在 macOS arm64 上比较生成器自身的 stage2 和 stage3 C 与二进制，再用自编产物验证生成程序。

`compiler/driver.xts` 已实现可执行、目标文件、动态库、C 源与头文件、XTS 原生声明、`run`、独立类型检查和编辑器命名空间补全。驱动使用 argv 调用 Clang，可显式启用 C/ABI 和目标文件缓存。前者跟踪源码模块图，后者跟踪预处理快照和 Clang 工具链，两者都跟踪运行中的编译器身份。`--incremental` 可为可执行文件和动态库复用单模块目标文件，并并行编译未命中的模块。模块缓存包含实际使用的调用原型和传递类型布局。验收用例中，被调用的签名或被引用的布局改变时，重编定义模块和引用方，兄弟模块和标准库直接命中。

分模块构建加载整个模块图，再按源码图校验 C/ABI 快照。命中时直接进入预处理。可执行文件和动态库每次链接。`bootstrap/verify_driver.py` 比较两代 C、可执行文件和自检 JSON，检查缓存命中、失效、与干净构建的一致性和回退。`bootstrap/verify_abi.py` 验证两代产物一致、C 端链接及加载、XTS 原生声明回读和链接，以及配套头文件的发布回滚。

退出条件如下。

- stage1 能生成当前支持的 executable、object、dylib、C source 和 XTS 声明，并覆盖 scalar、string、array、slice、pointer、unsafe、asm nop 和 C ABI 用例。
- 生成的 C 在相同 stage 和输入下逐字节稳定。没有时间、PID、绝对源码路径或未排序 container 遍历进入产物。
- C runtime 有独立摘要和版本。Clang 参数、额外对象、库和链接失败映射都有结构化测试。
- 构建缓存或在 bootstrap 时明确禁用的策略已由 XTS 驱动实现。缓存不能复用旧 stage 或旧 runtime 的产物。
- 现有 examples、CLI 测试、unsafe 测试和 C 调用方测试在 stage1 上通过。C/ABI 失败与 Rust seed 的语义一致。

### M4 stage2/stage3 自举

范围包括用 stage1 编译完整 XTS 编译器，再用 stage2 编译同一源码。此阶段冻结 compiler source 的行为基线。

`bootstrap/self_host.py` 已实测从固定 `seed-v3-switch` 离线引导，并使用已验证的 stage2 重新构建变更后的编译器源码。两种入口都比较 stage2 与 stage3 的 C、可执行文件、头文件、自检与错误诊断并运行样例，完成后写出带产物摘要、工具链和各步耗时的本地构建包。构建和复用均无需调用 Cargo 或 rustc。`verify_driver.py --bundle` 与 `verify_abi.py --bundle` 在该构建包上执行回归。

退出条件如下。

- `seed -> stage1 -> stage2 -> stage3` 在干净目录完成，不使用 Rust helper 参与 stage 编译。
- stage2 与 stage3 对编译器和测试语料生成的 C、C 头文件、XTS 声明、check JSON、错误消息、退出码和运行结果一致。
- 固定工具链下 stage2 与 stage3 的二进制摘要一致。若宿主链接器产生已记录的元数据差异，规范化比较只能删除该元数据，C/JSON/ABI 不得放宽。
- stage2 和 stage3 都通过完整功能、性能、缓存、文件错误、进程失败和回退测试。
- 任一 parity 失败都会使候选被拒绝并回到 seed 重建，不发布部分成功的 stage。
- bootstrap CI 保存所有 stage 摘要、工具链身份和比较报告。

### M5 去除常规 Rust 构建依赖

范围包括把已验证 stage2 设为常规 bootstrap compiler，发布下一版本，并将 Rust seed 降为独立的恢复和审计路径。

退出条件如下。

- 除 bootstrap/recovery CI 外，常规 build、test、release 和 VS Code 安装流程不调用 `cargo` 或 `rustc`。
- 干净机器可以使用发布包中的已验证 stage2 构建当前编译器。没有 stage2 时才走固定 seed 恢复路径。
- 发布包携带 stage2、stage3 parity 报告、seed 摘要、runtime 摘要、Clang 要求和源码摘要。
- 连续两次发布都能从上一发布 stage2 自编并通过 parity。
- 完整测试与性能验收通过。若未通过，保留现有 Rust seed 发布路径，不宣称去 Rust 完成。

## Acceptance

### Bootstrap 可重复性

- 固定 seed 的源码、二进制、Rust、Clang、runtime、compiler sources 和构建参数后，重复执行 bootstrap 得到相同 stage2/stage3 生成物摘要。
- 至少在一台干净 macOS arm64 环境和一条隔离 CI 工作区执行。第二次执行不得复用第一次的编译缓存来证明结果。
- seed 或 stage 摘要不匹配时命令失败，错误输出指出身份不一致和恢复步骤。
- `seed -> stage1 -> stage2 -> stage3` 的每一步都有独立日志、耗时和退出状态。缺少任何一步都不能发布。

### 确定性

- 同一输入重复构建至少 9 次，C、XTS 声明和 `--check --json` 的 SHA-256 全部相同。
- 在相同源码树内容、不同 checkout 绝对路径下运行规范化构建，C、XTS 声明和二进制产物保持相同。诊断 JSON 在把各自 workspace root 替换为 `<root>` 后，相对路径、位置、消息和排序保持相同。
- 改变 locale、临时目录、环境变量顺序和无关文件不影响输出。任何仍影响产物的环境变量必须进入缓存键和 bootstrap 记录。
- stage2/stage3 生成的 object 和 executable 在固定工具链下比较摘要。已知 Mach-O UUID 或调试元数据需要规范化时，规范化脚本和字段白名单必须进入仓库并有反例测试。

### 诊断和语言行为

- seed、stage2 和 stage3 对同一语料输出相同的 wire format、span、message、hint、排序和退出码。wire format 必须共享同一 version。协议尚未包含 code 或 severity 时比较现有完整字段。引入这些字段后，各 stage 必须升级到同一版本并逐项比较。
- 错误路径覆盖缺模块、循环、语法错误、未知类型、类型不匹配、越界常量、外部 ABI 不兼容、OOM、文件失败、Clang 缺失和链接失败。
- 每个 M1 能力有至少一个成功用例、一个边界用例和一个失败用例。runtime、C ABI 和 XTS 原生声明的组合由同一组测试覆盖。
- 编辑器在 stage1、stage2 和 stage3 下得到相同的诊断和 inlay hints。

### 回退路径

- 删除或损坏 stage2/stage3 后，固定 seed 能重新生成 stage1 并恢复到通过 parity 的 stage2。
- 损坏 seed、runtime、编译缓存或工具链身份时，bootstrap 拒绝继续，禁止静默使用上一次构建。
- 回退演练不依赖网络，使用仓库或发布包中保留的 seed 和受支持宿主工具链。
- seed 回退文档包含最后可信版本、摘要、目标、Clang 要求和验证命令。

### 性能验收

- 按第 4 节分别报告 Rust seed 构建、stage1 构建、stage2 构建、stage3 构建、冷启动、10k/100k cold check、10k/100k cold full build 和 10k 热缓存。
- 每个数字注明语料、目标、优化级别、Clang 版本、文件系统、机器和缓存状态。不同口径的数字不能合并成单个“更快”结论。
- M4 的初始目标是 stage1 不超过 p95 120 s，stage2/3 各不超过 p95 90 s。M5 发布前至少保留两轮连续基准，确认自编时间和用户编译时间没有未解释的显著回退。
- 当前 39.9 ms 热缓存结果不用于证明自举性能。任何宣传性结论必须有 10k/100k 和 bootstrap 数据支撑。

### 发布门禁

`bootstrap/verify_candidate.py` 将本机候选、上一版 XTS 和固定 seed 恢复包绑定到同一份验收报告。该入口核对引导记录、产物和冻结功能套件，并执行跨路径的重复构建。独立宿主、CI、完整性能记录和连续发布通过下列条件验收。 [本机候选验收](../../bootstrap/README.md#发布候选本机验收)

- stage2/stage3 parity、固定 seed 校验、完整功能测试、诊断 golden、回退演练和性能记录全部通过后才能发布自举版本。
- 常规发布不再构建 Rust seed。独立 bootstrap CI 继续从固定 seed 验证恢复链。
- 如果任一硬条件失败，保留最后一个可信的 XTS stage2 和 Rust seed。不得用热缓存命中、单文件样例或某个 stage 的局部成功替代整体验收。
