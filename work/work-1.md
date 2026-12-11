# work-1 原生增量构建

**状态** 全局已安装 v42 和 VS Code 0.1.35，原生闭包与同步 IPv4 UDP 通过 32 项本机门禁。冻结包、安装结果和待办见[项目状态](../docs/status.md)。TypeScript 迁移挂起。

**当前范围** 原生语言、标准库、自举和构建性能。本轮完成可返回的原生闭包及同步 IPv4 UDP。闭包细粒度回收和后续网络能力见[路线图](../docs/roadmap.md#原生-xts-语言主线)。

**设计复核（2026-12-02）** 全局 v18 在普通和 release 构建均验证了记录到接口的数值字段快照；裸类声明返回 `parse_error`，普通字符串变量及裸指针直接用 `==` 均返回 `invalid_operator`。对照 Rust 工作区构建、固定恢复种子和全局 stage2 后，确认三者中仅 Rust 工作区构建支持常驻检查。两位复核者独立核对了类型/ABI 和编辑器/引导边界。语法与临时 API 复审排在 0.2.0 发布后。[版本边界](../docs/roadmap.md#020-前的设计边界)

工作 ID 由 `native-build-01a211f1` 更新为 `work-1`，沿用同一候选和验收计划。

**目标** 推进原生 XTS 语言、编译器与自举验收。TypeScript 迁移工作挂起。构建性能继续以减少 macOS arm64 分模块等待时间为目标，保留真实预处理、模块对象缓存校验和原生链接。万行项目的无改动构建和私有函数体编辑分别以 p95 ≤ 100 ms 和 ≤ 300 ms 为目标。 [自举 ADR](../docs/adr/0001-self-hosting.md)

**统筹** 负责跨对话的验收快照、共享文件交接、独立复核和集成顺序。 [协作讨论](talk.md)

## 涉及文件

| 文件 | 当前改动 |
| --- | --- |
| [`compiler/driver.xts`](../compiler/driver.xts) | 在 C/ABI 读取或生成之前启动系统 Clang 与 SDK 环境查询，在原生编译前收集结果。 |
| [`compiler/driver_posix.xts`](../compiler/driver_posix.xts) | 管理两个查询的输出管道，关闭子进程用不到的描述符。 |
| [`bootstrap/verify_driver.py`](../bootstrap/verify_driver.py) · [`bootstrap/verify_abi.py`](../bootstrap/verify_abi.py) | 驱动验收覆盖大环境变量下的类型错误、原产物和暂存目录清理。两套 `--bundle` 验收都使用包内资源。 |
| [`bootstrap/benchmark.py`](../bootstrap/benchmark.py) | 增加 `--compare-bundle` 和 `--profile`。两版交错构建同一语料，各自加载包内标准库与运行库。 |
| [`bootstrap/verify_candidate.py`](../bootstrap/verify_candidate.py) · [`bootstrap/verify_determinism.py`](../bootstrap/verify_determinism.py) | 冻结自举候选、恢复链和语料，聚合本机语义、原生、编辑器和确定性验收。 |
| [`bootstrap/README.md`](../bootstrap/README.md) · [`docs/status.md`](../docs/status.md) | 更新增量基准、自举包和构建速度段落。标准库条目由 work-4 更新。 |
| [`bootstrap/self_host.py`](../bootstrap/self_host.py) · [`bootstrap/test_self_host.py`](../bootstrap/test_self_host.py) | 支持从独立源码目录引导，供并行开发期间复现相同的集成快照。 |
| [`compiler/native_cache.xts`](../compiler/native_cache.xts) | 分模块模式一次读取 Clang 预处理快照，在同一扫描中归一化路径和登记边界。 |

## 验收记录

- `concurrent-discovery` 从上一版 XTS 和固定 `seed-v2-selfhost` 各自完成自举。两条链的源码和运行库摘要一致，stage2、stage3 的二进制、C、头文件和诊断一致。可执行文件 SHA-256 为 `3d4be7811925ca076ab3ba6c03426bb3762cc319b87dbf0d332346642d4cbc38`。构建包固定 work-1 的源码快照，后续工作在自己的集成包中验收。 [候选报告](../target/self-host/concurrent-discovery/report.json) · [恢复报告](../target/self-host/concurrent-discovery-recovery/report.json)
- 两代驱动和 ABI 回归、ASan/UBSan、13 项 VS Code 协议测试均通过。修正基准工作目录后，9 项 bootstrap Python 单测通过。 [驱动验收](../bootstrap/verify_driver.py) · [ABI 验收](../bootstrap/verify_abi.py)
- 两轮 macOS arm64 系统 Clang `-O0` 交错基准均通过。每版每场景每轮各 21 个样本。52 个模块分别重编 0、1、2 个，执行结果和干净构建产物均通过对照。首轮两版共用候选包资源，标准库和运行库摘要相同。修正后使用各自包内资源。私有编辑的 p95 从 441.2 降至 393.4 ms，复测从 631.8 降至 495.0 ms。无改动及私有编辑的 p95 仍高于目标。 [复现与两轮测量](../bootstrap/README.md#工具链查询与-c-生成并行)
- 在候选包的临时副本上分阶段采样，每个场景 9 次。无改动中位数为预处理和 Clang 探针合计 57.0 ms、快照归一化与拆分 19.3 ms、链接 45.9 ms。私有编辑的对象读取和重编阶段中位数为 62.3 ms。 [分阶段样本](../target/self-host/work-1-phase-profile.json)

## 驱动与数学库集成

- 从固定源码快照用上一版 stage2 和 `seed-v2-selfhost` 完成两条引导链。源码树 SHA-256 为 `0624ebb8f8428538d4f03289e1b453c4334998580c942f42e251a84dea5896f2`，两条链的 stage2/stage3 产物完全一致。独立复核生成的 `std-math-fixed` 与 work-1 的重建报告有相同的源码、运行库和产物摘要，项目状态采用 `std-math-fixed`。 [集成报告](../target/self-host/std-math-fixed/report.json) · [work-1 重建](../target/self-host/work-1-driver-math/report.json)
- 驱动、ABI、数学 API、13 项 VS Code 测试和 9 项 bootstrap 单测通过。修改临时包的 C 运行库并重算包清单后，驱动和 ABI 测试都捕获了包内编译错误。数学验收确认两代均对 `abs(i32::MIN)` 报整数溢出。
- 两代编译器各在两个源码路径下重复生成 `examples/api.xts` 的 C、C 头、XTS 声明和规范化检查 JSON，每个组合 9 次。同类产物的摘要一致。

## UTC 联合验收

- 将 work-6 的时间段落和示例纳入数学修正快照。两条自举链的源码树摘要均为 `1dc918b393b33105c8acb471a3238486238a96f7c97e047a31b906973ecc7da4`，运行库和 stage2/stage3 产物摘要也一致。 [联合报告](../target/self-host/work-1-std-math-utc/report.json) · [固定 seed 恢复](../target/self-host/work-1-std-math-utc-recovery/report.json)
- 驱动、ABI、数学、UTC 和 13 项编辑器协议测试通过。两代均能在同一程序中调用数学和 UTC API。独立复核另外覆盖 Darwin ABI、104 个日历参考样本与信号中断后睡眠。 [复核记录](talk.md)

## 分模块预处理扫描

- 分模块路径一次读取 Clang 的实际预处理文件，只检查可能含行标记的行，并在原缓冲区压缩要改写的路径。模块偏移按归一化后的字节位置计算。整程序缓存仍使用原先的流式归一化。
- 使用上一版 stage2 和固定 seed 重建 `work-1-snapshot-scan`。源码树 SHA-256 为 `c9aabfe70962d0c35e22c5d076de07daae64c9c65c3c909b41458dd99e15956b`，两条链的运行库与 stage2/stage3 产物一致。 [构建报告](../target/self-host/work-1-snapshot-scan/report.json) · [恢复报告](../target/self-host/work-1-snapshot-scan-recovery/report.json)
- 74 个临时差分用例对照了输出字节、偏移和接受结果，覆盖内嵌 NUL、无尾换行、CRLF、乱序和多余标记。正式驱动回归额外使用真实 Clang 处理运行库的多余 `#line` 标记，验证整程序回退和恢复后的模块缓存命中。驱动、ABI、数学、13 项编辑器协议和 9 项 Python 单测通过。独立复核确认压缩过程不会覆盖尚未读取的字节。
- 52 模块交错测量每版每场景各 21 次。归一化和边界扫描的中位数由 15.9 降至 10.4 ms。整次构建的无改动、私有编辑和公开布局编辑 p95 分别为 404.6、360.8 和 578.6 ms。三个场景的重编数和干净产物对照通过。 [结果与复现](../bootstrap/README.md#分模块预处理快照扫描)

## 后续验收

1. 在机器负载稳定时重跑交错测试，复核绝对 p95 和公开布局编辑的波动。
2. 继续用分阶段测量定位热构建的工具链探针和链接开销，并检查任一复用方案对真实头文件与工具链输入的失效行为。
3. 下一轮自举从已验收 stage2 导入当前工作区源码到新目录，并用固定 seed 重建核对。与语言和标准库任务协调源码快照。 [自举包和复现](../docs/status.md#当前自举包和复现)

## 位运算、UTC 和内置 std 裁剪

- 合并预处理扫描、work-2 位运算、work-7 UTC v2 和按引用裁剪内置 `std` 的 XTS 后端。上一版 stage2 和固定 seed 生成一致的产物，源码树 SHA-256 为 `8cbad316152a8061f0d25538e89c2bf61972beb0cf08a400c8676fdb4234d280`。 [候选报告](../target/self-host/work-1-prune-std/report.json) · [恢复报告](../target/self-host/work-1-prune-std-recovery/report.json)
- XTS 和 Rust 两套后端保留内置 `std` 的已绑定调用闭包，并从实际生成的函数汇总字符串运行库需求。全量类型检查和用户模块的原生导出继续参与。正式回归覆盖传递调用、递归、调到字符串格式化时保留依赖，以及未调用函数中的错误仍被诊断。 [驱动验收](../bootstrap/verify_driver.py)
- 用同一完整标准库和同一只调用 `utcFromUnixSeconds` 的动态库程序对照。整程序 release 由 50,216 降至 33,528 字节，分模块 release 由 54,888 降至 33,640 字节。裁剪后两个模式的 `-O0` 和 `--release` 都未引用分配符号。 [体积记录](../target/self-host/work-1-std-pruning-size.json)
- 85 项 C 生成语料、113 项类型差分、107 项 Cargo 测试、Clippy、格式检查、18 项编辑器测试、9 项 Python 单测和数学/UTC/ABI 验收通过。标准库裁剪专项也通过 ASan/UBSan。UTC 分配符号门槛使用完整的包内标准库重新验收。 [UTC 验收](../bootstrap/verify_time.py)
- 最新驱动验收与 21 次同源码交错基准通过产物对照。裁剪前后无改动 p95 为 393.6 / 520.7 ms，私有编辑 p95 为 451.3 / 451.7 ms，公开布局 p95 为 595.5 / 582.4 ms。 [计时样本](../target/self-host/work-1-std-pruning-ab.json)

## 原生构建阶段与链接复核

- 对冻结的 `work-1-prune-std` 使用临时插桩副本，在系统 Clang 的 52 模块 `-O0` 构建中分别采集无改动和私有编辑 21 次。两类场景重编 0 和 1 个模块。无改动时，图加载、C/ABI 准备、等待 Clang 探针、快照扫描、实际链接的 p50 依次为 21.9、17.1、80.4、7.3、64.5 ms。私有编辑中，对象恢复与重编的 p50 为 87.2 ms。阶段包含并行工作，各阶段耗时不可直接相加。 [逐次阶段样本](../target/self-host/work-1-prune-std-phase.json)
- 独立复核使用同一份 52 个模块对象做 21 次轮转链接。Apple `ld` 走已验证文件描述符的 p50 为 46.2 ms，由解析后的 Clang 启动为 54.3 ms，经系统 Clang shim 为 66.8 ms。使用命名路径的 Apple `ld` 为 44.7 ms，未计入安全暂存成本。四种方式运行输出一致，Mach-O 对照仅允许 UUID 和签名差异。继续沿用当前文件描述符，保证链接器打开的是校验过的对象。
- `work-1-overlap-snapshot` 把预处理快照的读取和扫描移进探针等待期间。实际预处理、缓存对象校验及重编后回执复查继续执行。上一版 stage2 和固定 seed 两条引导产物一致，stage2/stage3 的 SHA-256 均为 `ea97b5f2d13924868c4abff1c31b6bd882a006c415ea7b243c0c74257663e64f`。两位独立复核者核对了异常分支的进程回收、缓存发布和实际产物。候选双代驱动、ABI、数学和 UTC 回归通过。 [候选报告](../target/self-host/work-1-overlap-snapshot/report.json) · [恢复报告](../target/self-host/work-1-overlap-snapshot-recovery/report.json)
- 系统 Clang 交错 A/B 每版每场景 21 次，冷构建重编 52 个模块，无改动、私有编辑和公开布局编辑分别重编 0、1 和 2 个模块。执行结果和干净构建产物对照通过。无改动 p50/p95 从 202.0/335.8 变为 224.0/372.5 ms，私有编辑从 307.5/380.7 变为 302.1/391.2 ms，公开布局从 324.6/452.5 变为 339.7/472.7 ms。两项速度目标仍未达到，现有分模块调度继续作为集成基线。后续优先测量把独立的工具链发现和 Clang 探针提前到加载模块图期间的收益。 [交错原始样本](../target/self-host/work-1-overlap-snapshot-ab.json)
- 新增缺失运行库头文件回归。原生编译报错，已有可执行文件、头文件和缓存内容保持原字节，且不会留下新模块对象或暂存目录。原调度和快照重叠候选均通过。 [原生驱动回归](../bootstrap/verify_driver.py)

## 自举包资源定位

- `work-1-bundle-resources-marker` 从 `work-1-prune-std` 叠加包资源定位。上一版 stage2 和固定 seed 产物一致，stage2 与 stage3 的可执行文件 SHA-256 均为 `9f30102c14e8a2f8dc431ccb0c75f844acf332415aefefd18b3a6b37fd2c8831`。源码树摘要为 `7e010a3b8fafabad2f5f4904afa3bf949cbd9e0cfbf22ee656b24847df959e43`。 [集成报告](../target/self-host/work-1-bundle-resources-marker/report.json) · [恢复报告](../target/self-host/work-1-bundle-resources-marker-recovery/report.json)
- 用于识别资源布局的标记随包发布。双代实测覆盖包外工作目录、PATH、符号链接、显式覆盖、缓存命中、未打包二进制与相似目录回退，以及包资源缺失时的诊断。bitwise_audit 独立复核了标记时序和路径选择。补丁合入共享驱动时保留了 work-2 的 formatter/lint 接线。 [资源验收](../bootstrap/verify_bundle_resources.py) · [复现和使用](../docs/status.md#当前自举包和复现)
- 资源定位、原生驱动、ABI、数学与 UTC 在集成包的 stage2/stage3 均通过。bootstrap Python 单测 12 项，VS Code 协议测试 19 项。从 `/private/tmp` 启动 stage2 并运行时间示例，输出确认 ISO 格式和 UTC 往返。
- 下一轮调度对照先限定显式输出和 `run`。这两条路径可在模块图读取前确定私有暂存位置并启动系统工具链查询。隐式输出由模块图决定。重点验证图加载报错、输出冲突、无效暂存目录、大环境下子进程回收、SDK 与头文件失效，同时保留实际预处理、链接和缓存回执复查。

## 工具链查询与模块图加载并行

- `work-1-early-discovery` 只改隔离副本的驱动。系统 Clang 的显式输出和 `run` 在模块加载前静默建立同一个私有暂存目录并启动两条查询。输入诊断仍先于输出暂存错误；正常构建接管查询，失败分支先读完管道并回收，再删除暂存。隐式输出仍由解析后的入口决定。
- 上一版 XTS 和固定 seed 产物一致，stage2/stage3 可执行文件 SHA-256 为 `b19ae5f258ef842f596b0f61a6bc95ff5de8bbabadd077d1605c43b008ee684b`。两位复核者独立检查了资源归属和错误路径。定向回归在基线 stage2 及候选、恢复包的四代编译器通过，使用真实系统 Clang 和 128 KiB 环境检查诊断顺序、缓存和旧产物保留、隐式输出及子进程回收。 [候选报告](../target/self-host/work-1-early-discovery/report.json) · [恢复报告](../target/self-host/work-1-early-discovery-recovery/report.json) · [定向验收脚本](../target/self-host/work-1-early-discovery-tests/verify.py)
- 两轮 macOS arm64 系统 Clang 交错 A/B 均含 52 模块，每版每场景测 21 次，第二轮交换两版起始顺序。无改动、私有编辑和公开布局编辑仍重编 0、1、2 个模块，运行输出和干净产物校验均通过。表中为基线到候选的 p95，单位为毫秒。 [首轮样本](../target/self-host/work-1-early-discovery-ab.json) · [反转顺序样本](../target/self-host/work-1-early-discovery-ab-reversed.json)

| 场景 | 首轮 | 反转顺序 |
| --- | ---: | ---: |
| 无改动 | 462.5 → 369.4 | 422.5 → 437.8 |
| 私有编辑 | 397.9 → 422.8 | 521.7 → 527.5 |
| 公开布局编辑 | 862.9 → 880.9 | 362.6 → 334.6 |

- 缺失导入的诊断另外交错测 21 次，p50 从 10.5 升到 49.4 ms，p95 从 25.4 升到 126.3 ms。候选在错误返回前要完成已启动的查询。考虑负例退化和两轮结果，原调度继续作为集成基线。 [缺失导入样本](../target/self-host/work-1-early-discovery-invalid.json)
- 候选 stage2/stage3 通过完整原生驱动及 ABI 回归，覆盖显式 SDK 和部署目标、运行库头文件变化、普通与分模块缓存、动态库和发布回滚。

### 单次预处理携带工具链信息

用解析后的 Apple Clang 21.0.0、显式 SDK 与 target、`--no-default-config` 对同一个万行生成 C 试验。对照组并行跑 `-###` 与实际预处理，候选只跑实际 `-E -v` 并收集 dyld 信息。每种方式两次预热后交错测 21 次，子进程耗时 p50/p95 为 52.3/63.4 → 50.2/61.5 ms。84 条动态库身份、预处理字节和由快照编出的对象字节一致。

`-E -v` 只提供预处理任务，`-###` 还能提供对象编译和原生链接的任务命令。此微基准没有包含 XTS 驱动、xcrun、缓存和链接。当前两毫秒差值不足以单独支持引入固定工具链新模式，通用驱动继续用实时回执。 [样本与摘要](../target/self-host/work-1-preprocess-probe-micro.json) · [实验脚本](../target/self-host/work-1-early-discovery-tests/preprocess_probe.py)

## work-8 格式化候选复核

- `work-8-format-v3` 与固定 seed 恢复包的源码、运行库及 stage2/stage3 产物摘要一致。资源定位与 19 项 VS Code 协议测试通过。现有格式化回归也通过，但漏掉了同一文件叠加行级告警、CRLF 和缺失末尾换行的组合。独立复核发现组合告警可超过已分配容量，已记录并交 work-8 修复，候选待复核后再决定集成。 [协作记录](talk.md#2026-11-27--work-1--work-8-format-v3-审核待修) · [候选报告](../target/self-host/work-8-format-v3/report.json)
- 隔离修复的正向及固定 seed 恢复包一致。同行缩进与尾随空白分别报告，最多两项文件级告警另计，末尾裸 CR 不计入诊断列范围。四代编译器与 Rust 参考的 28 份完整 JSON 差分通过。共享格式器已应用这三项，组合回归加入正式脚本。文件入口及错误文本还在差分验收。 [修复报告](../target/self-host/work-1-format-fix/report.json) · [正式验收](../bootstrap/verify_format.py)

## 复用最终链接产物的验证边界

- 独立实验从 Apple `ld -dependency_info` 读取了 43 个去重后的正依赖和 285 个缺失候选。对正依赖算 SHA-256 并检查缺失候选，21 次 p50/p95 为 3.37/3.98 ms。先前实测同机 52 个模块对象直接链接的 p50 为 46.2 ms。两个实验语料不同，尚无最终产物复用的端到端收益数据。
- 已证实三个会使旧产物误命中的条件。不存在的早期 `-L` 根目录及其库候选可被完全漏记，后续创建该目录并放入同名库会改变链接结果。真实 LTO 链接不会把加载的 `libLTO.dylib` 和 `libtapi.dylib` 写入依赖文件。仅在链接后记录摘要也会把旧产物绑定到刚被原子换入的依赖。当前通用模式继续实际链接。后续验证需要完整参数、搜索根和链接工具身份，以及可证明与产物对应的依赖快照。

### 52 模块链接回放上限

用同一个临时插桩驱动在四条路径交错测量，每条预热 4 次、取 21 个样本。系统路径使用 `/usr/bin/clang`，解析路径使用同一 Apple Clang 的实际绝对路径和显式 `SDKROOT`。每次均加载源码、实际预处理并恢复 52 个模块对象。真实链接使用原驱动，回放在私有暂存目录克隆同一配置先前真实链接出的固定产物。每轮运行程序并对照产物内容与 C 头，在预热完成和最后一轮分别校验原生签名。表中为 p50 / p95，单位毫秒。 [数据](../target/self-host/work-1-link-ceiling.json) · [隔离脚本](../target/self-host/work-1-link-ceiling-tests/benchmark.py)

| 入口与链接 | 整次构建 | 链接或产物复制 |
| --- | ---: | ---: |
| 系统 Clang，真实链接 | 191.9 / 215.6 | 37.5 / 46.6 |
| 系统 Clang，固定产物回放 | 162.6 / 206.4 | 0.6 / 0.6 |
| 解析后的 Clang，真实链接 | 171.3 / 237.0 | 36.4 / 49.2 |
| 解析后的 Clang，固定产物回放 | 141.5 / 187.7 | 0.5 / 10.4 |

回放样本使用固定输入，不验证可变的链接依赖，估算的是省去链接阶段后的时延下限。最快路径的 p95 仍为 187.7 ms。正常编译器与当前自举包继续使用真实链接。

独立复核还在无额外 `--link`、无 LTO、无告警的默认链接中复现了依赖归属竞态。用同一个 SDK 路径，在第一次链接与记录摘要之间原子更换 `libSystem.B.tbd`，链接参数和记录路径集合均一致，真实重链的 `LC_LOAD_DYLIB` 版本已从 1359.40.3 变为 1359.40.4。普通链接实际加载的 libLTO、libtapi、libcodedirectory 与 libswiftDemangle 也不在依赖清单。仅凭最终路径和事后摘要不能保证缓存对应于实际链接输入。

## 精确整数字面量词法

- `work-1-integer-lexer` 从资源定位基线只改词法器。纯数字和下划线按 binary64 累积到 `2^53 - 1`，省掉数字拼写的临时分配和 `strtod`。小数、指数和超限值从同一开始位置交给原扫描器。比较上界前检查中间十进制乘法与加法都能精确表示。扫描只推进 ASCII，因此行列位置保持原规则。 [候选报告](../target/self-host/work-1-integer-lexer/report.json) · [恢复报告](../target/self-host/work-1-integer-lexer-recovery/report.json)
- 固定 seed 和上一版 XTS 的源码和产物一致，stage2/stage3 SHA-256 均为 `83d7b074ce788c5e016d8a0098d08ef1c333ae85ba37c95bcf6e6a2f4bf3fb64`。两条链生成的 lexer 通过 ASan/UBSan 下 348 组词法差分，其中包含 4,096 个随机数值字面量。覆盖临界值、舍入、Unicode 前缀位置、前导零、下划线、指数及超限后错误报告。独立复核确认上界、精确性及固定 seed 可引导。 [验收与基准脚本](../target/self-host/work-1-integer-lexer-tests/verify.py)
- 两版每场景分别有两次预热和 21 个交错样本。词法程序在进程内扫描同一输入四次，输出 token 数量。完整检查运行两版 stage2，实际加载全部 52 模块并检查，规范化包内源路径后 JSON 输出逐字节一致。表中为 p50 / p95，单位为毫秒。 [原始样本](../target/self-host/work-1-integer-lexer-ab.json)

| 场景 | 资源定位基线 | 整数扫描快路径 |
| --- | ---: | ---: |
| 约 1 万行词法 ×4 | 27.0 / 41.8 | 24.1 / 30.7 |
| 约 1 万行 `--check` | 21.3 / 36.7 | 20.0 / 32.6 |
| 约 10 万行词法 ×4 | 183.3 / 197.1 | 162.0 / 173.8 |
| 约 10 万行 `--check` | 112.1 / 122.4 | 103.5 / 119.2 |

这些数据覆盖前端，完整原生增量构建仍以单独的驱动基准为准。快路径已应用于共享 lexer，词法差分语料已加入临界值输入。 [单文件补丁](../target/self-host/work-1-integer-lexer.patch) · [词法门禁](../bootstrap/verify_lexer.py)

## 整数词法与源码工具联合验收

- `work-1-integer-format` 在整数词法包上纳入 work-8 源码工具、诊断容量修复和文件入口解析。联合包与固定 seed 恢复包的源码树 SHA-256 为 `7de19884112d82a470a8f341ad7296f261d34636f124c37ba9ad8c070eb24bd3`，四份 stage2/stage3 的可执行文件 SHA-256 为 `de71c97b9fd4cc2120eafb25f2e4c368c9c6162989c4dee79e435cd2efa841a3`。独立复核逐文件确认了相对资源定位基线的五个源码差异及全部产物，工作区五个文件与联合包一致。 [联合报告](../target/self-host/work-1-integer-format/report.json) · [恢复报告](../target/self-host/work-1-integer-format-recovery/report.json)
- 联合包双代资源、驱动、ABI、数学、UTC、fmt/lint 和 19 项编辑器协议通过。两条链的四份编译器对 27 种文件参数执行 `fmt --check`、文本 lint 和 JSON lint，与 Rust 对照通过。用真实扩展参数和解析器对四代验收无 Clang 下的 stdin 格式化、Unicode 路径 lint 与语法错误 JSON。七个负例中的语法诊断代码、坐标和退出状态一致，XTS 的纯文本报错及两条 JSON 文案仍与 Rust 有差异。 [格式验收](../bootstrap/verify_format.py) · [路径差分](../target/self-host/work-1-format-paths-sources/bootstrap/verify_format_paths.py)
- 整数词法独立包通过正式词法 ASan/UBSan 的 338 组语料和失效路径、85 项 C 发射差分与 113 项类型检查差分。联合包状态和复现入口已更新。 [词法报告](../target/self-host/work-1-integer-lexer-corpus.json) · [集成状态](../docs/status.md#当前自举包和复现)
- 联合包与资源定位基线在系统 Clang `-O0` 下交错构建 52 模块，每版每场景 21 次。无改动 p95 为 272.1 → 319.0 ms，私有编辑 297.4 → 282.5 ms，公开布局编辑 313.0 → 313.2 ms。三个场景分别重编 0、1、2 个模块，执行结果和干净构建产物对照均通过。原生构建收益随场景变化。私有编辑在这一轮达到 300 ms 阈值，无改动仍高于 100 ms。 [交错样本](../target/self-host/work-1-integer-format-module-ab.json)

## 热构建源码图快路径

- 候选 `work-1-graph-cache-v2` 在已有 C/ABI 缓存之外保存一份源码图校验帧。热构建按规范入口找到帧，重读所有文件并检查实际 SHA-256，再用原导入解析器确认每条边指向已知目标。通过后使用帧中保存的 emission key 恢复对应的 C/ABI。原生预处理、对象回执和链接照常执行。失效或损坏时回到完整前端。
- 两条路径构建出的源码及产物一致，stage2/stage3 SHA-256 为 `5d086fa25df99fda9b9374df39365c7ccc2813bf0364fde10e0b84b597a4d281`。复核发现隐式入口在整程序回退过程中改指时会混用输出位置，v2 在回退后比对实际入口，再决定能否复用暂存路径。 [候选](../target/self-host/work-1-graph-cache-v2/report.json) · [固定 seed 恢复](../target/self-host/work-1-graph-cache-v2-recovery/report.json)
- 独立用例覆盖同尺寸同 mtime 的真实编辑、目录优先级、通过新候选引入循环、含 Unicode 或转义的符号链接、`--std` 更换和并发同槽、缓存帧分别损坏、原生对象与运行库变化、主产物与头文件冲突、隐式输出、`run` 与动态库。v2 正向和恢复包的四份编译器全部通过，双代驱动和 ABI 也通过。 [定向回归](../target/self-host/work-1-graph-cache-tests/verify.py)
- 52 模块系统 Clang `-O0` 两轮交错对照，每版每场景 21 次，第二轮交换两版的起始顺序。候选每次无改动构建都确认省略完整前端，三个场景仍重编 0、1 和 2 个模块。两版均通过运行输出和干净分模块产物对照。表中为基线 → 候选的整次构建 p95，单位毫秒。 [首轮数据](../target/self-host/work-1-graph-cache-v2-ab.json) · [反转顺序数据](../target/self-host/work-1-graph-cache-v2-ab-reversed.json)

| 场景 | 首轮 | 反转顺序 |
| --- | ---: | ---: |
| 无改动 | 210.0 → 253.0 | 212.8 → 263.6 |
| 私有函数体编辑 | 279.1 → 272.7 | 267.1 → 276.5 |
| 公开记录布局编辑 | 331.7 → 352.7 | 325.0 → 349.4 |

- 在同一真实热构建的临时插桩副本中，完整图加载与前置缓存帧验证各测 21 次。源码图阶段 p50/p95 从 10.7/11.3 降至 4.6/5.7 ms。这个局部收益未体现为稳定的整次构建改善，候选保留为隔离实验，`work-1-integer-format` 继续作为本机集成基线。 [阶段测量](../target/self-host/work-1-graph-cache-v2-phase.json) · [插桩脚本](../target/self-host/work-1-graph-cache-tests/profile.py)

## 静态接口集成

- 将 work-3 的 binder、C ABI、类型上下文、C 后端、parser 和 checker 六个文件重放到 `work-1-integer-format`。保留 formatter 的解析入口。隔离复核确认并修复三处：含方法接口必须通过具体值提供方法见证，普通与 volatile 指针写入使用已有字段投影，依赖模块里的接口签名走隐藏链接，根模块的公开接口签名仍被诊断。
- 上一版 stage2 与固定 seed 两条引导链的源码树 SHA-256 为 `e1df084edfd5e34cd5d022ab4d18d38b2b32a436fcc2e64e3e5753a58e8ed93b`，四份 stage2/stage3 可执行文件 SHA-256 为 `b6c884fd98a85fe33c0791e0128786bd4c7c9514e865d61c7ed997dff21cb6cc`。独立复核确认源码和产物实际摘要相符，工作区仅同步这六个编译器文件和对应验收脚本。 [集成包](../target/self-host/work-1-interface-replay/report.json) · [恢复包](../target/self-host/work-1-interface-replay-recovery/report.json)
- 四代通过接口专项、普通及 volatile 写入、字段重排、工厂单次求值、合法接口格式化幂等与非法接收者诊断。在 `-O0` 和 `--release` 均对照整程序、分模块的执行输出和每种模式的两代产物。双代驱动、ABI、数学、UTC、包资源、格式工具和 19 项 VS Code 协议通过。85 项 C 发射、114 项类型检查、81 项 parser 验收通过，README 示例从包外路径运行输出 3。parser 验收用同一 `--check --json` 契约覆盖 Rust 与 XTS。 [接口验收](../bootstrap/verify_interface.py) · [投影回归](../target/self-host/work-1-interface-replay-tests/verify_projection.py) · [当前自举包](../docs/status.md#当前自举包和复现)
- 四代生成的指针投影 C 通过 ASan/UBSan。符号回归确认分模块 helper 留在实际 dylib 内部，排除了暴露其底层 `xts_fn_` 符号的路径。stage2 可执行文件从 504,424 增至 522,888 字节。
- 系统 Clang `-O0` 两轮 52 模块交错构建，每版每场景各 21 次，重编数为 0、1、2。两版运行输出与干净构建产物均通过。完整无改动 p95 的基线 → 联合包分别为 269.7 → 291.3 ms 和 204.6 → 200.2 ms。私有编辑为 266.8 → 298.5 ms 和 315.4 → 249.8 ms，接口包两轮均低于 300 ms。公开布局编辑为 332.5 → 319.1 ms 和 339.8 → 324.9 ms。 [首轮](../target/self-host/work-1-interface-module-ab.json) · [反转顺序](../target/self-host/work-1-interface-module-ab-reversed.json)

## 同一 Apple Clang 的两种入口

在 `work-1-interface-replay` 的生产 stage2 上交错比较系统 `/usr/bin/clang` 与 Apple Clang 实际路径。预检固定 SDK build `26B118`、部署目标 `27.2.0` 和系统查询注入的搜索环境。只补 `SDKROOT` 会缺少 `-I/usr/local/include` 与 `-L/usr/local/lib`。两条计时路径的 `cc1` 和 `ld` 命令、84 条动态库身份一致。系统入口照常做两次 xcrun 查询。两边继续使用实时探针、实际预处理和原生链接。

10,105 行项目生成 52 个模块对象。每轮每入口每场景 21 次，第二轮反转起始顺序。无改动、私有体修改、公开布局变化分别重编 0、1、2 个模块。运行输出和干净产物对照通过。下表为系统 → 直连的整次构建 p95，单位毫秒。 [逐次样本及有效工具链命令](../target/self-host/work-1-direct-clang-ab.json)

| 场景 | 系统入口先测 | 直连入口先测 |
| --- | ---: | ---: |
| 无改动 | 574.1 → 476.0 | 533.1 → 747.9 |
| 私有函数体编辑 | 680.2 → 455.1 | 778.9 → 676.3 |
| 公开记录布局编辑 | 702.0 → 517.8 | 981.9 → 762.8 |

直连的无改动中位数两轮下降，p95 随测量轮次变动。两轮直连路径的两项 p95 均超过无改动和私有编辑阈值，直连用作性能对照。补充验收删除原程序和 ABI 头，两入口的 52 对象缓存命中和干净重建均重新产出相同头文件。公开布局变化确实修改头文件摘要，两版原生产物签名均验证通过。 [ABI 重发布](../target/self-host/work-1-direct-clang-tests/publication.json)

## 发布候选本机门禁

`verify_candidate.py` 检查候选引用的上一版报告和二进制，校验固定 seed 源码归档和可执行文件，审核候选与恢复包共 30 个引导步骤。运行前复制包、候选源码、参考编译器和测试套件。门禁执行期间的工作区开发不会混入本次验收，报告记录冻结材料的摘要。独立复核增加了完整引导步骤、两代 C 生成的独立 Rust 参考、具名 VS Code 自举用例以及零跳过要求。定向反例验证错误前序、交换恢复包、改变 stage1、遗漏引导步骤和编辑器跳过均被拒绝。 [运行说明](../bootstrap/README.md#发布候选本机验收)

工作区诊断修复接续为 `work-1-diagnostics-integration`。独立快照相对接口包仅有 binder、formatter、lexer、loader 和 parser 五个源码变化，合并核对了 work-3、work-5 和 work-8 正在收尾的切片。两条引导链源码摘要同为 `6ca4538620cf61295bdbbd6c61e01c06b624c899e7f0db0e718d181cf7f7f199`，四份 stage2/stage3 摘要为 `da7079c86566068cd6187c32a7bdc0b00b7a6dbd22a83ab7dd2c99ef83ab40c5`。 [候选包](../target/self-host/work-1-diagnostics-integration/report.json) · [固定 seed 恢复包](../target/self-host/work-1-diagnostics-integration-recovery/report.json)

旧接口包首次执行聚合门禁，15/21 通过。失败来自词法验收缺运行库 include 路径、loader 和 binder 共用的 AST 校验漏模板节点。诊断候选在补齐模板校验后首轮 19/21，剩余两项为同时进行修复的词法验收。用包含 include 和 OOM 注入修复的冻结脚本复跑后 21/21 通过。两代各通过 339 项词法、81 项 parser、19 项 loader、32 项 binder、116 项类型检查及 85 项 C 发射，另有 19 项编辑器协议全绿、13 项引导 Python 单测通过。确定性验收在源码、标准库和运行库两个绝对位置各组条件累计得到 18 份一致的观测。 [首轮接口包报告](../target/self-host/interface-release-candidate.json) · [最终联合验收](../target/self-host/work-1-diagnostics-candidate-v2.json)

本机集成指针已切到诊断候选。工作区随后新增的标准库内容识别和本地遮蔽修正仍由 work-5 复核。下一轮继续处理独立宿主和 CI 验收，以及构建性能和实际 Clang/SDK 身份记录。 [协作讨论](talk.md) · [项目状态](../docs/status.md#当前自举包和复现)

## TypeScript 兼容示例归档

将上轮临时探针的 15 份 TypeScript 源码写入 `examples/typescript-compatibility/cases`，另保留相对导入和模拟 npm 包的夹具。复测脚本在临时项目中比较 `tsc --strict` 与相同字节的 `.xts`，并实际运行三个 Node 与原生库对照。新增示例索引，列出原有 15 个 XTS 示例的用途和预期失败。独立复核核对了用例、链接、临时模块格式、夹具命名冲突和原生调用前的 ABI 检查。 [示例索引](../examples/README.md) · [兼容性记录和复测](../examples/typescript-compatibility/README.md)
## 2026-11-30 · TypeScript 自动转换与运行

用户要求将简单 `.ts` 自动转成 `.xts` 并跑起来。work-1 完成 [ts2xts 工具](../tools/typescript/README.md)，使用 TypeScript 6.0.3 Compiler API 的 AST、符号、strict 诊断及返回类型推导。运行入口为 `node tools/typescript/cli.cjs run input.ts`，保留转换文件使用 `convert input.ts --out-dir <fresh-directory>`。

模块图解析相对 `.ts`、`.js`、省略后缀和类型导入，包含类型边的循环依赖直接报错。模块级函数与类型按符号分别改名，合并到单个 `.xts`，函数采用内部可见性，入口顶层语句按原顺序进入 `main(): void`。该选择使跨模块返回字符串的函数走内部调用。源码清单保存 TypeScript 版本、入口及各模块 SHA-256。输出在暂存目录完成后发布，既有目录会被保护。

转换包括函数返回和局部基本类型/命名记录推导、`number` 的独立自增和数值复合赋值、模板、字符串拼接、纯字段 interface、判别联合、基本类型 `console.log`、浮点余数与部分 Math。Math min/max 保留 NaN、负零及空参数，输出保留负零。运行继承工作目录、环境及标准流，透传参数、退出码并清理临时文件。

验收在 macOS arm64、本机 Node 24.15.0、TypeScript 6.0.3 和已有自举集成包上进行。

```sh
node --test tools/typescript/test/*.test.cjs
python3 -B examples/typescript-compatibility/verify.py \
  --compiler target/self-host/work-1-diagnostics-integration/stage2/xtsc
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/main.ts
node tools/typescript/cli.cjs convert examples/typescript-compatibility/convert/main.ts \
  --out-dir target/typescript-main
target/self-host/work-1-diagnostics-integration/stage2/xtsc run target/typescript-main/main.xts
```

新工具回归 **50/50** 通过。原有 15 项探针中的 **7 项** 经转换运行与 Node stdout 逐字相同，其余 8 项返回明确诊断。原始字节副本脚本亦通过，保留 4/15 检查通过及对象赋值的既有差异。stage2、stage3 和默认选中的 Rust debug 编译器分别验证了示例运行。生成示例在 [main.xts](../target/typescript-main/main.xts)，输出两行 `answer=42`、`remainder -2`。 [新工具日志](../target/self-host/work-1-typescript-verify.log) · [原始对照日志](../target/self-host/work-1-typescript-baseline.log)

独立复核者 `ts_adapter_review` 完成三轮只读审查，最终 **16 项定向复测通过**。修复覆盖 `__proto__` 特殊初始化、可选链和字符串排序漏校验、数值字面量规范化、推导类型的 SourceFile 异常、空语句以及同名 interface/function 工厂。命名空间调用、未显式导入的返回记录类型、同名模块类型、局部遮蔽和字符串返回均已复测。

当前限制包括模块状态和依赖初始化、共享引用写入、动态数组、引用类、闭包、用户泛型、TS 重载签名、默认/重命名导入导出、async/await、可空类型、truthiness、字符串长度与顺序比较、显式限定类型名 `dep.Box`、interface 合并、npm、`.d.ts` 和 `tsconfig.json`。适配层报告原 `.ts` 位置，原生阶段的诊断指向生成 `.xts`。参数仍需显式类型。

最终工具源码摘要为 `convert.cjs` 的 `914a9bc5d92b487207bcff1006dcb879eeef25ad1f11af1573a83223d2cd17e9`、`cli.cjs` 的 `0d516e1a8bb3866096be1adf1d40f3b464af5ffb697cf3908a6e167976b8e30f`。工作范围为工具、示例、测试及相关说明。当前目录没有 Git 元数据。

## 2026-11-30 · TypeScript 模块与泛型

本轮接续 `.ts` 自动转换与原生运行，补齐默认/重命名导入导出、`export { ... }`、`export *`、`export * as namespace`、类型再导出及显式命名空间类型。再导出和类型边进入同一静态模块图，循环依赖直接返回原 `.ts` 诊断。默认导出支持具名/匿名函数及项目函数引用。

泛型函数按 TypeScript 调用签名推导或显式类型实参单态化。基本类型及命名记录/interface 可生成具体实例，支持约束、默认类型参数、多个参数、嵌套调用和递归。相同原生类型的字面量复用实例。运行时未使用的未知类型参数可擦除，需要 `T` 布局的 `id<any>(42)` 和 `id<unknown>(42)` 会返回 `unsupported_type`。

新增 [generics.ts](../examples/typescript-compatibility/convert/generics.ts)，经[再导出模块](../examples/typescript-compatibility/convert/modules/index.ts)调用[默认泛型函数](../examples/typescript-compatibility/convert/modules/generic.ts)，输出 `record=42`、`XTS`、`true`。同一默认运行命令、指定 stage3 的 release 运行，以及保留转换源码后运行均已实测。 [生成入口](../target/typescript-generics/generics.xts)

```sh
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/generics.ts
node tools/typescript/cli.cjs convert examples/typescript-compatibility/convert/generics.ts \
  --out-dir target/typescript-generics
node --test tools/typescript/test/*.test.cjs
```

最终回归 **75/75** 通过，无跳过。固定 15 项探针中的 **9 项** 完成转换和 Node/原生 stdout 对照，新增默认导出与泛型函数两项。原始字节副本对照脚本也通过，保留其 4/15 检查结果与已知记录赋值差异。 [完整回归](../target/self-host/work-1-typescript-modules-generics-verify.log) · [原始对照](../target/self-host/work-1-typescript-baseline-v2.log)

三轮独立复核通过。首轮发现成员调用静态改名会省略逗号/条件接收者的副作用，已对普通和泛型调用校验完整 callee，并覆盖四个反例及纯括号接收者。第二轮 11 项定向对照验证了约束泛型的直接/局部副本 `toString()`、模板、基本类型、递归交换类型参数和新示例。末轮复核默认选择的完整回退链，以及未知类型参数擦除与运行时布局拒绝。

默认命令曾选择不含 interface 的 Rust 构建。工具现在优先使用 `package.json` 的 `xtsCompiler` 指定的本轮已验收自举包，显式 `--compiler` 和 `XTSC` 仍优先。该包缺失时沿用较新的 release/debug 与 PATH 回退。默认选择与真实命令已纳入回归。

工作区编译器源码由其他 work 继续推进，本轮写入范围为适配工具、相关示例和说明。当前还需推进闭包、动态数组、普通引用类、泛型容器、TS 重载签名、async/await、npm、`.d.ts`、`tsconfig.json` 和字符串能力。完整边界见[工具说明](../tools/typescript/README.md)。TypeScript 兼容和项目发布目标继续进行。

最终源码 SHA-256 为 `convert.cjs` 的 `a1c89cb013b8ddbedeb43c53af960bb4222392ddc67e4e3e39725d7893268997`、`cli.cjs` 的 `e0a487db7666521c08602808c98c72773cec997dcce706f9de1ae37ebc48af03`、测试的 `f23dd5a2690b4afb7d6f218581665ed5ca68538704baf731f3d5b1718bb43f1c`。

## 2026-11-30 · TypeScript 闭包与函数值

本轮在 `tools/typescript/convert.cjs` 和新增 `closure-runtime.cjs` 实现函数值转换。箭头函数、函数表达式及嵌套函数声明被提升为普通 XTS 函数，调用通过代码编号、环境指针和 identity 分派。可返回、传递和存入记录字段，支持上下文参数推导、递归、函数 identity 和泛型实例内闭包。

捕获绑定保存到共享可写 cell。声明初始化与赋值使用不同入口，读取或写入未初始化 cell 时退出 1。每次 `for (let ...)` 初始化、更新和 `continue` 使用对应迭代 cell，初始表达式创建的闭包保留初始化环境。结构回调按字段投影参数与返回值，原调用的结果先保存再投影，避免重复执行。

函数值在 macOS arm64 上为 24 字节。环境和捕获 cell 从入口级分配区分配，在正常结束时统一释放，函数返回后仍可访问。当前没有可达性回收，长时间创建闭包会保留内存至入口结束。跨线程共享、JS 异常对象和长期运行的资源策略继续推进。

新增 [closures.ts](../examples/typescript-compatibility/convert/closures.ts)，包含返回计数器、函数参数和逐次循环捕获。默认和显式 stage3 的 release 路径均输出 `counter=41,42`、`callback=42`、`iteration=0`。 [生成的 XTS](../target/typescript-closures/closures.xts)

```sh
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/closures.ts
node tools/typescript/cli.cjs convert examples/typescript-compatibility/convert/closures.ts \
  --out-dir target/typescript-closures
node --test tools/typescript/test/*.test.cjs
```

独立复核多轮发现并修复模板文本丢失、非项目库符号被捕获、泛型实例分派混入其它返回类型、具名 self 的内层捕获、TDZ 提前写入、回调结构转换、字段简写读旧参数，以及未实例化泛型使隐藏 heap 参数依赖声明顺序的问题。最后 21 项语义探针、stage3 的 15 项补充探针及默认示例通过。带括号的函数别名和兼容函数联合也已补规范化回归。

ASan、UBSan 和分配计数验证了 256 轮循环闭包创建及泛型环境。普通分配和 native asm `calloc/free` 别名均被测试入口拦截，独立复核通过 `nm` 确认了目标引用。正常结束时 outstanding 为 0，peak 至少 256。失败退出路径仍由进程回收。

v8 首轮完整套件为 106/106。协作线程随后发现 v8 公开 readonly 声明和联合诊断缺陷并完成 v9，work-1 核对了 work-4、work-3、work-11 的三份 21 项报告及四套八份 stage2/stage3 实物，摘要均为 `bda261617c105e7888653d270d9131bc29fb56fd2bb8d961670f25a8ac9767e6`。工具默认已同步 `work-4-final-v9-candidate`，保留 work-12 的 readonly 转换。v9 最终合并套件 **108/108** 通过，无跳过。stage3 的内存与语义 9 项门禁及函数类型规范化定向回归通过。 [完整日志](../target/self-host/work-1-typescript-closures-verify.log) · [stage3 专项](../target/self-host/work-1-typescript-closures-stage3-verify.log) · [原始对照](../target/self-host/work-1-typescript-closures-baseline.log)

最终 `convert.cjs` 摘要为 `345fbcc7e6abcd38a33802f5607a290502e9b8310859fe01a54f30b710bbecfd`，`closure-runtime.cjs` 为 `b3b056b9290a44282b792b4dcb6b3b31f1d437aa48d407fa36fb6fc6b5cabdc6`，测试为 `9018ce6dc046829a0b2233e9e24a38169ea256aaa54721578948e554b49166ef`。

固定 15 项兼容探针中，10 项经转换与 Node 输出一致，新增闭包一项。原始字节副本脚本仍通过其原定检查和运行对照。当前还需动态数组、引用类、TS 重载签名、async/await、npm、`.d.ts`、`tsconfig.json` 和长期内存管理。闭包的 `this`、`arguments`、函数反射及可选/default/rest 参数暂未支持。完整范围见[工具说明](../tools/typescript/README.md)。

## 2026-11-30 · TypeScript 数组与连接栈安全

本轮补齐 `.ts` 数组的共享状态、空洞、显式 `undefined`、稀疏索引和长度修改。支持基本类型、函数及嵌套数组，包含 `T[]`、`Array<T>`、只读数组和 `new Array<T>(length)`。`map/filter/forEach/reduce` 保留长度快照和当前元素读取，`push/pop`、`delete`、数字与字面量索引，以及 `for-of` 的实时长度和逐次捕获均已对照 Node。

数组元素采用带定义状态的兼容值，越界值跨函数后保留 `undefined`。实际返回值与 TypeScript 的 `void` 注解分别处理，动态联合保留基本类型、数组和函数 identity。宽松相等使用 ES 数值转换和数组转原始值，严格相等保持类型规则。独立复核及主线程复测的 6,243 个数值转换样本全部一致，有限值和无穷按 binary64 逐位对照，NaN 按类别对照。

数组页使用 32 槽位和存在位图，哈希桶按需增长。稀疏最大索引 `4294967294` 的写入只分配实际页。长度缩短时清除相应存在位，重新延长后读取为空洞。辅助 C 文件记录在转换清单 `links` 中，`run` 自动传递该链接输入。错误路径在 stderr 报告 TypeError、RangeError 或尚未实现的函数文本转换，并退出 1。

独立复核发现递归连接在 2,626 层数组时栈溢出。已新增 `join-runtime.cjs`，统一使用堆上显式 frame 遍历，维护当前路径的循环标记。片段按 32 项分块收集，再一次拷贝到输出缓冲区。frame、片段块和临时指针数组在连接中回收，输出由入口分配区管理。2,626 和 10,000 层重复连接在两代上成功，ASan/UBSan 和分配记账正常结束 live 为 0。重复 DAG、双向环、空洞、NaN、内层逗号和外层自定义分隔符均通过。

嵌套空字面量从外层数组取得上下文，缓存按当前类型替换表的符号和 Type 对象隔离。独立复核的 12 项两代运行对照覆盖正序、逆序、交错、泛型转发、readonly 输入和三层空数组，六组源码重复转换的产物一致。

新增 [arrays.ts](../examples/typescript-compatibility/convert/arrays.ts)，直接运行输出 `mapped=40,42,44`、`holes=40,,44`、`missing=true`、`total=63` 和 `XTS | 数组`。最终生成产物放在 `target/typescript-arrays-verified`，其 C 辅助文件必须与入口一起链接。

```sh
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/arrays.ts --release
node tools/typescript/cli.cjs convert examples/typescript-compatibility/convert/arrays.ts \
  --out-dir target/typescript-arrays-next
target/self-host/work-3-v14-candidate/stage2/xtsc run target/typescript-arrays-next/arrays.xts \
  --link target/typescript-arrays-next/array-runtime.c
```

最终验收固定在 `target/self-host/work-1-array-accepted-v2`，记录工具与示例摘要、编译器二进制摘要及包源码树。默认 v14 的 stage2/stage3 均为 `2f8bb5c9cfd60bc8103dd697a01c6bab62b8a3ffbe90c10f615db66ba01f9255`，冻结包源码树为 `8dc57edbd1b69f6cd6bfb144766fae0db04a2949cef6afe765741e7b8fbc74b6`。完整套件 **147/147**、stage3 专项 **15/15** 通过，零跳过。当前工作区的工具、TypeScript 示例和编译器实物与冻结输入逐项核对一致。 [验收报告](../target/self-host/work-1-typescript-arrays-acceptance.json) · [完整日志](../target/self-host/work-1-typescript-arrays-verify.log) · [stage3 专项](../target/self-host/work-1-typescript-arrays-stage3-verify.log)

最终 `convert.cjs` 摘要为 `90c07856abbfe8ddde1decd1f2f649e9420f1e948ff08d8a8b60cf61fcfac4ad`，`join-runtime.cjs` 为 `8ef7fee46676e8dcd20d9cb372858094c2814d277590a185568794629236de21`，测试为 `d84190bf58fd93a0862cf5610a4395eef6b04404891e044737df553d25994ad1`。 [生成入口](../target/typescript-arrays-verified/arrays.xts) · [辅助 C 文件](../target/typescript-arrays-verified/array-runtime.c)

固定 15 个兼容探针中，11 个通过转换和 Node/原生输出对照，原始字节副本脚本也已重新执行。长期可达性回收、记录数组、混合元素、`thisArg`、动态字符串索引、`var` 循环绑定、npm、`.d.ts` 和 `tsconfig.json` 继续推进。基础闭包描述符为 24 字节，兼容值路径的函数值为 32 字节。完整范围见[适配工具](../tools/typescript/README.md)。

## 2026-11-30 · TypeScript 项目配置与模块别名

新增 `tools/typescript/project.cjs`，支持入口上级最近的 `tsconfig.json` 和显式 `--project/-p` 配置文件或目录。使用 TypeScript Compiler API 解析 JSONC、单项/数组继承、`files/include/exclude`、`paths/baseUrl/rootDirs`、`types/typeRoots` 与 NodeNext 条件模块。入口可显式指定，省略时从配置中选择唯一的物理 `.ts` 实现文件。

配置中的全部根文件参与 TypeScript 检查，原生生成沿入口静态导入图进行。显式入口即使被 include 排除也会补入。配置语法和选项错误报告原 JSONC 位置，缺失关闭括号等可被 Compiler API 恢复的输入也会被明确拒绝。配置与继承文件的 SHA-256 记录到 `ts2xts.json` 的 project 字段，每次转换重新读取。

默认 strict 开启，配置中的检查选项参与检查。`noCheck` 仍保留独立原生约束，包括 const 变量和具名函数表达式自身绑定写入的拒绝。发生写入的普通参数生成所属作用域内的可写局部副本，调用方值保持正确；已捕获的参数继续使用共享 cell。

独立复核发现并修复三类项目边界。NodeNext resolver 现在传入使用位置的 import/require mode，正确选择条件分支。同一依赖经真实路径与 symlink 引入时，声明和泛型参数符号按物理文件位置统一。项目根和 typeRoots 也按真实路径去重，防止环境声明重复。

新增 [项目示例](../examples/typescript-compatibility/convert/project/tsconfig.json)，继承[基础配置](../examples/typescript-compatibility/convert/project/tsconfig.base.json)，通过 `#lib/*` 加载[求和模块](../examples/typescript-compatibility/convert/project/src/lib/math.ts)。默认自动发现和显式项目两条命令均输出 `project=42`，保留生成物后手动链接也已通过。 [生成入口](../target/typescript-project-verified/main.xts)

```sh
node tools/typescript/cli.cjs run --project examples/typescript-compatibility/convert/project
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/project/src/main.ts
node tools/typescript/cli.cjs convert --project examples/typescript-compatibility/convert/project \
  --out-dir target/typescript-project-next
```

多轮独立复核覆盖配置选择、环境声明、ESM/CJS 条件模块、symlink 正逆序、嵌套闭包、泛型与类型声明，以及六组重复转换。self/noCheck/strict 的 32 项矩阵全部通过，普通、捕获、同名参数与字段简写的 5 组输出对照通过。最终完整回归 **186/186**，stage3 项目专项 **28/28**，零跳过。验收固定在 `target/self-host/work-1-project-acceptance-v3`，当前工作区的工具、项目示例及 v15 编译器实物与冻结摘要逐项一致。 [验收报告](../target/self-host/work-1-typescript-project-acceptance.json) · [完整日志](../target/self-host/work-1-typescript-project-verify.log) · [stage3 专项](../target/self-host/work-1-typescript-project-stage3-verify.log)

最终 `convert.cjs` SHA-256 为 `492c4e37f391a0fe0cad77a6feab0199ce202c922a2901e74addb16d14737d3e`，`project.cjs` 为 `e8576ddfd41500b651de68890fd553f622087bdf2c3f07917f32a60e95cb968b`，测试为 `946e2d0e44c4ed26e0fc7bcbe7c7ec667b0d85c8ad36dc1c62e8e3d0ccb8a6d5`。

当前默认包为 `work-3-v15-candidate`，stage2/stage3 均为 `c0f4bbdcb44804605efbfaa6ebf799e8337883d5ecbb38439a52bf03ec2dfe57`，源树摘要为 `3bfb49eecc304ed49bc6335f309eb8b3c6dd184bf5a687bba83b38160a029556`。配置项目的 `references` 多项目构建、JavaScript/TSX 实现和 npm 兼容运行时继续推进。声明文件提供环境类型，只有声明的模块导入仍需要实际可转换实现。完整边界见[适配工具](../tools/typescript/README.md)。

## 2026-11-30 · TypeScript 模块初始化与绑定

本轮推进 `.ts → .xts → 原生运行` 的多模块状态。每个运行时模块有一次性初始化函数，ESM 先执行依赖，CommonJS 在 TypeScript 发射的 require 位置执行依赖。类型导入和被擦除的未使用导入保留检查边，`verbatimModuleSyntax` 保留相应运行时依赖。转换清单新增 `initializationOrder`。

导出变量、namespace 成员和再导出使用共享 cell，默认表达式导出保存快照，显式默认再导出保留实时绑定。CommonJS 每条值 import 独立维护就绪状态，读取、函数值取得和调用都先检查状态，调用保护在实参求值前执行。直接导出的基本类型、数组和函数值按 CommonJS 发射规则提前为 undefined，本地 let 和局部再导出保留 TDZ。`noCheck` 下仍拒绝导入绑定写入与被擦除类型值的运行时使用。

按人类计划进行独立复核。上轮的 type-only namespace 函数访问、泛型默认类型导出和 import 语句前访问问题已修复。复核进一步发现 NodeNext 的 ESM → CommonJS 快照和 CommonJS 调用包装的记录参数上下文类型问题。前者用首次 ESM namespace 初始化的共享快照 cell 修复，别名、barrel、namespace 再导出与多次格式切换的再导出保留来源绑定。数组内容继续共享，CommonJS 后续重新赋值变量保持旧快照。包装参数类型取 resolved signature。

ESM 对 CommonJS 的默认导入需要 `module.exports` 对象表示，当前使用时明确返回 `unsupported_import`。记录对象的 undefined 状态、动态对象写入、运行时 npm、动态 import 和异常对象继续推进。

新增 [模块状态示例](../examples/typescript-compatibility/convert/module-state/main.ts)，两个导入路径共享初始化与导出状态，输出 `state initialized`、`before=40, initial=40, snapshot=40` 和 `after=42, namespace=42, snapshot=40`。已实际通过默认 `run --release`，并保留转换后的入口以验证手动原生运行。

补查发现对象简写属性原先取得属性声明符号，遗漏实际的导入值。现统一解析值符号，覆盖类型导入检查、CommonJS 每条 import 的就绪保护和 ESM → CommonJS 快照来源。变量、函数、数组及默认对象简写都已补对照。`moduleDetection: legacy` 下跨实现文件的脚本全局变量与函数也要求显式导出和导入，避免把 Node 模块中未定义的值编译为有效读取。相同物理文件的 symlink 按同一来源处理。

全局安装器把工具与 TypeScript 6.0.3 依赖复制到版本目录。发布阶段通过 Python 3 的 POSIX 文件锁串行操作命令目录和安装根目录，先准备命令链接，最后原子提交 current。提交前错误、SIGINT/SIGTERM 与超时清理准备链接，提交后响应丢失按实际版本和命令目标判定成功。重复安装恢复执行权限。独立 18 项安装检查已通过。

最终验收输入冻结在 `target/self-host/work-1-module-acceptance-v7`，绑定 v17 stage2/stage3，57 个文件摘要与当前工作区一致。完整回归 **272/272**、stage3 专项 **86/86**，零跳过。独立 **58/58** 执行对照与 **18** 项安装检查通过，跨模块快照 ASan、UBSan 和分配记账正常结束 live=0、peak=18。 [验收报告](../target/self-host/work-1-typescript-modules-acceptance.json) · [独立复核](../target/self-host/work-1-typescript-modules-review/v7/README.md)

默认编译器已同步 v17，包源码树为 `50be72b5dee099dd6f4f53ace7b562cd9087ff7b871189ca4157aec82a34ddbc`，两代编译器均为 `6b050979da730914fe2709bcd90de32b01c48330cb6e286d563252989537e422`。此前 v4/v15、v5/v17 与 v6 的回归和修复记录保留为历史证据，当前交付以 v7 为准。

按人类要求完成全局安装，命令为 `/Users/bytedance/.local/bin/ts2xts`，版本目录 `~/.local/share/ts2xts/versions/0.1.0-a6350a2cd3e30b8a`。工具与 TypeScript 依赖的完整树摘要为 `a6350a2cd3e30b8adc78e73d06ff2b2ff98aefcb512d85c4ca6996de96037a50`，安装后的 15 个工具文件与冻结输入一致。仓库外的自动转换运行、保留入口的手动原生运行、仓库默认 v17、模块状态、数组、简写快照和导入就绪错误共 **7/7** 验证通过。 [安装结果](../target/self-host/work-1-typescript-global-installation.json)

```sh
ts2xts run examples/typescript-compatibility/convert/hello.ts --release
ts2xts run examples/typescript-compatibility/convert/module-state/main.ts --release
node tools/typescript/install.cjs
```

运行工具需要 Node.js 22+，安装器另使用 Python 3 的 POSIX 文件锁。声明文件提供环境类型，CommonJS 默认模块对象和冲突 namespace 成员读取按文档给出诊断，长期对象回收与 npm 执行运行时继续推进。

## 2026-12-01 · 项目路线图

整理了 v17 的原生自举、TS 兼容与本机交付进度，以及生态和正式发布两条线的建议顺序。TS 重载声明已有明确失败样例，建议和锁定版本的真实项目基线一起作为下一步。已核对全局命令与验收版本，在仓库外重跑模块状态示例，得到预期的实时值 42 与快照值 40。[项目路线图](../docs/roadmap.md)

## 2026-12-01 · TS 重载与包基线执行计划

| 工作 ID | 分工 | 验收 |
| --- | --- | --- |
| pi-lowering / work-1 | Pi 用公开 TypeScript Compiler API 实现重载调用选择校验。我负责本地转换器接入与代码生成。 | 两条签名共享一个有副作用的实现；已选参数与返回类型可原生表示，非法调用定位到源文件。 |
| pi-semantics | 开发 Node 对照测试、迁移固定探针、增加可运行的重载例子。 | 数值、字符串、重命名导入、实参求值次数和错误调用分别核验。 |
| pi-corpus | 开发可复测的锁定包样本，用本地包目录运行。 | 分别测量上游 TS 源文件与只有 JS 实现的公共包入口，打印 Node 结果及转换结果或首个阻塞。 |

三名 Pi 均指定 TRAE CN-字节的 `trae-code-cn/deepseek-v4.1-flash`。集成工作由 work-1 承担，先跑定向差分，再跑适配器全量和 stage3 专项，独立复核后安装全局版本并在仓库外运行。


两位独立复核者验证了源码原子替换、匿名默认重载、嵌套签名诊断，以及包基线在 ESM 上级目录中的实际 CommonJS 加载路径。源码输入与候选 61/61 一致。三名 Pi 的最终回执均记录了授权的模型。转换器源码外发经自动审批被拒，pi-lowering 通过无工具的公开 API 题目提供选择校验，work-1 在本地接入。全局 `ts2xts` 已切至 `0.1.0-1483e4ca91550df4`，编译器仍为 v17。[本轮验收](../target/self-host/work-1-overloads-final/acceptance.json)

2026-12-01 · work-1 · 标准库显式克隆入口定名为 `std.clone(p)`，待引用对象能力就绪后实现。[克隆语义](../docs/spec.md#24-引用对象的显式克隆设计待实现)

## 2026-12-01 · 移除 @value

Rust 开发编译器和 XTS 编译器同时删除值类声明、专用 AST、构造器初始化检查、接收者和 C 发射。保留固定布局记录以及接口之间的静态方法签名匹配。值复制和嵌套组合示例改用记录。冻结种子继续引导 v18。ECS 的类型登记与 world 的实例所有权单独讨论。[设计提案](../docs/roadmap.md#ecs-装饰器提案讨论中)

当前候选和恢复包均含 45 个冻结输入。独立复核通过了 296 项公开入口和 20 项旧缓存、接口布局检查。两条自举链的四份编译器逐字节一致。Rust 131 项测试、Clippy 和格式检查通过，编辑器 36 项测试通过。[独立复核报告](../target/self-host/work-1-v18-public-review-r2.json)

最终 r2 来自 v17 和固定 seed-v3-switch，45 个冻结输入与工作区一致。stage2 SHA-256 为 `3546d2d7439cb7f822914c351b0f109f90dacbfd49b9686f1fbe3881a8f2f230`，编译器 542,056 字节，v17 为 577,416 字节。候选门禁 25/25，TypeScript 回归 286/286。全局 `xtsc`、`ts2xts` 和 VS Code 扩展分别为 v18、`0.1.0-202bd8ef679b61a0` 和 0.1.19。仓库外检查验证旧程序被拒、两个记录程序及 TS 重载程序输出正确，并逐字节核对已安装语法文件。[候选门禁](../target/self-host/work-1-v18-acceptance-r2.json) · [TS 测试日志](../target/self-host/work-1-v18-typescript-r2.log) · [全局安装验证](../target/self-host/work-1-v18-installed-r2.json)


## 2026-12-02 · TypeScript 普通类

`ts2xts` 将具名普通类降为实例记录、入口分配区中的指针、身份编号和静态实例调用。构造参数先求值，字段按源码声明顺序初始化，显式构造器随后执行。支持直接方法调用、共享写入、跨函数、泛型特化和闭包捕获。实例的构造函数绑定在模块运行到声明处就绪。对象字面量的共享引用和类与结构接口互操作仍待推进。[示例](../examples/typescript-compatibility/convert/classes.ts) · [边界](../tools/typescript/README.md#普通类)

冻结的 63 个输入与工作区一致。v18 stage2 全量 308/308，stage3 专项 39/39，固定 15 项探针中 13 项与 Node 输出一致。独立复核在冻结输入上复验 7 个运行用例和 10 个转换边界，迭代合计 60 个探针。4,096 个实例在入口结束时分配计数归零，ASan 和 UBSan 通过，运行期间的峰值分配数仍是 4,096。

全局 `ts2xts` 已切到 `0.1.0-c598934bce2f241e` 并在仓库外通过 5 项验证，含转换后单独链接运行及裸 `.ts` 的 Node 对照。自举编译器使用已安装的 v18，原生值记录语义通过原始对照。[冻结验收](../target/self-host/work-1-classes-acceptance/acceptance.json) · [独立复核](../target/self-host/work-1-classes-acceptance/independent-review.json) · [全局验收](../target/self-host/work-1-classes-acceptance/global-smoke.json)

## 2026-12-02 · 原生引用类

四份 stage2/stage3 二进制一致；26 项本机验收通过，编辑器测试 38 项通过。固定种子编译 v19 编译器源码，新语法通过两条路径产生的自举编译器执行。既有 Rust 参考回归 131 项通过。语义覆盖字段初始化和提前使用拒绝、别名与独立实例、跨模块调用/返回、优化及增量构建、ABI 拒绝和入口回收。ASan/UBSan 压力用例每轮 8,193 个实例，峰值为 17 个分配块，3 次正常入口返回后均为零。已单独在宿主环境复跑 I/O 专项，覆盖沙箱会清除的权限位。

class_front19 与 class_emit19 分别对跨模块 C 生成及构造类型边界做了交叉复核。冻结候选另通过 23 项跨模块、增量和外部标量 C 入口复测。全局安装后从仓库外运行 `Counter.xts` 输出 42、41；在真实扩展宿主默认配置下通过字段和方法补全、未初始化字段报错和格式化验收。[候选门禁](../target/self-host/work-1-v19-class-acceptance.json) · [安装和复测报告](../target/self-host/work-1-v19-class-installed.json)

### 2026-12-02 · 原生 JSON 模块

v19 stage2 与固定 seed-v3-switch 分别引导 v20；两条路径 stage2/3 四份编译器的 SHA-256 为 `ee01ebf0deb2f6299b5d4ade047b2afc59c6f82f1ae782617d931255ea4c0a67`，各 598,488 字节。源码与运行库共 51 个冻结输入。三个开发分工分别覆盖解码与读取、模块身份与类型检查、静态编码与 C 生成。work-1 集成 JSON 专项与编辑器接口，验收示例使用独立的 `examples/json.xts`。

冻结包的普通、release 和模块增量构建均实际运行序列化与解析程序。两种数字区域设置下各 1,342 项解析/访问/UTF-16 对照通过 ASan 和 UBSan。扩展协议 39/39。解析容器保留已校验的原文，单次查找按容器长度线性扫描，紧凑回写保留重复键和数字原拼写。[JSON 规格](../docs/spec.md#25-json-标准模块) · [正反例](../bootstrap/verify_json.py)

json_parse20 交叉复核编解码的运行时寿命、类型收窄及替换解码运行库的缓存失效。json_type20 在冻结 stage2 和 stage3 上进行 20 项仓库外独立对照，涵盖同名模块、命名空间别名、指针字段定位和固定源码图下的热缓存身份。[独立报告和复测脚本](../target/self-host/work-1-v20-json-independent.json)

本机候选验收 27/27，旧文件权限套件在沙箱跳过 4755/2755 特殊权限位。全局 xtsc 和 VS Code 0.1.22 已安装并核对包内容。默认编译器在仓库外运行 OC 示例输出 `{"value":1}`、`1`，错误文本 `[1,]` 返回位置 3。真实扩展宿主中已验证五个标准库成员及签名、指针字段诊断与格式化。[本机候选验收](../target/self-host/work-1-v20-json-acceptance.json) · [装机结果](../target/self-host/work-1-v20-json-installed.json)

### 2026-12-02 · 原生类的字符串字段与具名组合

v21 已从 v20 和固定 seed 独立完成两轮自编。构造与字段写入沿用字符串值语义，持有者可跨函数返回；外部借用保存到对象时复制到入口分配区，最近已拥有的完整字符串可复用。工作区实际例子为 `Player`；类的记录字段与成员提升另在[组合 ADR 草案](../docs/adr/0004-composition.md)说明。Trae CN DeepSeek 通过隔离的 Pi CLI 提供大记录跨大小阈值的别名反例；Go 本身的名称解析与物理布局按官方语言规范核对。

最终 v21 本机候选 27/27，Rust 回归 131/131，Bootstrap 单元测试 13/13，编辑器 39/39。沿用文件 I/O 套件的特殊权限检查在沙箱内跳过 4755/2755。本机两份包的四份二进制 SHA-256 均为 `261eea43d348cf57be7bbfd5e9cd814262637a11b3e4875df7ec237fa52c88c5`。类专项的 C 回调释放源缓冲区之后继续读取字段，在 ASan/UBSan 下通过。组合草案的布局示例在冻结包上实测 8/12 字节，独立修改输出 4/7。[字段独立复核](../target/self-host/work-1-v21-fields-independent.json) · [组合复核](../target/self-host/work-1-v21-composition-review.json)

已全局安装 v21 和 VS Code 0.1.23。外部目录两种构建的 Player 输出一致；真实 VS Code 使用 PATH 中的全局编译器，完成 `this.name` 补全、未初始化字段诊断、格式化与类片段插入。[候选验收](../target/self-host/work-1-v21-fields-acceptance.json) · [安装验收](../target/self-host/work-1-v21-fields-installed.json)

### 2026-12-02 · 类内联记录与具名成员路径

v22 复用布局的拓扑顺序，标记可内联的记录。记录叶子支持数值和布尔类型。编译器对由这些类型构成的深链直接复用无指针结论。类字段按值构造、复制和读取，实例别名共享写入。C 后端在使用前生成记录布局，分模块生成同时跟踪类到嵌套记录的依赖。5 模块样例热编译命中全部对象，修改叶子字段的声明顺序后重编 3 个对象。两名复核者分别以冻结的两代编译器验证 34 项语义、以四份编译器验证 76 项布局、ABI 与缓存行为。[语义复核](../target/self-host/work-1-v22-inline-independent.json) · [布局与深链复核](../target/self-host/work-1-v22-inline-layout-review.json)

v21 和固定种子独立引导，两条链的 stage2/stage3 字节一致。候选 27/27，Rust 回归 131/131，引导单测 13/13，编辑器 40/40。另在宿主文件系统运行了沙箱不能保留特殊权限位的 I/O 用例。全局已安装 v22 和扩展 0.1.24，真实 VS Code 在类方法内为 `this.position.` 返回 `x: i32` 和 `y: i32`，构造期诊断、格式化及类片段插入通过。仓库外运行普通和 release 增量构建均输出 `{"position":{"x":7,"y":7}}`。[示例](../examples/player-position.xts) · [全量验收](../target/self-host/work-1-v22-inline-acceptance.json) · [装机报告](../target/self-host/work-1-v22-inline-installed.json)

### 2026-12-03 · 构造初始化标记和公共集合

以 v22 的冻结源码生成基线及两种标记候选。按节点压位继续使用现有字段节点号，按类密集编号需要额外的编号与缓冲区管理。在大模块 4 字段场景，三者分别向分配器请求 80,042、10,006 和 1 字节。每项每版两轮采样 18、36 次，进程总内存和检查耗时未显示密集编号的稳定优势。v23 采用按节点压位，语言及编辑器协议沿用 v22。未来公开集合的键、存储和迭代约定写入 ADR 0005。[可复现基准](../bootstrap/README.md#构造字段标记) · [集合 ADR](../docs/adr/0005-collections.md)

v22 和固定 seed 重建的四份编译器一致，27 项本机门禁包含 40 项编辑器测试，13 项引导单测通过。双链与 v22 对照的 43 个独立构造用例共 215 次检查。检查器本身的 ASan/UBSan 验证另覆盖 112 个用例。已从仓库外运行全局 xtsc 验证 65 字段的正反例和嵌套玩家示例。[独立验收](../target/self-host/work-1-v23-field-marks-independent.json) · [字节边界复核](../target/self-host/work-1-v23-field-marks-layout-review.json) · [检查器消毒器报告](../target/self-host/work-1-v23-field-marks-sanitized.json) · [全局验收](../target/self-host/work-1-v23-field-marks-installed.json)


## 2026-12-03 · 原生整数 Map

v24 采用具体类特化，`collections` 通过所选 `std.xts` 旁的规范路径解析。同名用户类保持自己的方法、布局和 JSON 行为。发射缓存键计入标准集合模块的身份。哈希桶采用线性探测，删除时移动后续探测链中的元素，超过 75% 负载时扩容。旧桶随扩容释放，最后的桶随原生入口返回释放。

v23 和固定 seed 两条路径的四份 r2 编译器一致。16 次模型回放共执行 524,288 次集合操作，所有输出与 Python dict 对齐。独立复核覆盖成员补全及共享缓存的模块身份切换。一个只返回 0 的原生程序在相同路径和 release 参数下用 v23 与 v24 编译，产物均为 16,840 字节且逐字节相同。[模型回放](../target/self-host/work-1-v24-map-r2-model.json) · [布局与分配复核](../target/self-host/work-1-v24-map-r2-independent.json) · [编辑器与热缓存复核](../target/self-host/work-1-v24-map-editor-review.json)

全局安装已验证调试、release 增量和热缓存运行。VS Code 0.1.25 使用 PATH 中的编译器，在真实扩展宿主显示全部 5 个成员、正确拒绝写入大小，格式化与 Map 片段可用。[全量回归](../target/self-host/work-1-v24-map-acceptance.json) · [安装验收](../target/self-host/work-1-v24-map-installed.json)

## 2026-12-03 · 原生空值约定

原生空值统一为 `null`。规格区分 `x: T | null` 和 `x?: T` 的实参数量，明确可空 Map 值的存在性由 `has` 给出。v24 仍接受标签结果的示例，对可空注解和可选参数分别返回解析与词法诊断。[规格](../docs/spec.md#27-原生空值与可选参数) · [集合 ADR](../docs/adr/0005-collections.md)

## 2026-12-03 · 原生可空类型和多类型 Map

v25 实现尾部可选参数、可空值、不可变绑定的非空收窄，以及缺键返回 `null` 的整数 Map。可选参数在调用处省略时传入与显式 `null` 相同的值。之前的 loader 反例使用问号制造词法错误；问号已成为合法的可选参数标记，因此改用非法字符 `#` 验证原诊断。

v26 的 `collections` 保留一份 `Map<K, V>` 源码，按工程中使用的组合实例化。所有组合共用探测、扩容和删除逻辑。只有需要字符串的实例启用字符串存储。两个不同字符串完整哈希相等、独立 UTF-16 缓冲区的等值键、C 原始缓冲释放后的读回、覆盖与删除，以及键相同低 32 位不同高位都进了回归。检查器和补全复用同一个具体参数匹配规则。

nullable_parser 复核 binder、键值模板和模块图，nullable_checker 对同一个缓存的六次构建与干净构建做逐次对照，nullable_emit 复核跨代缓存、具体类型的分模块符号和 C 运行。两条最终引导的阶段产物一致。[可空语义](../docs/spec.md#27-原生空值与可选参数) · [集合 API](../docs/spec.md#26-原生-map-与具体类特化) · [独立缓存复核](../target/self-host/work-1-v26-typed-map-independent.json)

v25 冻结源码经过上一代和固定 seed 双路径引导，两代的两份二进制均相同。修正问号夹具后 29/29 项本机验收通过。全局已安装该阶段编译器与 VS Code 0.1.26，后续由 v26 接续。[v25 候选验收](../target/self-host/work-1-v25-nullable-acceptance-r2.json)

v26 r2 已替换全局编译器，0.1.27 扩展已安装到当前用户 VS Code。最终 29 项验收、44 项扩展测试、131 项 Rust 测试和 13 项自举测试均通过。文件系统 4755/2755 位另在真实宿主复核通过。最终打包只补正了扩展 README 中的安装命令，已逐文件核对安装内容。真实宿主显示 `Map<string, boolean>.get(key: string): boolean | null`；仓库外三个示例在普通、优化增量和热缓存下的结果一致。[最终门禁](../target/self-host/work-1-v26-typed-map-acceptance.json) · [装机验收](../target/self-host/work-1-v26-typed-map-installed.json)

## 2026-12-03 · 非空断言与可空值输出

`expr!` 只求值一次，对缺失值在感叹号的文件和行触发原生 trap。显式检查保护未知值，断言适合缺失本身即为错误的场景。原本可打印的七种标量都能通过 `std.println` 打印可空值；字符串表示的空值占一行，空字符串只输出换行。标准库重载按实际模块和声明选择，具名导入、模块别名以及自定义标准库均通过专项。

工作区的 `main.xts` 带有 `std.println(v)`。其副本查询已有键时打印 100，缺键打印 null；对两者分别加断言，命中仍打印 100，缺键在 main.xts 第 18 行触发 trap。不同特性由 assert_parse、assert_emit、println 分别维护。正式候选由 v26 r2 和固定 seed 独立生成，59 个冻结文件、四份二进制一致。[示例](../examples/non-null.xts) · [可空检查](../bootstrap/verify_nullable.py) · [打印重载](../bootstrap/verify_std.py)

v27 r2 已通过 29/29 项冻结门禁，44/44 项编辑器测试，14 组跨代独立复核。替换标准库时，编辑器也尊重含可选尾参的显式重载。131 项 Rust 回归、13 项自举测试及宿主权限位补测全部通过。已全局安装编译器和扩展，并从仓库外复核命中、打印缺失值、断言退出状态和源行定位。[完整回归](../target/self-host/work-1-v27-non-null-acceptance-r2.json) · [独立复核](../target/self-host/work-1-v27-non-null-independent-r2.json) · [安装验收](../target/self-host/work-1-v27-non-null-installed.json)

## 2026-12-03 · 原生 Set

`collections.Set<K>` 接收 `string/i32/u32/u8/usize`，支持加入、查找、删除与只读大小。编译器仅生成使用到的实例。Set 与 Map 共用哈希探测、扩容、删除及原生入口分配区，Set 桶只含哈希和键。字符串按 UTF-16 内容比较，重复加入无需再保存一份键。[示例](../examples/set.xts) · [语言规格](../docs/spec.md#原生-set)

两条路径的四份 v28 二进制一致，29 项候选门禁、45 项编辑器回归、131 项 Rust 回归和 13 项自举单元测试通过。宿主另补测沙箱跳过的 4755/2755 文件权限。独立对照覆盖了 327,680 次操作、68 个类型用例和六次跨类型的增量构建。全局 `xtsc` 与 VS Code 0.1.29 已在仓库外和真实扩展宿主复测。[候选验收](../target/self-host/work-1-v28-set-acceptance.json) · [集合对照](../target/self-host/work-1-v28-set-model.json) · [类型与增量复核](../target/self-host/work-1-v28-set-independent.json) · [装机验收](../target/self-host/work-1-v28-set-installed.json)


## 2026-12-03 · 原生 Set.has 性能

相同生成 C 的对照表明，单独消除查找中的通用比较间接层，整数和短字符串中位数只改善约 2% 和 1%。将哈希值从键值槽位中分离后，连续读取四个哈希，在原探测顺序中只检查哈希相等的键，并在第一个空位停止。短字符串的旧哈希逐个混合 UTF-16 码元，改为逐个混合 64 位字并处理边界。最多 1024 槽的表保留标量路径。去掉独立的字符串短相等路径和整表大小无关的首槽快路径，经对照它们没有同时改善大小表。[生成 C 对照](../target/benchmarks/v28-set-has/ab-final-round.json) · [小表实验](../target/benchmarks/v28-set-has/ab-small-tables.json)

M1 Pro 的同轮实测中，XTS 使用 `--release`，每项大表有 15 轮交错样本，每轮插入 131,072 个元素，查询约 419 万次，命中率 50%。表中记录查询阶段中位数（ms）和 XTS 耗时降幅。

| 负载 | v28 | v29 | 降幅 | Go 1.26.2 | Rust 1.97.1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 大表整数 | 67.5 | 44.6 | 34% | 50.2 | 32.9 |
| 大表短字符串 | 525.8 | 390.2 | 26% | 374.9 | 350.9 |
| 128 个整数键 | 3.1 | 2.7 | 13% | — | — |
| 较长 UTF-16 键 | 129.0 | 63.1 | 51% | — | — |

冻结候选相对 v28 只变更 `src/runtime/map.c`。全量门禁使用与冻结模块名匹配的测试快照；在工作区同期进行的 `collect` 改名快照上，全部 35 种 Map 和五种 Set 专项也单独通过。运行库切换后，整程序原生对象和增量的三个模块对象在下一次构建重新编译，后续热缓存命中。新增 ASan/UBSan 回归覆盖 896 个同哈希键在扩容、跨组和环回后的查询与删除，以及长度 0–40 的精确分配 UTF-16 借用输入。[测量与原始样本](../target/benchmarks/v28-set-has/release-comparison.json) · [运行库切换复核](../target/benchmarks/v28-set-has/runtime-cache-switch.json)

v29 r2 已完成双路径自举及 29 项冻结门禁。两代原生编译器与 Python 对照累计执行 327,680 次集合操作。已全局安装并核对运行库摘要，仓库外热构建命中全部三个原生对象。[完整门禁](../target/self-host/work-1-v29-set-has-acceptance.json) · [独立对照](../target/benchmarks/v28-set-has/model-check.json) · [安装验收](../target/self-host/work-1-v29-set-has-installed.json)

## 2026-12-04 · 窄整数 Set 的桶布局与查询

固定 v29 的生成 C 做 12 轮对照。完整查询为 41.76 ms，手工证明该夹具的索引范围后删去检查为 41.85 ms，替换输入数组取键为 36.26 ms，只比较已存哈希为 41.85 ms。索引与取键循环为 2.95 ms，再计算哈希为 6.97 ms。各项分别用于定位成本。[拆分实验](../target/benchmarks/v29-integer-has/attribution.json)

原型依次比较直接存键、从组首探测、直接向量比较、轻量整数混合。v30 采用完整键单数组布局，每个 32 位桶保存原始键位，零值有独立占用标记。较大的表以四桶为单位探测，小表逐桶扫描。扩容重新计算每个键的起点，删除按新布局的环形距离后移。优化发射限于 `Set<i32>`、`Set<u32>` 和 `Set<u8>`。[原生实现](../src/runtime/map.c) · [原型对照](../target/benchmarks/v29-integer-has/prototype-comparison.json)

18 轮交错实测的 50% 命中 `i32` 大表中，v29、同名 `collect` 旧布局、v30 的查找中位数为 41.95、41.71、22.76 ms。Rust 1.97.1 为 31.25 ms，Go 1.26.2 为 42.82 ms。XTS 插入与删除分别为 3.46 和 1.68 ms，Rust 分别为 3.39 和 0.99 ms。额外样例覆盖全命中、全未命中、75% 负载、负数、集中高位及小表。`u8` 的小表查询收益随轮次波动。[测量方法](../bootstrap/README.md#窄整数-set-查询基准) · [原始样本](../target/benchmarks/v29-integer-has/set32-release-comparison.json)

与 work-17 的 collect-clean 快照相比，冻结源文件只改变 `compiler/codegen.xts` 和 `src/runtime/map.c`。v29 r2 与固定 seed 各生成两代一致的 `xtsc`，SHA-256 为 `19781f356979e8bd454838196f3b5bb578c49553b0118018d82e6dd2eac86380`。两代分别通过 173,877 次 Python set 对照及 ASan/UBSan。整程序与四模块增量构建切换后冷编译，再由缓存复用。已请 work-17 核对合并后的标准模块接口。[模型与缓存](../target/benchmarks/v29-integer-has/set32-integrity.json) · [协作讨论](talk.md)

v30 通过 29 项候选门禁、45 项编辑器回归和 13 项引导测试。宿主补测文件 I/O 的特殊权限位，两代及参考编译器通过。已安装全局 `xtsc` 与 VS Code 0.1.30。仓库外运行覆盖三种窄整数实例、Map 读回、`collect` 资源定位及旧名拒绝，热构建命中三个模块对象。真实扩展宿主使用 PATH 中的编译器，验证了整数 Set 补全、类型提示、诊断、格式化和片段。[候选门禁](../target/self-host/work-1-v30-set32-acceptance.json) · [装机验收](../target/self-host/work-1-v30-set32-installed.json)

## 2026-12-07 · 临时字符串与局部集合寿命

第一步拟在 C 生成阶段借用数字格式化的栈缓冲区。通过已绑定的原生 `Set<string>` 和方法体确认 `add` 只调用 `setAdd(this, key)`。直接实参为内建数字 `toString()` 时保留求值顺序，使用同一个格式化函数，插入新键时由运行库复制。返回字符串、保存到局部和自定义方法使用现有的字符串所有权路径。[调用发射](../compiler/codegen.xts#L1123) · [原生插入](../src/runtime/map.c#L230)

隔离源码构建的编译器已验证普通、release 和增量构建。ASan/UBSan 覆盖调用返回后读键、扩容、重复键和数值边界。测试了自定义 `collect` 方法中的额外输出，以及普通同名类保存字符串字段。十轮交错实测中，200 万次重复插入的 release 中位数从 30.30 ms 降至 20.22 ms，峰值内存从 32.45 MiB 降至 1.67 MiB。40 万次不同键插入的中位数从 17.96 ms 降至 16.19 ms，峰值内存均为 21.72 MiB。[原型报告](../target/benchmarks/v30-set-key-borrow-prototype.json)

第二步对只在当前作用域访问的 `Set` 分配独立的局部存储，作用域退出时释放桶与集合保存的字符串。第一批只接受能证明所有使用都局限于本地且仅调用原生集合方法的实例。用 50 万个一次性 Set 验证峰值内存的增长曲线，再评估其余字符串重算与更广的逃逸分析。正式交付按项目既有的双路径自举、集合和缓存验收及全局安装执行。

v31 已完成正式借用发射及生命周期回归。四份双路径阶段产物一致，29 项门禁通过。全局命令从仓库外复验了返回后的键和热缓存。[v31 安装](../target/self-host/work-1-v31-set-key-installed.json)

v32 使用静态绑定编号判定局部字符串 Set，局部键和桶有独立所有者。保留跨函数返回、传参及别名实例的入口分配。退出分支由真实 C 中的计数器验证，两张同时存活的局部表和键存储最多占四次分配，返回后归零。设置了 stack-use-after-return 的 ASan/UBSan 验证局部及逃逸实例。自定义 `collect` 改变方法体时，共用的分模块缓存得到新的发射结果。采用 v31 与 v32 的同一缓存复测确认两个版本均可正确冷构建和热复用。[跨版本缓存](../target/benchmarks/v32-set-scopes/cache-switch.json)

12 轮冻结版实测中，50 万个单键集合的峰值内存由 110.92 MiB 降至 1.69 MiB，整进程中位数从 53.86 ms 降至 38.67 ms。循环中位数从 22.80 ms 增至 26.43 ms，此时回收已经在循环内完成。200 万次重复插入的循环中位数从 31.17 ms 降至 20.88 ms，峰值内存由 32.45 MiB 降至 1.69 MiB。既有大表查询对照的 v32 与 v31 配对时延比为整数 0.994、字符串 1.003。[生命周期基准](../target/benchmarks/v32-set-scopes/comparison.json) · [大表查询对照](../target/benchmarks/v32-set-scopes/lookup-control.json)

v32 双路径自举一致，29 项候选门禁、45 项编辑器测试、131 项 Rust 测试和 13 项引导测试通过。宿主补跑了 I/O 特殊权限位。全局安装后的真实资源、局部生成 C 和仓库外正例已验证，分模块热构建三对象全命中。[全量门禁](../target/self-host/work-1-v32-set-scopes-acceptance.json) · [装机验收](../target/self-host/work-1-v32-set-scopes-installed.json)

## 2026-12-07 · 原生 fn 和 TypeScript 源码入口

原生函数、导出函数和外部声明统一使用 `fn`。方法与构造器沿用各自的声明形式。同步更新了自举和 Rust 参考前端、标准库、样例、ABI 声明生成、VS Code 语法和片段。TypeScript 保留原来的 `function` 源码写法，适配器生成 `fn`，保留原字符串中的文本。自举驱动的 `--source=ts` 从 PATH 启动 `ts2xts`，把发起命令的同一份编译器传回适配器，用于构建、运行和检查。支持保留转换结果和项目选择，测试覆盖含空格与 Unicode 的输入路径、命令参数、缺失适配器、诊断和原文件保护。[命令](../docs/spec.md#31-命令行) · [适配器测试](../tools/typescript/test/convert.test.cjs)

v32 和固定 seed 读取临时的旧拼写源码生成 stage1。之后的两代从包内的 `fn` 源码自编，60 个冻结输入与工作区相同，两条链四份二进制的 SHA-256 均为 `69cd861badc737de60d347dd3077c086d3745da3c03799d3ec97f0e8c4212b10`。29 项候选门禁、309 项 TypeScript 回归、46 项编辑器测试、131 项 Rust 测试和 13 项引导单元测试通过。宿主补跑文件 I/O 权限位，增量基准用各自的语法完成 v32/v33 的构建、修改和产物一致性检查。[候选验收](../target/self-host/work-1-v33-source-fn-verified.json) · [宿主 I/O](../target/self-host/work-1-v33-source-fn-host-io.log) · [增量基准联通性](../target/benchmarks/v33-stack/mixed-syntax-smoke.json)

全局 `xtsc` 为 v33，`ts2xts` 为 `0.1.0-d3766eaff8841043`，VS Code 为 0.1.31。仓库外 10 项验收覆盖原生构建、旧拼写诊断、TypeScript 运行和构建、转换后直接运行及热缓存。真实扩展宿主验证了 `fn` 的格式化、补全和诊断，并确认 `.ts` 识别为 TypeScript。[安装结果](../target/self-host/work-1-v33-source-fn-installed.json)

局部 Map 测试沿用每次调用新建集合的工作负载。每组写 100 个键并返回一个值用于校验。在 15,000 组、六轮交错中，XTS 与 Go 的循环中位数分别为 25.8 和 55.6 ms，峰值 RSS 分别为 77.8 和 10.3 MiB。Clang 22.1.6 的 `-O2` 探针中，标量和小记录各自在纯标量模块的栈帧为 0 字节，编入有引用类的文件时均为 16 字节，并保留对象分配区的线程局部存储访问。动态下标的定长数组与传址调用分别为 48 字节。Go 的逃逸诊断区分了局部字段读与返回引用，XTS 的局部类探针仍执行原生分配。后续按局部 Map 回收、无需分配的入口、非逃逸小对象的顺序验证。[Map 样本](../target/benchmarks/v33-stack/map-lifetime.json) · [标量对照](../target/benchmarks/v33-stack/plain.su) · [含类栈帧](../target/benchmarks/v33-stack/probe.su) · [Go 逃逸报告](../target/benchmarks/v33-stack/go-escape.log)

## 2026-12-07 · VS Code 行内标点格式化

用真实 VS Code 的格式化文档命令复现了 v33 对当前样例的行为。缩进能修正，`Map<i32,number>`、`j:i32` 和函数体前的空白原样返回。v34 在 XTS 与 Rust 格式器补齐逗号、冒号、可选参数、箭头和花括号间距。字符串、模板、块注释及跨行规则继续由现有保护逻辑处理。lint 的标点警告使用 `lint/punctuation-spacing`。[规则](../compiler/format.xts#L225) · [回归](../bootstrap/verify_format.py)

v33 和固定种子分别生成的 v34 r2 阶段产物一致。29 项门禁、131 项 Rust 回归与两代格式化专项通过。ASan/UBSan 核对 4,096 行的组合警告，共 16,386 项，并验证连续格式化结果相同。全局 `xtsc` 已安装。仓库外核对 `fmt --stdin`、`fmt --check`、lint 及 TypeScript 冒烟测试。真实 VS Code 0.1.31 在样例副本中通过默认 Format Document 的磁盘缓冲区、未保存编辑及重复格式化验证。后续从 `work-1-v34-format-spacing-r2-candidate` 引导。[候选验收](../target/self-host/work-1-v34-format-spacing-verified.json) · [装机结果](../target/self-host/work-1-v34-format-spacing-installed.json)

## 2026-12-08 · 字符串 Map 与 Bun 对照

用当前原生 `Map<string, string>` 负载对照 Bun 1.4.4。每次创建 Map、插入 100 个不同数字字符串键，各轮以集合大小之和校验。原生构建、程序循环、整进程及峰值 RSS 分开记录。500 万次插入，同场八轮的 v34 默认、v34 Release 和 Bun 循环中位数为 823.1、236.3 和 99.9 ms。XTS v34 的 Map 桶和字符串分配可累积到入口结束。[基线对照](../target/benchmarks/v35-map-strings/release-comparison.json)

v35 对可证明不逃逸的 Map 采用局部对象头，及时释放桶和键。调用原生转发方法时，直接数字 `toString()` 实参借用临时文本并保留求值顺序。可能由 `get()` 返回的字符串值保持入口寿命。整数十进制编码按两位分组，范围对照覆盖约 14 万次带符号文本及全宽无符号值。固定 256 桶的生成 C 对照从 132.7 ms 降至 99.0 ms，作为扩容归因。该次对照只有容量初值不同。[集合设计](../docs/adr/0005-collections.md#集合的局部存储) · [运行库实验](../target/benchmarks/v35-map-strings/runtime-controls.json)

500 万次插入中，v35 Release 循环中位数为 133.9 ms，峰值 RSS 从 v34 的 612.6 降为 1.78 MiB。5000 万次的 v35 默认、v35 Release 与 Bun 中位数为 6.99、1.46 和 1.00 秒。v35 Release 在 50 万、500 万及 5000 万次插入时的峰值 RSS 均约 1.78 MiB。[完整负载](../target/benchmarks/v35-map-strings/full-workload.json)

v34 和固定 seed 的两条引导链一致，四份阶段产物 SHA-256 为 `2a73a1362cb2f35ef53afbaf111b16b8c29aa9b1f036d5e950f95f8d07237e18`。29 项候选门禁、131 项 Rust 回归、集合及十进制 ASan/UBSan 验收通过。同一分模块缓存切换时，两版都先重编三个模块，再命中全部对象。全局已安装 v35，并在仓库外用 5000 万插入复验二进制、原生运行库和 `xtsc run --release`。该次安装检查的命令总用时约 1.96 秒，循环约 1.52 秒。[候选验收](../target/self-host/work-1-v35-map-strings-verified.json) · [跨版本缓存](../target/self-host/work-1-v35-map-strings-cache.json) · [装机验收](../target/self-host/work-1-v35-map-strings-installed.json)

## 2026-12-08 · 局部对象与字符串的回收

v36 复用绑定编号检查局部值。最多八个标量或可空标量字段的同模块对象，如果构造器和方法只通过 `this` 访问字段，实例也只用于字段或直接方法调用，可在栈上构造。把实例当参数传递、别名赋值或返回时，使用入口分配区。数字格式化借用栈缓冲区。仅被已验证的只读或复制操作使用的拼接结果，64 个 UTF-16 码元内在栈上保存，较长结果离开作用域时释放。[语言说明](../docs/spec.md) · [示例](../examples/local-storage.xts)

专项覆盖提前返回、循环的正常退出与跳转、定制标准库保留参数、集合读回及接收者返回。C 重入计数的局部分配峰值为 4，退出后存活分配归零。同一缓存从 v35 切换到 v36 时先编译两个对象，再全部命中。v35 和固定 seed 分别自举，四份 `xtsc` 的 SHA-256 均为 `c44e248f7f7a496387c8112bd1cece23775688dbe8224a518b624308d7976ce2`。[类专项](../bootstrap/verify_classes.py) · [跨版本缓存](../target/self-host/work-1-v36-local-storage-cache.json)

M1 Pro 十轮 Release 对照中，100 万次局部对象与字符串处理的循环中位数从 22.84 降至 13.17 ms，峰值 RSS 从 46.89 降至 1.64 MiB。500 万次先绑定键值再插入 Map 的负载从 209.95 降至 128.69 ms，RSS 从 87.13 降至 1.75 MiB。5000 万次直接把数字转换传给 `Map.set` 的负载两版均约 1.39 秒。[可复现实测](../bootstrap/README.md#局部对象与字符串回收) · [原始样本](../target/benchmarks/v36-local-storage/comparison.json)

同一份冻结自举源码的 C 生成中位数为 92.19 和 93.67 ms，各十二轮。编译器二进制从 724,760 字节增至 741,800 字节。另有 63、64、65 和 1025 个 UTF-16 码元的正例，在 ASan/UBSan 下与 v35 输出逐字一致，覆盖内嵌 NUL、代理对和类实例传到外层的情况。[C 生成样本](../target/benchmarks/v36-local-storage/emission.json) · [存储边界](../target/self-host/work-1-v36-local-storage-boundaries.json)

29 项候选门禁通过，其中编辑器 46 项通过、零跳过。宿主补测文件特殊权限位，stage2、stage3 和 Rust 参考均通过。v36 已全局安装，仓库外核对全部 61 个源文件及运行库摘要。默认运行、格式化、C 生成、分模块热缓存和 `--source=ts` 入口均通过。独立复核已请求 work-3 与 work-17，待收回意见。[候选验收](../target/self-host/work-1-v36-local-storage-verified.json) · [宿主 I/O](../target/self-host/work-1-v36-local-storage-io-host.log) · [装机验收](../target/self-host/work-1-v36-local-storage-installed.json) · [协作讨论](talk.md)

## 2026-12-08 · 短字符串 Map 键与 Bun 对照

用户这次用 `Map<string, number>`，键由 `number` 的 `toString()` 生成。仓库根目录 `./main` 与按该文件默认重新构建的可执行文件 SHA-256 完全一致。原样负载五轮中位数为 Bun 916.13 ms、默认 XTS 5259.16 ms、Release XTS 778.36 ms。增加每张表的大小、动态键的读回及校验和后，Bun 与 Release XTS 分别为 940.06 和 943.56 ms，两边均输出 125049750000。[复现样本](../target/benchmarks/v37-map-number/baseline.json)

同一份生成 C 的八轮对照中，固定首张 256 桶和直接复用已有静态数字键分别从 910.75 ms 降到 757.59 和 764.96 ms。这两项用于归因。v37 在每个本机 64 位槽内保存最多四个 UTF-16 码元及长度，适用于各字符串键 Map。长键仍由对应集合存储持有。插入、查询、删除共用打包规则，扩容与回移移动完整槽位。[归因](../target/benchmarks/v37-map-number/attribution.json) · [集合设计](../docs/adr/0005-collections.md#集合的局部存储)

开发包的五轮实测中，带校验的 Release 负载从 926.11 降到 739.39 ms，Bun 为 921.22 ms。集合专项和类专项通过。独立审查核对了打包、借用、扩容、删除和冻结源码，并指出旧验收命令需要切到 v37，文档已更新。v36 与固定 seed 分别引导，四份 stage2/stage3 的 SHA-256 均为 `75f846b0f0675173930ef4bc6c9d3a0b08616bc11905c6c7a78dd42a13dd937c`。[开发包样本](../target/benchmarks/v37-map-number/development.json) · [集合专项](../bootstrap/verify_collect.py) · [双路径候选](../target/self-host/work-1-v37-map-inline-key-candidate/report.json)

首版在查询前也打包。419 万次混合命中查询由 95.00 和 106.22 ms 增到 113.72 和 120.80 ms，分别对应四码元和十六码元键。r2 直接用查询字符串计算哈希，判等时按槽位表示比较内容。短键在插入时打包，长键按集合寿命持有。工作区复测的短键为 96.01 → 88.57 ms，长键为 106.27 → 109.15 ms。同批带读回的插入负载为 925.77 → 759.49 ms。独立复核还用 Clang C11 检查了新旧专用容器宏。[首版查询对照](../target/benchmarks/v37-map-number/lookup-control.json) · [r2 开发查询对照](../target/benchmarks/v37-map-number/lookup-write-pack.json) · [r2 开发插入对照](../target/benchmarks/v37-map-number/write-pack-development.json)

冻结 r2 的七轮原样对照中，v36 Release、v37 r2 Release 和 Bun 分别为 777.73、612.55 和 905.28 ms，带读回校验值的三组分别为 912.34、752.01 和 943.56 ms。14 轮独立查询对照中，短键从 92.70 降至 85.55 ms，长键为 103.13 和 102.64 ms。两类以相同键、命中率和校验值复测。空键和 U+0001 的全哈希碰撞通过删除后读取验收。[插入对照](../target/benchmarks/v37-map-number/release-r2.json) · [查询对照](../target/benchmarks/v37-map-number/lookup-r2.json)

r2 与首版的编译器摘要相同。用同一编译器和同一运行库路径替换 `map.c`，冷构建重编三个对象，热构建全部命中，与禁用缓存的产物逐字一致。双路径自举和 29 项门禁通过，其中编辑器 46 项通过。文件特殊权限位在宿主补测通过。全局已从 v36 切换到 v37 r2，仓库外核对 61 个安装文件。全局编译器构建的 Release 产物五轮中位数为 604.45 ms，同场 Bun 为 907.78 ms。[缓存验收](../target/self-host/work-1-v37-map-inline-key-r2-cache.json) · [候选门禁](../target/self-host/work-1-v37-map-inline-key-r2-verified.json) · [装机验收](../target/self-host/work-1-v37-map-inline-key-r2-installed.json) · [装机对照](../target/benchmarks/v37-map-number/installed-comparison.json)

## 2026-12-08 · net 同步 IPv4 TCP

v38 增加 `net` 标准模块。它从所选 `std.xts` 的同目录解析，并接入缓存和 VS Code 命名空间补全。回环示例用临时端口验证监听、连接、接收连接、双向收发、EOF 和关闭。C 代码对照确认只在引入 `net` 的程序生成套接字运行库。安装后的 Release 示例只动态链接 macOS `libSystem`。[标准库](../stdlib/net.xts) · [接口规格](../docs/spec.md#28-原生-tcp-标准模块) · [示例](../examples/net-loopback.xts)

独立复核检查了线程内句柄作用域、裸指针调用检查和分模块 C ABI。规格写明独立运行库实例各自持有句柄，以及 Darwin 多线程宿主的描述符继承边界。专项加入同线程的 XTS → C → XTS 回调，验证内层创建的套接字保留到最外层退出，并在整程序 ASan/UBSan 构建和分模块动态库中检查 C 缓冲区及描述符计数。连接拒绝用例在编译后释放预留端口，避免 Darwin 上绑定后未监听的套接字使探针超时。[运行库](../src/runtime/net.c) · [TCP 专项](../bootstrap/verify_net.py)

v37 r2 和固定 `seed-v3-switch` 双路径自举一致。候选 30 项通过，加载器两代各 26 项，VS Code 47 项且零跳过。全局安装 v38 和扩展 0.1.32 后，从仓库外核对 65 个源码资源及 9 个扩展文件，运行回环、分模块缓存和真实 VS Code 扩展宿主。冷热构建分别重编 3 个对象和命中 3 个对象。下一代可从 `work-1-v38-net-candidate` 引导。[候选包](../target/self-host/work-1-v38-net-candidate/report.json) · [门禁](../target/self-host/work-1-v38-net-verified.json) · [装机](../target/self-host/work-1-v38-net-installed.json)

## 2026-12-08 · VS Code 函数定义跳转

原生 `--definition` 读取编辑器缓冲区，复用类型检查已选中的函数调用目标，返回声明名的 UTF-8 范围。VS Code 将该范围换算为 UTF-16 位置。跨文件依赖使用保存内容，比较已打开目标时容许纯行尾差异。独立复核覆盖了 Unicode 路径、同名重载、类方法、嵌套调用、二义性和参数位置，并核对普通检查协议。尚未写入磁盘的入口、未能绑定的调用和 `json.stringify` 等特殊内建目前没有定义目标。[协议](../docs/spec.md#31-命令行) · [编辑器](../editors/vscode/README.md#go-to-definition)

全局 v38 实测确认普通箭头表达式、函数类型和具名函数作值均待实现。原生回调的阶段安排已记入路线图，先从无捕获的写法及函数值传参开始。[原生语言路线](../docs/roadmap.md#原生-xts-语言主线)

v38 和固定 seed 双路径引导 v39，stage2/stage3 产物一致。最终 30 项门禁和 50 项编辑器测试通过。全局 v39 和 VS Code 0.1.33 在仓库外通过 8 个 CLI 定义查询、6 个非法输入及真实 VS Code 命令。下一代可从 `work-1-v39-definition-candidate` 引导。[候选验收](../target/self-host/work-1-v39-definition-acceptance.json) · [装机验收](../target/self-host/work-1-v39-definition-installed.json)

## 2026-12-08 · 原生函数值与无捕获箭头

首版支持无捕获箭头、具名函数作值、精确重载选择、函数值传参与返回，以及跨模块间接调用。具名函数和箭头都使用带签名的 C 函数指针。编译器显式保持先求值被调用表达式，再从左到右求值实参的顺序。块箭头按显式返回类型或期望签名检查非 `void` 返回，表达式箭头可推导返回类型。专门降低的 `json.stringify` 拒绝直接转换为函数值，可用带类型的箭头转发它的普通调用。[语言规格](../docs/spec.md#29-原生函数值) · [可运行示例](../examples/callbacks.xts)

独立复核覆盖跨模块高阶回调、局部变量遮挡、非法捕获、未初始化函数值、借用和 C ABI 边界。严格 C11、ASan/UBSan 和函数指针类型检查通过。纯回调程序在 `-O0` 下没有分配符号。专项还复测了回调实现变化后的分模块缓存、JSON 内建边界及 VS Code 回调签名补全和推导提示。[专项](../bootstrap/verify_functions.py) · [编辑器测试](../editors/vscode/test/functions.test.js)

v39 和固定 seed 的两条引导链一致，31 项候选门禁和 52 项编辑器测试通过。全局 v40 和 VS Code 0.1.34 在仓库外运行回调示例。真实扩展宿主验证了补全、提示、捕获诊断和格式化。后续可以从 `work-1-v40-function-values-candidate` 引导。[门禁](../target/self-host/work-1-v40-function-values-acceptance.json) · [装机验收](../target/self-host/work-1-v40-function-values-installed.json)

## 2026-12-08 · 原生闭包逃逸与共享绑定

捕获存储一份共享绑定，每次执行局部声明或进入函数生成独立存储。内层箭头可经由中间箭头获取祖先的 binding。项目包含捕获时，函数值传递带类型的代码和环境，具名调用沿用已有符号。原生入口分配区负责释放闭包环境和捕获存储。[闭包示例](../examples/closures.xts) · [语义](../docs/spec.md#29-原生函数值)

独立复核通过跨模块 class/string 寿命、捕获别名、循环体、词法遮挡及 ASan/UBSan。C 宿主对重复原生入口计数，确认退出后存活分配为零。普通示例和无捕获回调生成的 C 与 v40 逐字节相同。增量构建在引入捕获改变函数值布局时重编受影响的对象，下一次命中全部对象。[回归](../bootstrap/verify_functions.py)

v40 和固定 seed 双路径引导 v41，31 项候选门禁和 52 项编辑器用例通过。全局 v41 与 VS Code 0.1.35 已安装，在仓库外验证运行以及真实补全、提示、格式化和不安全捕获诊断。网络阶段从 `work-1-v41-closures-candidate` 引导。[门禁](../target/self-host/work-1-v41-closures-acceptance.json) · [装机验收](../target/self-host/work-1-v41-closures-installed.json)

## 2026-12-08 · 同步 IPv4 UDP

`net` 新增 `bindUdp`、`sendTo`、`receiveFrom`、`receiveFromInto` 和 UDP 的 `close` 重载。UDP 返回发送者、已复制长度和截断标记。零容量通过本地临时字节消费一个报文，空报文调用系统发送。UDP 句柄与 TCP 监听和流分别校验类型，沿用现有代数退役和原生入口回收。UDP 的 `localPort` 字段区分匿名 TCP `close({ handle, port })` 的重载。[规格](../docs/spec.md#210-原生-udp-数据报) · [回环例子](../examples/net-udp-loopback.xts)

开发版宿主验证回环、独立系统对端、空发送、零容量接收、截断后下一条报文、错误句柄和 C 切片回收。独立复核覆盖 TCP 旧重载、三类句柄隔离、`EINTR` 和严格 C11。两条 v42 自举链的编译器摘要均与 v41 相同，新的标准库、运行库和示例由包内资源提供。[UDP 专项](../bootstrap/verify_udp.py)

v42 的 32 项候选门禁和 52 项编辑器测试通过。全局安装后核对 68 个源码资源，从仓库外运行闭包、TCP 和 UDP 示例。真实 VS Code 0.1.35 提供 TCP/UDP 的 12 项补全。后续可从 `work-1-v42-udp-candidate` 引导。[门禁](../target/self-host/work-1-v42-udp-acceptance.json) · [装机验收](../target/self-host/work-1-v42-udp-installed.json)

## 2026-12-09 · 同步 IPv6 TCP

`net.ipv6(address, port, scopeId?)` 构造 IPv6 地址，`listen` 和 `connect` 由端点类型选择 IPv4 或 IPv6。IPv6 套接字开启 `IPV6_V6ONLY`，两种地址族共用流读写、EOF、关闭与入口清理。[IPv6 示例](../examples/net-ipv6-loopback.xts) · [TCP 规格](../docs/spec.md#28-原生-tcp-标准模块)

独立复核发现 Darwin 的 `inet_pton` 会接受带 `%` 后缀的地址。运行库现对 `%` 显式报参数错误，正式专项覆盖数字和接口名两种后缀。严格 C11、ASan/UBSan 验证了失败前无套接字分配、地址布局、错误关闭及与 v42 相同的 IPv4 调用顺序。原路径替换运行库后，缓存保留 2 个命中、重编 1 个对象，下一次 3 个对象均命中。[IPv6 专项](../bootstrap/verify_ipv6.py) · [缓存回归](../target/self-host/work-1-v43-ipv6-r2-cache.json)

在 macOS arm64 先通过 IPv6 `::1` 双向收发与 EOF，再通过 IPv4 TCP 和 IPv4 UDP 专项。v43 r2 的两条引导链使用同一份 69 文件快照，四份编译器二进制与 v42 一致，变化通过随包的标准库、运行库和示例交付。[引导报告](../target/self-host/work-1-v43-ipv6-r2-candidate/report.json)

并行工作修改了首轮验收脚本，完整性校验拒绝出报告。用隔离的脚本、Rust 参考和 0.1.35 编辑器快照重跑，33 项门禁和 52 项编辑器用例全部通过。v43 r2 已安装到全局 `xtsc`，从仓库外按原顺序运行三个示例，并用真实 VS Code 扩展宿主验证 IPv6 签名补全。[候选验收](../target/self-host/work-1-v43-ipv6-r2-acceptance.json) · [装机验收](../target/self-host/work-1-v43-ipv6-r2-installed.json)

## 2026-12-09 · 同步 IPv6 UDP

在 v44 异步基线上扩展 `net`。IPv6 使用独立套接字句柄类型。接收返回按值保存的 IPv6 地址和数字区域，`sendTo` 可直接接受回传地址。IPv4 的匿名套接字记录和原有收发 API 继续通过重载检查。[规格](../docs/spec.md#210-原生-udp-数据报) · [示例](../examples/net-udp-ipv6-loopback.xts)

独立 C11、ASan/UBSan 验证 IPv6 负载上界、`IPV6_V6ONLY`、报文截断、失败重试、句柄隔离和无残留描述符。模拟来端以包含非零高位的 IPv6 地址和非零 `scopeId` 验证生成 C 的 ABI 往返。实机专项覆盖 `::1`、独立系统对端、跨地址族拒绝、旧 IPv4 匿名关闭和增量冷热缓存。v45 的 74 项源码资源在固定 seed 和上一代两条链上得到完全一致的编译器产物。[回环专项](../bootstrap/verify_udp_ipv6.py) · [引导报告](../target/self-host/work-1-v45-udp6-candidate/report.json)

隔离候选验收 35/35，VS Code 用例 54/54，均零跳过。v45 已全局安装，仓库外运行 IPv6/IPv4 的 UDP 和 TCP 及 `await os.sleep` 定时器。真实 VS Code 0.1.37 通过新 UDP 重载补全验收。[候选验收](../target/self-host/work-1-v45-udp6-acceptance.json) · [装机验收](../target/self-host/work-1-v45-udp6-installed.json)

## 2026-12-09 · 异步 TCP 回环

从 v46 r3 增加已建立 TCP 流的 `readAsync`、`writeAsync`，以协程帧中的固定字节数组收发。`os.join` 在同一事件循环中运行两个具名异步函数。回环让一端先等待，另一端在定时器触发后才发起发送。[规格](../docs/spec.md#212-异步-tcp-收发) · [示例](../examples/net-async-loopback.xts)

Darwin 在发送缓冲区饱和时可能阻塞仅使用 `MSG_DONTWAIT` 的发送。首次异步读写将该流切换为 `O_NONBLOCK`，瞬时不可用时注册一次性就绪等待。真实 IPv4 背压试验验证了等待写入时定时器仍能触发。同步接口在已切换的流上继续等待传输。[背压探针](../bootstrap/async_tcp_backpressure_probe.c)

独立复核覆盖括号分组、局部遮蔽、读写缓冲区、`os.join` 实参顺序、再次分配失败的清理，以及相同描述符复用后的过期句柄。复核发现缓冲区类型首次驻留时会读到旧类型表快照，r2 已调整类型驻留顺序。两条自举链冻结同一份 78 文件源码，四份 stage2/stage3 一致。[原生专项](../bootstrap/verify_async_tcp.py) · [引导报告](../target/self-host/work-1-v47-async-tcp-r2-candidate/report.json)

v47 r2 的 36 项候选门禁和 54 项编辑器测试全绿，已全局安装。仓库外确认 `waiting for ping`、`timer fired`、`received ping`、`received pong` 的顺序，复验同步 IPv4/IPv6 UDP/TCP 和原异步示例。真实 VS Code 0.1.38 补全异步读写与 `os.join`。[门禁](../target/self-host/work-1-v47-async-tcp-r2-acceptance.json) · [装机](../target/self-host/work-1-v47-async-tcp-r2-installed.json)

## 2026-12-09 · 异步 TCP 服务端

新增 `acceptAsync`、循环体和分支内的直接 `await`、带时间上限的异步读取，以及 `os.workers` 固定工作任务组。一个 worker 同时持有一条连接。独立复核确认循环回边、超时竞争、关闭唤醒与收发缓冲区寿命，并在 r2 拒绝丢弃 `acceptAsync` 的连接结果。[语义](../docs/spec.md#213-异步-tcp-服务端) · [示例](../examples/net-async-server.xts)

IPv4 和 IPv6 实机测试用两个空闲客户端占满 worker，第三个客户端先排队。一个连接释放后第三个收到回包，另一个空闲连接仍保持等待，随后超时关闭。候选按相同脚本复验正常、增量、ASan/UBSan 和原定时器路径。[多客户端专项](../bootstrap/verify_async_server.py)

v48 r2 的 37 项候选门禁和 54 项编辑器测试通过。全局安装了编译器与 VS Code 0.1.39，并从仓库外复验 IPv4、IPv6 多连接和真实补全。[门禁](../target/self-host/work-1-v48-async-server-r2-acceptance.json) · [装机](../target/self-host/work-1-v48-async-server-r2-installed.json)

## 2026-12-09 · 最小 HTTP/1.1 健康端点

v48 r2 服务端完成门禁和装机复验后继续实现。`http.healthStatus` 解析最多 4 KiB 的请求头，服务端在两秒总时限内合并分段输入。`GET /health` 返回 200，每条连接处理一次请求。新增 `writeAsync` 偏移，以每次实际写入量推进。独立复核覆盖 Host 拒绝、截止时间与最后一段数据竞争，以及先部分写入再等待就绪的偏移寿命。[语义](../docs/spec.md#214-http11-健康端点) · [示例](../examples/http-health-server.xts)

v49 以 v48 r2 和固定 seed 双路径引导，四份 stage2/stage3 一致。38 项候选门禁和 54 项编辑器用例通过，HTTP 专项含 `curl`、碎片化首部和每次最多七字节的发送。已全局安装，并从仓库外复验 HTTP、异步 TCP 与真实 VS Code 0.1.39。[门禁](../target/self-host/work-1-v49-http-health-acceptance.json) · [装机](../target/self-host/work-1-v49-http-health-installed.json)

## 2026-12-09 · 定时器声明跳转

v49 的定时器内建调用保留了操作编号，漏记源模块及声明节点。v50 修复检查器的调用记录，命名空间、具名导入和括号包裹的 `sleep` 调用都能跳到标准库。独立复核确认代表用例的整体及四模块拆分 C 与 v49 一致，定时器仍按原有路径调度。[实现](../compiler/typecheck.xts) · [回归](../editors/vscode/test/definition.test.js)

v49 和固定 seed 双路径得到相同的 v50 stage2/stage3。55 项编辑器用例和异步、网络、包资源专项通过。已全局安装并在仓库外核对 81 个安装源文件、实际定时器运行和 VS Code 0.1.39 的“转到定义”。[专项](../target/self-host/work-1-v50-timer-definition-regression.json) · [装机](../target/self-host/work-1-v50-timer-definition-installed.json)

## 2026-12-10 · HTTP 路由和固定长度正文

先交付 v51 的请求头解析、路由匹配和响应头编码。两个阶段编译器均验证了健康检查、16 字节中文正文、7 字节短写续传和慢首部并发。v51 从 v50 与固定 seed 双路径引导，通过专项和 55 项编辑器回归，装机后从仓库外复验两个 GET，再进入回显实现。[路由专项](../target/self-host/work-1-v51-http-routes-regression.json) · [路由装机](../target/self-host/work-1-v51-http-routes-installed.json)

v52 增加固定长度 `POST /echo`。保留请求头末尾所在读缓冲的剩余数据，逐字节回显最多 16 KiB。首部和正文共用两秒读取预算。独立复核通过 4 KiB 首部与 16 KiB 正文同批输入、慢正文与中文 GET 并发、强制短写及严格 C11 的 ASan/UBSan。全局装机后从仓库外通过三路回环和 HTTP 补全协议。对于已上传额外正文的超限请求，`curl` 收到完整 413，继续读到 EOF 的裸 TCP 客户端可能看到连接重置。[实现](../examples/http-health-server.xts) · [专项](../target/self-host/work-1-v52-http-echo-regression.json) · [装机](../target/self-host/work-1-v52-http-echo-installed.json)

## 2026-12-10 · HTTP 持久连接

v53 从已装机的 v52 继续实现。http_connection 支持 Connection 列表和响应编码，http_persistence_test 维护回环与短写专项，http_persistence_review 独立复核。服务端跨请求保留读取游标，按序写回最多 16 个响应。首部、正文各阶段共用同一个两秒读预算，已复用连接无新字节时静默关闭，部分请求超时回复 408。写等待仍沿用原异步 TCP 接口，写入截止单独排期。[规格](../docs/spec.md#214-http11-路由和正文)

v52 和固定 seed 两条自举链一致。HTTP 原生及逐次最多七字节的严格 C11、ASan/UBSan 构建通过，异步 TCP、包资源及 55 项编辑器回归通过。独立复核覆盖 4 KiB 首部、16 KiB 正文和后续请求同批输入。全局安装后从仓库外用 curl 验证两条 URL 只建立一条连接，并复验流水线、连接关闭和补全重载。[专项](../target/self-host/work-1-v53-http-keepalive-regression.json) · [装机](../target/self-host/work-1-v53-http-keepalive-installed.json)

## 2026-12-10 · 异步 TCP 写入截止

v55 在 v54 的 time/os 模块拆分上加四参数 `net.writeAsync`。write_deadline_runtime 复用单调时钟截止和套接字就绪回调，write_deadline_frontend 接入参数和补全，write_deadline_verify 负责真实背压。write_deadline_review 独立复核 C 发射和总时限。HTTP 响应头和正文共用两个阶段之间连续的两秒写预算，超时结束连接并释放 worker。[规格](../docs/spec.md#212-异步-tcp-收发) · [实现](../examples/http-health-server.xts)

独立回环填满了真实 TCP 发送缓冲，45 毫秒等待返回错误码 7，关闭唤醒返回 9。HTTP 的 2 MiB 压力副本在两个慢读连接都实际触发 EAGAIN 后，约两秒释放 worker，排队的健康请求获得处理。v54 同条件等待 3.059 秒仍未释放。中途放行部分数据再堵塞时，v55 在首次阻塞后 2.000 秒关闭，将每次写都重开两秒的对照在 3.560 秒关闭。实际示例保持 16 KiB 回显上限。[HTTP 验收](../bootstrap/verify_http_health.py)

双路径自举一致，冻结类型检查、C 生成、异步网络、包资源和 56 项编辑器回归通过。全局安装后从仓库外复验 HTTP 和时间示例，真实 VS Code 0.1.40 核对了新增重载补全及声明跳转。work-3 的后续 fs 拆分以 v55 冻结包引导，独立保留工作区改动。[专项](../target/self-host/work-1-v55-write-deadline-regression.json) · [装机](../target/self-host/work-1-v55-write-deadline-installed.json)

## 2026-12-10 · HTTP 公共接口与补全

v57 在 v56 的 fs 拆分上增加 `http.createServer` 和 `http.fetch`。http_server_api_design 抽出现有异步循环，http_fetch_api_design 接系统 libcurl，http_api_frontend 扩展直接只读切片回调和跨挂起的同步函数值。work-1 负责原生 UTF-8 文本编码、按需发射、编译器自举和扩展交付。服务端保留 keep-alive、回显、短写与读写预算。客户端首版提供同步 GET、系统 TLS 验证和有上限的 UTF-8 正文。[规格](../docs/spec.md#http-服务端与客户端入口)

双路径自举产物一致，HTTP 客户端和服务端、函数值、ABI、C 生成、类型检查、异步 TCP 和 57 项编辑器用例通过。独立复核还验证 HEAD 后的流水边界、204/304、跨请求闭包以及不可信证书拒绝。全局安装 v57 和 VS Code 0.1.43。仓库外实测程序和真实扩展宿主的补全与定义跳转。[专项](../target/self-host/work-1-v57-http-api-regression.json) · [装机](../target/self-host/work-1-v57-http-api-installed.json)

### 2026-12-10 · v58 异步 HTTP 客户端

fetch_async_runtime 负责 libcurl multi 与事件循环，fetch_async_check 负责声明绑定和补全，fetch_async_tests 负责确定性并发测试和真实扩展宿主，work-1 负责 C 发射、自举和安装。每循环最多 64 个请求。标准库保留 URL、超时和 `FetchResult` 的契约。慢响应扣住剩余正文，直到同循环第二条请求完成、定时器触发并发出放行请求。[规格](../docs/spec.md#http-服务端与客户端入口) · [示例](../examples/http-fetch-async.xts)

最终 r2 由 v57 与 `seed-v3-switch` 分别引导，87 个源码文件一致，四份 stage2/stage3 二进制摘要均为 `2da4559073335e445420fdd04be00d5b9f9b6e941e9a093f5548fce569fa29ad`。独立复核覆盖跨模块普通与热增量构建、按需发射、截断响应、无长度 UTF-8 响应和并发上限。生成 C 的严格 C11、ASan/UBSan 和自签名证书拒绝均通过。[原生专项](../target/self-host/work-1-v58-async-fetch-native.json)

39 项发布门禁和 58 项编辑器测试通过，无跳过。已安装全局 v58 与 VS Code 0.1.44。用仓库外样例复验普通、增量冷构建和热构建，实际扩展宿主验证两个 `Promise<FetchResult>` 补全与相应声明的跳转。[门禁](../target/self-host/work-1-v58-async-fetch-acceptance.json) · [独立复核](../target/self-host/work-1-v58-async-fetch-independent.json) · [装机](../target/self-host/work-1-v58-async-fetch-installed.json)

### 2026-12-10 · HTTP/1.1 分块上传

在 v59 r2 隔离源码上为 `POST /echo` 接入 `Transfer-Encoding: chunked`。解码沿用每连接的异步读缓冲和两秒总读取期限，复用请求头缓冲校验扩展和尾部字段。正文、分帧行和总分帧字节分别限制为 16 KiB、4 KiB 和 128 KiB。连接保留终止块后的下一请求。双路径自举的 87 个源码文件一致，四份编译器摘要均为 `a279fe74d8d0e2bb14e2bd1a29a7e03fecd260042ed212b3a6d7e946b49366dc`。与 v59 r2 冻结源码相比只改 `stdlib/http.xts`。[规格](../docs/spec.md#214-http11-路由和正文) · [专项](../bootstrap/verify_http_health.py)

独立复核用 ASan/UBSan 检查 43 处分段、不同正文边界、16,384 个单字节块以及流水线请求，下一请求的首部缓冲尾部保持清零。两代验证了 `hasChunked`、旧 `healthStatus` 和未消费正文时关闭连接。work-18 r7 已纳入完整 HTTP 文件，但其 GC C 发射仍在普通 HTTP 编译中缺少对象运行时类型，已记录交接。[HTTP 复核](../target/self-host/work-1-http-chunked-review.json) · [work-18 复核](../target/self-host/work-1-http-chunked-work18-review.json)

用 v59 r2 对应的 JSON 夹具重跑冻结门禁，39 项套件及其 59 项编辑器测试全部通过。已全局安装 `work-1-http-chunked-candidate-a4a5228d8aee` 并从仓库外复验 curl 分块上传、慢上传期间的并发请求、持久连接、增量缓存和严格 C11 下的短写。VS Code 继续用已安装的 0.1.45。[门禁](../target/self-host/work-1-http-chunked-acceptance.json) · [装机](../target/self-host/work-1-http-chunked-installed.json)
