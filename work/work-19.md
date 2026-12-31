# work-19 · Windows x64 与下一阶段路线图

## 2026-12-12 · 范围

以本地 Windows 便携包和 macOS v77 历史记录为依据，核对 [路线图](../docs/roadmap.md) 与 [项目状态](../docs/status.md)。保留原生 XTS 优先、TS 迁移暂缓的安排，标明需要人做决定的设计和已具备验收条件的工作。

本轮修改 `docs/roadmap.md`、`docs/status.md`、`docs/spec.md` 和 `bootstrap/` 下的基准、测试及说明。使用本地包内的 stage2 和 LLVM-MinGW 测量启动、检查、无缓存编译和编译器自建。核对运行输出与二进制摘要，区分完整构建和缓存命中。macOS 数据沿用原记录。

## 本机结果

- 便携包 stage2 和 stage3 摘要均以 `4512d2c30d15` 开头。重新运行 `verify_windows.py`，编译 51 个示例并核对其中 16 个的输出。自举 Python 测试 16 项通过，1 项依赖 macOS 签名与运行环境跳过，独立的 Mach-O 字节检查已通过。
- [基准](../bootstrap/README.md#windows-x64-构建基线) 每项预热后取 21 个样本。10,104 行与 100,104 行完整构建 p95 分别为 916.1 与 5,790.3 毫秒。stage2 自编 p95 为 8,205.0 毫秒，产物与包内编译器摘要一致。Windows 仅有无缓存基线，增量请求会被基准入口明确拒绝。
- [KV 快照专项](../bootstrap/README.md#windows-kv-快照专项) 使用两代编译器和工作区源码入口复跑。覆盖有序写入、替换失败、解除限制后重试、损坏快照、容量和重启恢复。Windows 仅运行整程序构建。macOS 的签名、分模块和恢复流程本轮未复跑。

## 接续

建议把 `examples/http-kv-snapshot.xts` 作为有序遍历和 Map JSON 编码的回归用例，保留现有双表实现作为对照，直到替代方案也通过写盘失败与恢复测试。Windows 构建先验证缓存正确性和真实命中，再按 52 模块固定样本测量。常驻检查、异步连接及正式发布仍按[路线图建议](../docs/roadmap.md#下一批工作建议)分项推进。

## P0 · Windows 缓存与有序遍历

继续负责两条主线。Windows 驱动、宿主和自举脚本负责整程序 C/ABI 与目标文件的复用、失效和重新链接。编译器类型检查、C 生成、`collect`、`map.c` 与 VS Code 扩展负责原生 `forEach`。按两条自举路径比对 stage2 和 stage3，用缓存专项、全部集合类型、编辑器、示例与 KV 快照回归验收，保留上一份便携包。

### 本机验收

- 入口为 `dist/xtsc-windows-x64-p0/stage2/xtsc.exe`。工作区 Rust seed 与上一版 stage2 两条路径生成的 stage2、stage3 均为 `b2c6b64d362d3e5989c3deaeb4d729813cd213547179cf8740e4b30020f80d75`。便携 ZIP 摘要为 `074de79ce54a2fd8c2f2d143f408e5b21e89e7e9b99f474e618b4b4da4165bf5`。在含中文与空格的目录解压，PATH 无 Clang 时通过示例和缓存复用。
- [缓存专项](../bootstrap/verify_windows_cache.py)覆盖两个阶段复用、源文件与导入、运行库内容、Clang 配置、优化级别、损坏重建、外部链接变更、失败回滚、并发与清理。[21 次对照](../bootstrap/README.md#windows-整程序缓存)热构建 p95 为 528 毫秒。10 万行和编译器自建只补跑一次各模式字节对照，未计入本轮性能结论。
- [遍历专项](../bootstrap/verify_collection_order.py)覆盖全部 40 种集合、扩容与回移、更新、删后重插、嵌套与别名修改。ASan 和 UBSan 通过强制碰撞、零值、字符串保存与局部桶释放检查。Windows 编译 52 个示例、核对 17 个输出。KV 双表保留，两代服务均通过写盘失败与重启验证。
- Rust 测试通过 112 项，格式和 Clippy 通过。Python 自举测试通过 16 项，跳过 1 项。扩展 0.1.55 的 Node 测试通过 62 项、跳过 11 项。Windows 本机依照 `package-vsix.sh` 的文件清单和清单模板，用 Python 打包并核对 VSIX 内容。未安装到用户环境，未验收真实编辑器宿主，未复跑 macOS。
- 候选包的 131 个源码文件与工作区自举清单一致。新增示例和 Windows 构建驱动通过 `xtsc fmt --check`。旧包和候选包的 `stdlib/collect.xts` 都有 CRLF 差异，忽略行尾后 `compiler/codegen.xts` 和 `compiler/typecheck.xts` 分别都有 27、84 处格式差异，保留原排版。`git diff --check` 通过。

接下来建议先把字符串键 Map 的 JSON 编码与旧快照逐字节对照，再移除键序表。Windows 继续测量预处理、工具链校验和重新链接的分项开销，再做分模块增量。

## P1 · Map JSON 与 Windows 分模块构建

沿用 work-19。先修改类型检查、JSON 写入器、KV 示例及回归，逐字节对照 P0 双表快照、容量和失败恢复。Windows 驱动复用现有 C 分段与原生模块依赖信息，核对模块命中、编辑失效、链接结果和两条自举路径。保留 P0 包作为参照。

### P1 本机验收

- 入口为 `dist/xtsc-windows-x64-p1-r2/stage2/xtsc.exe`。工作区 Rust seed 和 P0 的 stage2 分别引导，两个包的 stage2 和 stage3 产物及 133 个源码文件摘要一致。编译器 SHA-256 为 `c624a87423df87fe60df5bed22962320d3149fbcf1b3f5d0666c980876fd19db`。便携 ZIP 含 9,218 个文件，SHA-256 为 `bf8ad6300cda5b675279f488f95aea5365fad4dccd465bf6fa125b50643662da`。在中文空格路径解压并逐文件校验。PATH 没有 Clang 时，stage2 首次运行 Map JSON 编译 4 个模块，stage3 随后全部命中。
- [Map JSON](../bootstrap/verify_json.py) 覆盖七种值、空表、可空参数、转义、2,048 个键增删重插及不支持的类型。两代编译器均通过集合、JSON 和 KV 专项。扫描、查找及 UTF-16 用例在两种 locale 配置下各通过 1,342 项。集合 ASan、UBSan 探针通过。
- [KV 快照](../bootstrap/verify_http_kv_snapshot.py) 使用整程序和分模块构建，对照旧双表服务互读并重写快照，同一输入文件逐字节一致。已验证写入失败时的新增和覆盖、重试、损坏拒绝、256 KiB 边界、连续 24 次满容量更新和重启。另用工作区源码和候选 stage2 复跑。
- [分模块增量构建](../bootstrap/README.md#windows-分模块构建) 通过跨阶段命中、私有编辑、布局编辑、运行库变更、单模块损坏恢复、DLL 头文件和导出调用、失败清理与外部重链接。整程序和分模块各编译 53 个示例并核对其中 18 个输出。分模块重编编译器自身先编译 21 个模块，随后全部命中，冷、热 PE 摘要相同。
- 对照目录 `dist/xtsc-windows-x64-p1` 使用串行预处理和工具链校验。与并行版交替运行 21 次，Release 无改动、私有函数体、公开布局的 p95 分别从 611.1、674.7、769.6 毫秒降到 521.4、587.5、672.2 毫秒。两版与各自的禁用缓存分模块产物逐字节一致。无改动和私有函数编辑尚未达到 100、300 毫秒的目标。
- Rust 测试 112 项及格式、Clippy 通过。Python 测试 17 项通过，1 项限 macOS。扩展 0.1.55 增加 Map JSON 诊断用例，沿用既有语法和补全。Node 测试 62 项通过，10 项依赖 Unix shell、1 项依赖符号链接权限而跳过。Windows 文件占用会使 Cargo 无法替换正在使用的检查服务，Rust 与扩展测试已依次复跑。
- Windows 驱动、共享驱动辅助模块和 3 个示例通过格式检查。共享驱动、类型检查和生成器已有的换行缩进差异保留。Rust seed 和自举编译器均通过未覆盖 Windows 宿主文件时的 `compiler/driver.xts` 静态检查。本轮未执行 macOS 运行测试、真实 VS Code 宿主验收或全局安装。

下一步按[路线图](../docs/roadmap.md#下一批工作建议)先对齐 XTS 常驻检查协议与单次检查，再推进异步 TCP 主动连接。

## 常驻检查服务

接续 Windows 路线图。先对齐 Rust 的 v2 帧协议及自举驱动单次 check、lint 输出，再验证模块和函数复用、依赖失效、失败恢复及编辑器的启动与回退。改动 compiler、Windows 宿主、bootstrap、编辑器测试及文档。保留 P1 r2 的便携包。

### 常驻检查验收

- Windows x64 候选目录为 `dist/xtsc-windows-x64-check-server`。工作区 Rust seed 和 P1 r2 的 stage2 分别引导，两条路径 135 个源码摘要及 stage2、stage3 产物一致。编译器 SHA-256 为 `a52894002eb32bcc4274da69c4da5cdaf908863ba4b02a140d22a5be93a20e40`。便携 ZIP 含 9,220 个文件，SHA-256 为 `0fdebcd67a95f28e5e55d254b9c43a701e0f038456b4622cc08bfccda9aaf790`。中文空格路径解压后逐文件校验，PATH 无 Clang 时通过服务专项及四个运行示例，Map JSON 跨阶段命中 4 个模块。
- [自举服务](../compiler/check_server.xts)与 [VS Code](../editors/vscode/check-client.js) 使用 v2 帧协议。每轮重新读取依赖，按路径、顺序和字节复用 AST，完全相同的图重发上次成功 JSON。符合条件的普通函数复用类型提示和调用信息。读请求、错误恢复、失效边界及限制见[编辑器 ADR](../docs/adr/0003-incremental-editor-check.md)。
- [专项](../bootstrap/verify_check_server.py)对两代各执行 41 次逐字节对照，另测路径和协议错误、EOF 与会话清理。通过 LLVM-MinGW 重编 stage2 的 `driver.c` 和 `windows_host.c`，启用 ASan、UBSan 后复跑专项通过。两代分别对包内 58 个顶层示例重复 check 与 lint，各 232 帧匹配。stage3 在同一进程内交替运行 3,600 条成功、解析错误和类型错误请求，输出一致。按每 600 条采样，最后四次进程私有内存均为 1,588 KiB。
- [编译器计时](../bootstrap/results/2026-12-12-windows-x64-check-server.json)每组 21 次。修改 500 个函数中的首个函数体时，顺序检查与 lint 的中位数从 42.13 降至 10.55 毫秒。修改编译器入口末尾注释时从 226.64 降至 153.45 毫秒。
- 扩展 0.1.56 使用原打包脚本的清单和模板在 Windows 生成 VSIX，已在隔离目录安装并核对版本。VS Code 1.148.0 的[测试宿主](../editors/vscode/test/extension-host.js)载入已安装文件，验证中文路径、打开、错误及警告位置、修复和推导提示。两种配置的日志分别确认 57 次传输。首轮每组预热 1 次，单次进程和常驻服务从保存到收到两类诊断的中位数为 74.8 和 89.1 毫秒。复测反转顺序、预热 6 次并分段计时，分别为 74.8 和 74.5 毫秒。扩展内部 check 中位数从 32 降至 2 毫秒。小文件保存总时间未观察到稳定改善。[数据与复测步骤](../bootstrap/README.md#windows-常驻检查服务)
- 整程序和分模块各编译 53 个示例并核对 18 个输出。编译器自身按模块重建，初次重编 23 个，随后全命中，两个 PE 逐字节一致，重建的服务自检与便携包单次命令一致。通过构建缓存、KV 新旧快照互读、JSON、集合及集合 ASan、UBSan 专项。
- Rust 格式、Clippy 和 112 项测试通过。Python 17 项通过，1 项限 macOS。Node 76 项通过，受沙箱权限影响的目录联接用例另行复跑通过。Rust 和自举编译器均检查了 Windows 快照与未替换宿主的共享入口。未做 macOS 运行验证，未改动全局编译器和 VS Code 配置。

下一批建议按[路线图](../docs/roadmap.md#下一批工作建议)推进事件循环上的异步 TCP 主动连接。

## 异步 TCP 主动连接

延续 Windows 优先的路线。接入 `await net.connectAsync(endpoint[, timeoutMs])`，复用现有端点、流和错误码。覆盖 IPv4、IPv6 回环、拒绝、超时、关闭和回收，核对两代自举编译器、常驻检查与编辑器。保留上一版检查服务便携包。

### 异步连接验收

- 当前入口为 `dist/xtsc-windows-x64-async-connect/stage2/xtsc.exe`。工作区 Rust seed 和 check-server 版 stage2 分别引导，两条路径的 136 个源码文件及阶段产物摘要一致。四份 stage2、stage3 编译器 SHA-256 均为 `01b88c993d6d9156e83534fe3a41fd98b78ea7c73c29eee6ee65345fc016d113`。便携 ZIP 共 9,221 个文件，SHA-256 为 `76038a32388a148c32f7179b18886285aa6bcce7e14485cf7fd718847ba40b70`。中文空格路径解压后逐文件核验，PATH 无 Clang 时跑通 5 个示例和常驻检查。新示例在 stage2 首次编译 3 个模块，stage3 全命中。
- [主动连接专项](../bootstrap/verify_async_connect.py)在两代上验证 IPv4、IPv6 的四种重载、参数求值顺序、端点跨挂起、冷热构建、EOF、过期句柄和错误诊断。32 个客户端与服务端共用同一个事件循环，全部收到预期回复。绑定但不监听的本机回环端口在两个地址族上都返回拒绝码 5，0 和 20 毫秒的短时限均返回 7。无效端点返回 1。
- [时序测试](../bootstrap/async_connect_probe.c)直接控制挂起槽位与就绪队列，循环 32 次验证即时超时、定时到期、就绪与超时竞争、提前关闭和槽位复用。另测定时器注册失败后清理。时序探针和生成的客户端通过 ASan、UBSan。已将异步收发和服务端专项适配到 Windows，复验发送背压、读写超时、关闭唤醒、跨模块等待和双 worker 接入上限。
- VS Code 1.148.0 隔离安装 `dist/static-ts-vscode-0.1.57.vsix`，核对 `net-connect-async` 片段和四个补全签名。测试宿主在中文路径下返回 `: IPv6Endpoint` 与 `: StreamResult`。丢弃连接结果时第 4 行出现 `async_connect_requires_binding`，改正后诊断消失并恢复提示。打开和两次保存的 5 次检查及 lint 均走常驻服务。
- 整程序和分模块各编译 54 个示例，核对其中 19 个输出。两代常驻检查各 41 次逐字节对照通过。缓存、JSON、集合、KV 新旧快照互读、格式与 Clippy、112 项 Rust 测试均通过。Python 17 项通过，1 项限 macOS。Node 76 项通过，沙箱限制的目录联接用例单独通过。Rust 和自举编译器均通过 Windows 和共享入口静态检查。
- 验收范围为 Windows x64 本机回环和独立 VS Code 宿主，未改全局安装。工作池等待 I/O、独立 DNS 和 macOS 运行验收仍待推进。[Windows 复现步骤](../bootstrap/README.md#windows-异步-tcp-主动连接)

下一批优先复测 Windows 52 模块的预处理与重链接成本，见[路线图](../docs/roadmap.md#下一批工作建议)。

## Windows 增量构建提速

以 async-connect 便携包为对照，缩减 Windows 入口的预处理和分模块链接开销。改动限 Windows 运行库、分模块驱动、专项与文档。保留运行库、配置、工具链和缓存内容校验，外部链接输入每次重新读取。用两条引导路径重建，在同机交替测量 52 模块的三种编辑场景，核对命中数、输出和 PE 字节。

### 增量提速验收

- 当前便携包为 `dist/xtsc-windows-x64-incremental-r3`。工作区 Rust seed 与 async-connect 版 stage2 分别引导，136 个源码文件及各阶段产物摘要一致，四份 stage2、stage3 编译器 SHA-256 均为 `e8ac0f584d69e18bcd1dfef50021d334d477182a349d562f82bac5c80c1c0c55`。ZIP 的 SHA-256 为 `fff65d07e35e348d1ccbe77e2ba43fe8f9f3a420c212e53ea8b9d520c716c630`。中文空格路径解压后核对 9,221 个文件，在 PATH 无 Clang 的环境下运行 5 个示例、跨阶段模块复用和常驻检查，计时确认默认选择随包 LLD。
- 普通 x64 入口只声明所需的四个 Windows 导入，并在专项中与 SDK 一起编译核对。规范化常见路径时减少一次系统查询。带缓存的分模块 EXE 构建核对便携版 Clang、配置、DLL 和 LLD 的内容，按模块顺序将命中对象与新对象写入私有临时归档。DLL、外部链接输入和自定义工具链保持 Clang 链接。未跳过预处理或重新链接。
- [同机交替对照](../bootstrap/results/2026-12-12-windows-x64-incremental-r3.json)覆盖两个优化级别、三个场景，每版每场景各 21 次。Release 无改动、私有编辑、公开布局编辑的 p95 从 505.1、571.1、673.3 毫秒降至 239.6、337.4、346.0 毫秒。依次重编 0、1、2 个模块。每轮运行结果和命中数正确。两类编辑后的 PE 与各自禁用缓存的分模块构建完全一致，新旧版同一模式的 PE 摘要也一致。[分阶段数据与复现](../bootstrap/README.md#windows-增量构建实测)
- 54 个示例通过整程序与分模块构建，核对 19 个输出。分模块逐例对比禁用缓存、stage2 冷缓存与 stage3 热缓存的 PE 字节。专项通过保持文件大小和修改时间的配置编辑、库路径覆盖、头文件编辑、单条修复、并发写入、DLL 导出与外部输入重新链接。预处理、并行编译和链接失败均保留旧程序并清理暂存文件。
- 两代各 41 次常驻检查与单次调用逐字节一致。异步 TCP 主动连接、收发、服务端、集合、JSON、KV 快照互读和相关 ASan、UBSan 探针通过。Windows C 宿主严格语法检查、Rust 和自举编译器的两个入口图检查、格式、Clippy 及 112 项 Rust 测试通过。Python 17 项通过，1 项限 macOS。编辑器 Node 76 项通过，目录联接用例单独复跑通过。无语法或扩展改动，未替换全局安装。

无改动与私有编辑的 p95 仍高于 100 和 300 毫秒目标。后续固定 Windows 离线恢复入口，并继续细分启动、前端与发布耗时。见[路线图](../docs/roadmap.md#下一批工作建议)。

## Windows 固定 seed 与离线恢复

按 ADR-0001 固定 Windows x64 的 Rust seed、源码归档、构建参数、LLVM-MinGW 和诊断基准。复用 bootstrap 下的锁、归档、验收与阶段比较流程。分别验证无 Cargo 的三阶段恢复、删除预编译副本后从源码离线重建、与上一版 stage2 的同源码对照、损坏拒绝和已有输出保护。保留 macOS 的固定入口与 Windows 工作区 Rust 显式路径。

### Windows 离线恢复验收

- 默认入口为 `seed-windows-x64-v1-r2`，Rust seed SHA-256 为 `9d6643b267bebf283c3bccf791bd61bb63353707db3b53bba2dd4ea84dbe4eaf`，65 个文件的源码归档 SHA-256 为 `b8be25a38c0881cbb6d84fb2fc7c28d899125d740816a03ca37fa846627f0dfc`。两次不同目录 Release 编译及不带预编译副本的归档重建均一致。初版 v1 的导入表包含 `VCRUNTIME140.dll`，已保留审计材料。r2 启用静态 C 运行库，实测只导入四个系统 DLL。
- 恢复材料在 `dist/xtsc-windows-x64-recovery-v1-r2/xtsc-windows-x64-recovery-kit.zip`，共 156 项，191,977,821 字节。SHA-256 为 `834fd6d0739c78ce2e437119c6a17d51b0a9e12416efb764f8c0076d0aaa1433`。核对 ZIP 完整性、136 份引导源码、工具链原始归档、脚本、固定 seed 和锁文件。已恢复的便携包入口为同目录下的 `bundle/stage2/xtsc.exe`。
- [三条路径](../bootstrap/results/2026-12-12-windows-x64-recovery.json)分别从固定 seed、incremental-r3 的 stage2 和刚恢复的 stage2 引导，PATH 只含 Windows 系统目录。六份 stage2、stage3 编译器 SHA-256 均为 `e8ac0f584d69e18bcd1dfef50021d334d477182a349d562f82bac5c80c1c0c55`。同一源码下 C、ABI、正反例检查与四个独立语料的标准化 JSON 一致。另测已解压的完整工具链和显式 `--seed workspace-rust`，得到同样的阶段产物。
- 恢复包中的独立脚本复测六份 seed 基准。改动 seed、源码归档、C 基准或输入语料，损坏或缺失工具链归档，选择其他平台 seed，均以非零退出。Python 26 项通过，跳过 1 项 macOS 签名测试。恢复出的编译器通过 54 个示例的整程序及三种分模块缓存状态对照，检查 19 个输出。缓存专项和两代各 41 次常驻检查通过。编辑器 Node 76 项通过，目录联接用例单独复跑通过。
- 本次为同一 Windows x64 主机上的隔离目录与 PATH 演练。未修改全局安装，未在独立 Windows 宿主、隔离 CI 或 macOS 运行。保留旧种子、工作区 Rust 路径与旧便携包。后续按[路线图](../docs/roadmap.md#下一批工作建议)验收独立宿主和连续发布。[复现说明](../bootstrap/README.md#windows-离线恢复)

## 2026-12-13 · Windows 标准库统一入口与命名

原生 XTS 提供隐式 `std` 和组合导入。九个函数模块及 `Map`、`Set`、`Result`、`Option` 可和根函数一起选择，保留直接导入与命名空间别名。加载器用原 AST 的标识符及成员节点记录依赖，按真实路径去重。常驻检查复用原 AST，定义跳转保留源码位置。工作区 Rust 版只接入它原有的 `std`、`fs`、`os`、`time`。已归档 seed 保持不变。

[命名规范](../docs/spec.md#标准库入口与大小写)用于库内代码。标准模块全小写，类型用 PascalCase，函数和字段用 lowerCamelCase，缩写按单词拼写。仅标准 `net` 的四个旧 `IPv` 导入名映射到对应的 `Ipv` 类型，异步 TCP 仍检查标准模块身份和字段布局。新增[命名与入口测试](../bootstrap/test_standard_library.py)、[示例](../examples/standard-library.xts)和[编辑器宿主测试](../editors/vscode/test/standard-host.js)。

### 本机验收

- 固定 `seed-windows-x64-v1-r2` 的六份基准通过。138 个引导源码文件与工作区一致。stage2 和 stage3 的编译器、C、头文件和诊断一致。编译器 SHA-256 为 `4e9bc676a2cf350bc520f3a94dfcdad776825adfcabf7009bad875687c36caf7`。
- `dist/xtsc-windows-x64-std-r3.zip` 包含 9,222 个文件，ZIP 校验通过，SHA-256 为 `60c2edbb252f264b46194e2b3cb42d2d1b77ecd9c8788b08c997f92222b5153f`。整程序和分模块分别编译 55 个示例，检查 20 个输出。分模块下每个示例的禁用、冷、热缓存产物逐字节一致。
- 两代编译器各 41 次常驻检查和 lint 对照通过。组合、独立和根前缀三种 JSON 调用混用时仅编译入口和 JSON 两个模块。旧名、新名与根前缀三种异步连接用法均通过回环。另验 32 客户端、超时、拒绝、关闭和重复调用，以及 ASan 和 UBSan 探针。
- Rust 113 个测试、格式及 Clippy 通过。Python 30 个通过，跳过 1 个 macOS 测试。扩展 78 个 Node 测试通过，包含在沙箱外单独复跑的目录联接用例。VS Code 1.148.0 使用临时配置加载 `static-ts-vscode-0.1.58.vsix`，对照模块提示、`Ipv6Endpoint`、接受补全后的导入修改和同一 `json.xts` 定义。未修改日常配置与系统 PATH。未在 macOS 或独立宿主运行。

后续按[路线图](../docs/roadmap.md#下一批工作建议)补 Windows 路径、参数和环境变量。

## 标准库限定类型名与 res

2026-12-13。Windows 自举版的 `std` 按模块组织类型。上一版 `std-r3` 的四个根类型入口收回各自模块。新写法见[组合导入示例](../examples/standard-library.xts)，旧代码迁移方式见[规格](../docs/spec.md#标准库入口与大小写)。`res.Result` 与局部 `result` 可以同用。已有业务变量 `res` 时用 `std.res.Result`。旧包名 `"result"` 和新包名 `"res"` 指向同一个模块，旧标准库目录仍可用。

解析器在类型节点保留限定名。加载器复用 `std` 成员依赖，集合只实例化用到的具体类型。绑定器检查命名空间、可见性和泛型实参，编辑器复用绑定结果跳转到类型声明。原始 Rust 引导子集与归档 seed 的能力保持不变。

- Windows x64 便携包 `dist/xtsc-windows-x64-std-res.zip` 含 9,222 个文件，SHA-256 为 `8e5bc76402c48ce788d28da49b423098116d3aec3545d3e5bbecb856bee883be`。ZIP 校验通过，138 个输入与工作区一致。两代编译器及 C、头文件、诊断一致，编译器 SHA-256 为 `d214ce68d6c602b42927a5ce789a51bfd9f17d7faf4f43555fc74f255cfd5213`。
- 两代各通过 143 个解析用例、41 次常驻检查和 lint 对照，以及泛型、35 个 Map 和 5 个 Set 组合与遍历顺序测试。独立解析器、加载器和绑定器验证了标准库示例的 AST、6 个模块和 7 条依赖边。规格示例和仓库示例都通过 `--check`、格式、lint 与实际运行。
- 整程序与分模块分别编译 55 个示例，核对 20 个输出。分模块下无缓存、冷缓存和热缓存 PE 逐字节一致。Rust 113 个测试通过，Python 32 个通过并跳过 1 个 macOS 测试，包含标准库 6 组与固定 seed 的 6 份基准。
- VS Code 扩展 `dist/static-ts-vscode-0.1.59.vsix` 的 SHA-256 为 `1402c3cbb31cb601bca42c32bdef13ef2c7c1666200656caa7716e2ae3b7de25`。78 个 Node 测试通过，其中目录联接用例在沙箱外单独验证。VS Code 1.148.0 隔离宿主实际接受了 `res` 的导入编辑，核对 `Result<T, E>`、`Map<K, V>` 和 `get(key: string): i32 | null` 提示与定义路径。未改动日常 VS Code 配置或系统 PATH。尚未在 macOS 或独立 Windows 宿主复验。

## Windows 路径与进程信息

2026-12-13。Windows 自举版新增 `path` 的两种 `join` 及 `normalize`、`dirname`、`basename`、`extname`、`isAbsolute`。`os` 新增 `argCount`、`arg`、`env`、`cwd`、`platform`。空字符串和缺失值分别保留。`path` 按 UTF-16 码元做词法处理，不读磁盘。只用 `isAbsolute` 或 `argCount`、`platform` 时无需字符串分配器。[接口](../docs/spec.md#路径与-windows-进程信息) · [运行示例](../examples/windows/config-path.xts) · [复现](../bootstrap/README.md#windows-标准库入口和命名)

- 加载器按注册表长度分配依赖标记，别名和隐式 `std` 分开记录。绑定、编译、常驻复用及 C/ABI 缓存使用同一份模块身份。实际提供 12 个子命名空间。临时编译器注册 40 个，引用 28 个新增子模块时，入口、根和子模块共 30 个对象，热缓存全部命中。只切换 `--std` 也会正确区分同一源文件的内部函数和公开原生导出。
- 固定 `seed-windows-x64-v1-r2` 和 std-res 版 stage2 分别引导，141 份源码和四份 stage2、stage3 的编译器、C、头文件、诊断一致。编译器 SHA-256 为 `116717d258230f2731a81d67a52a5794b328d8cf72e57184861a4f55a9d83cac`。`dist/xtsc-windows-x64-path-os.zip` 含 9,225 个文件，SHA-256 为 `9d0daf358d161171fd9f680e01d6978dc4e2e1e8b1aa86ce4b4552339b43fce1`。将 ZIP 解压到仓库外带空格的中文目录，仅保留 Windows 系统路径，两代编译器均可使用内置工具链运行配置路径示例。
- 两代各通过 137 个路径用例、进程信息测试、143 个解析用例和 41 次常驻检查与 lint 对照。独立加载器和绑定器核对配置示例的 6 个模块、5 条边和 78 个绑定。整程序和分模块分别构建 56 个示例，核对 21 个输出。分模块无缓存、冷缓存和热缓存 PE 逐字节一致。Windows 缓存、泛型、集合遍历、异步 TCP 主动连接、66 个 JWT 用例以及与 std-res 版双向读取 KV 快照均通过。
- Rust 113 项通过，Python 33 项通过，1 项依赖 macOS 签名工具的测试跳过。VS Code 0.1.60 扩展的 80 项 Node 测试通过，含单独复跑的目录联接用例。`dist/static-ts-vscode-0.1.60.vsix` 的 SHA-256 为 `51f53abc5941fd3130761871686e0d573b3e57b3ad1f2aaf52bf819538e183b6`。VS Code 1.148.0 隔离宿主接受 `path` 的组合导入编辑，核对 `path.join` 两个重载和 `os.env` 的签名、声明位置。未改动日常 VS Code 配置或系统 PATH。
- 当前示例只选取并打印配置路径。下一步补齐字节缓冲区、`fs.readText` 和 `fs.writeText`，接通 UTF-8 JSON 读写。macOS 实机和独立 Windows 宿主仍待复验。

## Windows 字节缓冲区与文本文件

2026-12-13。`bytes` 是第 13 个标准子模块，`bytes.Buffer` 由运行库管理，复制输入后可以独立持有。`from`、`fromUtf8`、`toUtf8`、`at`、`slice` 和 `concat` 支持二进制数据与严格 UTF-8 转换。`bytes`、`strings` 和 Windows `fs` 共用 `runtime/text_utf8.h`。`fs.readText` 接受可选的字节上限，默认 16 MiB。`fs.writeText` 先编码再原子替换，返回实际字节数。沿用既有文件错误表，13 表示内容编码无效，14 表示读超限。[规格](../docs/spec.md#字节缓冲区与文本文件) · [复现](../bootstrap/README.md#windows-标准库入口和命名)

- [字节示例](../examples/bytes.xts) 演示跨中文字符切分和重组。测试覆盖只读字段、伪造的长度、空区间、无效代理项和回收压力。异步帧仍不能直接保存用户记录，回收测试通过异步入口调用同步函数完成，不代表可跨 `await` 保存 `Buffer`。
- [配置路径](../examples/windows/config-path.xts) 保留默认打印路径，增加 `--check` 和 `--copy 目标文件`。明确指定复制时才写盘，原文通过 JSON 校验后再写入并读回核对。验证缺失文件、非法 UTF-8、JSON 偏移诊断和失败保留已有副本。另测 BOM、CRLF、内嵌 NUL、1 MiB 块边界、读上限以及旧字节接口。
- Windows 字符串回归发现仅使用查找或编码时，分模块生成的 C 可能缺少 `memcmp` 的声明。R2 将字符串头文件移到分模块共享前缀。导出 DLL 的暂存文件沿用目标 `.dll` 基名，修复客户端直接链接后错误查找 `program.dll` 的问题。两代均验证 OBJ、整程序和分模块 DLL 的导出、实际导入名及运行结果。另验证热缓存更换文件名、空格和混合大小写扩展名。
- 固定 seed 与 path-os 版 stage2 分别引导，145 个输入与工作区一致。四份编译器及生成的 C、头文件、诊断相同，编译器 SHA-256 为 `014491fab405257af7bc69a942fabba57baac8e1754fa608398d5ada835e5e3f`。`dist/xtsc-windows-x64-bytes-fs-r2.zip` 共 9,229 个文件，SHA-256 为 `6af341107dba23b4b67069cd5a9546d760a93c5304dc2c3593c2304861d2adc6`。ZIP 解压到仓库外含中文、空格和 emoji 的目录后，仅保留 Windows 系统路径，两代均能用包内工具链编译并运行字节示例、配置复制和规格片段。
- 整程序及分模块各构建 57 个示例，核对 22 个输出。分模块禁用缓存、冷缓存和跨阶段热缓存 PE 全部相同。两代均通过路径、进程信息、常驻检查和泛型专项，KV 快照与上一版双向兼容。临时注册表扩展至 41 项。Rust 113 项通过，Python 34 项通过，跳过 1 项 macOS 签名测试。
- `dist/static-ts-vscode-0.1.61.vsix` SHA-256 为 `bd25e7c5602eb4a01f76b168dfe01ecb9b97e388d2eb62925cb6cac033cef08c`。81 项 Node 测试通过，含在沙箱外单独补跑的目录联接用例。VS Code 1.148.0 隔离宿主验证 `bytes` 与 `fs` 自动导入、`fromUtf8`、两个 `readText` 重载、`writeText` 的签名和跳转。未替换日常配置或系统 PATH。尚未在 macOS 或独立 Windows 宿主复验。

## Windows 二进制文件读写

2026-12-13。`fs.readBytes(path[, maxBytes])` 返回 `BytesReadResult`，成功时从 `data` 取得独立的 `bytes.Buffer`，默认上限为 16 MiB。`fs.writeBytes(path, data)` 返回 `FileWriteResult`。复用文本接口的路径验证、按实际文件大小申请临时存储、增长检查与原子替换逻辑。读写二进制内容不执行文字转换。缓冲区布局校验与 `bytes` 模块共用 `bytes_storage.h`。[规格](../docs/spec.md#windows-二进制文件) · [示例](../examples/windows/copy-bytes.xts) · [专项](../bootstrap/verify_fs_bytes.py)

- 固定 seed 和 bytes-fs-r2 版 stage2 引导的 147 份源码清单及四份编译器、C、头文件和诊断一致。编译器 SHA-256 为 `abfbd1985f1a0b122c8ac4f7f699701e9813a73e0e6d265cc4fd8a56b4c70ff8`。`dist/xtsc-windows-x64-fs-bytes.zip` 共 9,231 项，SHA-256 为 `c074821c64d0df5414cfe52afe9edeffdc8fafc09d8498d503801a05a55458dc`。
- 整程序与分模块各构建 58 个示例，检查 23 个输出。58 个分模块示例无缓存、冷缓存和热缓存的 PE 一致。覆盖所有字节值、非法 UTF-8、空文件、奇数长度、中文路径、读取上限、无效长度和源文件被覆盖后继续使用缓冲区。两代均通过原有字节、文本文件、字符串与常驻检查回归。Python 34 项通过，跳过 1 项 macOS 签名测试。
- `dist/static-ts-vscode-0.1.62.vsix` SHA-256 为 `494709d9e7d5361e1fe7eb5a1d7011c5f642146c628fb430a0f5f6b6b6e42122`。81 项 Node 测试通过，含单独补跑的目录联接用例。真实隔离宿主验证两个 `readBytes` 重载和 `writeBytes` 的补全与声明跳转。未改动用户配置。二进制文件新接口仅在 Windows x64 实现和验收。

## Windows 文件与目录路径重载

2026-12-13。Windows 自举版的 `fs.fileSize`、`makeDirectory`、`removeFile`、`removeDirectory`、`renamePath`、`listDirectory` 支持字符串路径并保留字节切片重载。通过 Win32 校验 UTF-16 和 UTF-8 字节数，路径查询无需字符串分配器。`listDirectory` 输出仍需调用方提供可写缓冲区。[示例](../examples/windows/file-ops.xts) · [专项](../bootstrap/verify_fs_paths.py) · [规格](../docs/spec.md#windows-文件与目录的字符串路径)

- 固定 seed 与 fs-bytes 版 stage2 引导的 148 份源码和四份编译器、C、头文件及诊断一致。编译器 SHA-256 为 `aad0ed33d4eb6cf93bbc8cf68064620279bcdcf795fa39505bf37d41959c3f26`。`dist/xtsc-windows-x64-fs-paths.zip` 含 9,232 项，SHA-256 为 `c61d2c4352fc9bfb11f8bc8d015fadcbbf06dacd667030f97f83dee802b02347`。
- 整程序及分模块各构建 59 个示例，核对 24 个输出。分模块禁用缓存、冷缓存和热缓存 PE 逐字节一致。验证了两种路径混用、非空目录、完整目录项和截断、目标无效时保留源文件、已有目录不被示例改动。两代均通过文本、二进制、缓冲区、路径和常驻检查专项。Python 34 项通过，跳过 1 项 macOS 签名测试。
- `dist/static-ts-vscode-0.1.63.vsix` SHA-256 为 `6f50ec98e1a9c3155e2cb72279f0be62bf28ef8e34084fa273eb4f42a89c324e`。81 项 Node 测试通过，含单独补跑的目录联接用例。Rust seed 的协议对照继续检查旧签名，自举版测试覆盖六个新增重载。隔离 VS Code 宿主确认 `fileSize` 能按参数类型跳转，也验证创建、删除和重命名的声明位置。未改日常配置，未在 macOS 验收。

## Windows 安全目录枚举

2026-12-13。Windows 自举版新增 `fs.listDirectory(path)` 和 `fs.listDirectory(path, maxEntries)`。成功后通过 `names: Set<string>` 遍历、查询和计数。默认上限 65,536 项，超限返回 14。两个三参数重载继续按完整名称截断。自举类型检查器允许判别联合的只读字段持有非空标准集合，检查嵌套记录、原生声明和裸指针边界。[规格](../docs/spec.md#windows-安全目录枚举) · [示例](../examples/windows/list-directory.xts) · [专项](../bootstrap/verify_fs_directory.py)

- 固定 seed 和 fs-paths 版 stage2 分别引导，149 份输入及四份编译器、C、头文件和诊断一致。编译器 SHA-256 为 `994ec7c62d5d328fed2b207bf7044581150eea77a9d1f97deac58855592ab2c9`。`dist/xtsc-windows-x64-fs-directory.zip` 含 9,233 项，SHA-256 为 `733b8afdf0fd43f5c31b831664ee57c050ac458d1f3e389242c15166737054c4`。
- 整程序与分模块各构建 60 个示例，核对 25 个运行输出。分模块禁用缓存、冷缓存和跨阶段热缓存生成的 PE 一致。两代编译器验证空目录、零上限、精确上限、重复超限、Unicode、160 项扩容、重命名和删除后的名称可用性。原缓冲区测试仍验证未引入字符串分配器。两代编译器各在 ASan 和 UBSan 下运行 300 轮正常、超限、缺失和空目录枚举，进程句柄数保持不变。
- 文件、字节、字符串、路径、进程信息、泛型、集合、KV 快照、标准库注册表、常驻检查、异步连接和 Windows 缓存专项通过。Rust 113 项通过，Python 34 项通过，跳过 1 项仅限 macOS 的签名测试。
- `dist/static-ts-vscode-0.1.64.vsix` SHA-256 为 `37d605098ac3df6e966e93915be3a3ae683e69f599af88765023bbf9a952fa43`。Node 81 项通过，含单独补跑的目录联接用例。隔离 VS Code 宿主验证全部四个重载的补全计数、两个高层重载的声明位置。未改日常配置。仅在本机 Windows x64 验收。

## Windows v104 原生验收

2026-12-31。在同一台 Windows 11 x64 上分别用 `seed-windows-x64-v1-r2` 与 fs-directory 版 stage2 引导。196 项输入一致，两条路径的 stage2、stage3 编译器、C、头文件和诊断逐字节一致。编译器 SHA-256 为 `1256cf00ffe53748b63980da6a6152bc0d7c894cc17272c443c2fa59a83c67c6`。[复现步骤](../bootstrap/README.md#windows-标准库入口和命名) · [验收记录](../bootstrap/results/2026-12-31-windows-x64-v104.json)

- `dist/xtsc-windows-x64-v104.zip` 共 9,281 项，SHA-256 为 `7e3d4078ebb8304b271a8069b942bf21b85a9d095eb41612e9842b2e3b590ae9`。解压到仓库外含中文和空格的路径，PATH 只保留 Windows 系统目录，两代均运行 `byte-set`、`nogc-inference` 和 `task-tcp`。
- 整程序和分模块各构建 87 个示例、核对 44 个输出。分模块禁用缓存、冷缓存和热缓存生成的 87 份 PE 一致。Windows 恢复原文可命中之前的内容缓存。五组返回值、闭包和回调专项仍逐步检查编辑前后的命中和失效。
- 文件元数据覆盖 NTFS 目录联接。文件流、工作池 I/O、字节位图、HTTP 字段与流式请求体均通过 ASan 和 UBSan。原生测试程序使用与驱动相同的 Windows API 级别，HTTP 事件测试检查暂停、断连与单次收尾。
- Rust 117 项通过。Python 35 项通过，跳过 2 项 macOS 专项。Node 105 项通过，含单独复跑的链接用例。编辑器用磁盘上的 UTF-8 字节核对文件偏移，stdin 继续使用 LF。`dist/static-ts-vscode-0.1.88.vsix` 的 SHA-256 为 `7848772e6f274dca2e4c66244a9863b0f01b2ee10ebca3f662ca23a5ca203bab`。隔离 VS Code 1.151.1 宿主通过标准库、定义跳转和分配检查。未改日常配置，独立宿主与隔离 CI 待验。

## Windows v105 有界整数容器实验

2026-12-31。用 v104 便携包的编译器和 Clang 23.1.7 完成 14 组输入、95 个有效组合、1,140 次 Release 计时及独立的 ASan、UBSan 检查。对照 macOS 记录复核了 C 探针、输入摘要和存储计数，并重算每一个中位数。16,384 个键在上界 95,324 时，DenseMap 和紧凑 Map 的后备存储均为 393,216 字节。上界增至 2²² 后，同一键数的分散和聚集输入使 DenseMap 进程峰值工作集分别达到 20.54 和 4.82 MiB。下一步用实际负载评估显式接口。[选型与限制](../docs/adr/0005-collections.md#windows-x64-对照) · [逐轮数据](../bootstrap/results/2026-12-31-windows-x64-v105-layouts.json)

## Windows v105 调用点反向索引

2026-12-31。用 [XTS DenseMap 原型](../bench/dense_map.xts)与普通 Map、可保留零值的链头数组对照。读取 Windows v104 固定的 `check.json` 和源码，按目标文件、行列分组。1,253 个候选声明中，1,213 个有调用。对三种键、三种布局逐个比较 11,577 个前驱和 1,253 个链头，并核对表存储、释放和进程峰值工作集。[选型和原型约束](../docs/adr/0005-collections.md#编译器调用点反向索引) · [复现](../bootstrap/README.md#v105-调用点反向索引) · [实测](../bootstrap/results/2026-12-31-windows-x64-v105-references.json)

- stage2 与 stage3 的边界测试通过整程序、分模块冷构建和热构建。两代均从冷构建编译两个模块变为热构建复用两个模块。两代 ASan 和 UBSan 检查覆盖全部组合与单次分配失败，失败后存活字节为零。
- 12 轮 Release 的 108 个样本和 32 次遍历对照的 54 个样本均已归档。连续编号组的 Map、DenseMap、专用数组首建分别为 94.75、27.80、6.45 μs，字节偏移组分别为 125.35、522.20、474.15 μs。未将编号转换、建立声明表计入建表时间，未测编辑器端到端延迟。
- 当前保持原型私有。下一步可复用这批记录对照 AoS 与显式 SoA，分别计入转换与使用成本。

<a id="windows-v106-v108"></a>

## Windows v106–v108

2027-01-01。按用户确认的顺序先交付[条件编译](../docs/spec.md#when-条件编译)、[图形数学和窗口](../docs/graphics.md)。旧的 SoA 与 SIMD 课题保留在[路线图](../docs/roadmap.md)，不占用这三个版本。v109 的绘制示例是建议，后端待定。

### 实现边界

- v106 使用上下文关键字 `when`。模块分支可以选择同名声明和不同导入，语句分支保留词法块。未选结果保留语法检查和源码字节区间。增量缓存区分各模块实际选择，未参与条件的 feature 不造成无效重编。把目标布尔值独立放到 `compiler/target.xts` 和两个平台覆盖模块，避免独立解析器引入其他平台的系统符号。Rust 原有表达式解析器测试已复验。
- v107 的 `f32` 按 binary32 运算并对应 C `float`。保留 `number` 的 binary64 默认值，允许精确扩宽。固定宽度算术、字面量表达式、重载、数组、泛型、回调和 Map 已覆盖。v104 与 v108 的同一组旧式标量及记录导出生成相同头文件与声明。图形库使用列向量、弧度、右手坐标和 [0, 1] 深度。
- v108 的 `window` 通过 Win32 支持同线程多窗口。关闭请求和实际释放分开，帧状态与固定容量的事件队列分开。没有图形设备或交换链依赖。其他平台留有不可用返回值，本轮只验证了 Linux 源码组装，没有在 macOS 或 Linux 运行新编译器。

### 交付验证

[验收数据和摘要](../bootstrap/results/2027-01-01-windows-x64-v108.json) · [复现步骤](../bootstrap/README.md#windows-v108) · [示例索引](../examples/README.md#条件编译和图形基础)

- Windows 固定 seed 与 v104 两次引导的源码、运行库及四组 stage2 和 stage3 产物相同。205 项源码，编译器摘要 `be2c55afc5f8`。从仓库外含空格和中文的目录解压，系统 PATH 下两代各运行 6 个示例。后续可从 `dist/xtsc-windows-x64-v108` 继续引导。
- 整程序和分模块各编译 90 个示例、核对 46 个输出。全部分模块 PE 在无缓存、冷缓存与热缓存下相同。另有 38 个专项脚本通过，16 个带 ASan 和 UBSan 检查。集合覆盖 40 种 Map、5 种 Set 和 8 种字符串键 Map 值的 JSON 编码。Rust 117 项、Python 39 项、Node 109 项通过，Python 另跳过两项 macOS 专项。
- 在 Windows 桌面会话验证显示和隐藏、标题和客户区尺寸、重复与失焦、Unicode 文本、拖动坐标、滚轮和事件溢出。跨线程和过期令牌拒绝访问，退出消息保留原退出码。另用用户命令以 `--release --incremental` 编译原版 `examples/window.xts`。向示例窗口投递两次左键消息后，标题分别显示 `x=123, y=45` 和 `x=638, y=294`，投递 Escape 后进程返回 0。未做物理键鼠或 GPU 验收。
- 用户命令 `~/.local/bin/xtsc.exe` 指向 `xtsc-windows-x64-v108-22cf950dcdc5` 版本的 stage2。安装器先通过临时命令检查资源，再替换命令链接。安装后的 205 项源码和编译器摘要均已核对。未改 PATH 和 VS Code 日常用户设置。
- 用户已安装 `static-ts.static-ts-vscode@0.1.89`，11 个扩展文件均与 VSIX 一致，清单按安装元数据归一化。VS Code 1.151.1 隔离工作区分别用候选包与已安装命令实测。测试按命令真实路径找资源。feature 关、开、再关时类型提示依次为 `number`、`f32`、`number`，定义行号为 5、3、5。检查了条件及模块成员补全、格式化和分配限制诊断。
