# XTS 路线图

更新于 2026-12-18。macOS arm64 在 v78 对齐两端标准库，v79 新增文件元数据，v80 支持文件流和工作任务等待 I/O，v81 增加文件自动释放和流方法，v82 加入按需运行时统计，v83 优化跨函数返回的临时字符串，v84 缩短文件缓冲区和局部集合的存储寿命，v85 支持按参数分析 Buffer 借用与跨模块返回，v86 分别判断记录和联合的返回字段，v87 优化局部闭包的环境和捕获变量，v88 支持同步回调借用及局部缓冲区的提前释放，v89 支持同步回调返回字符串和记录包装，v90 缩短任务句柄寿命并复用协程帧字段，v91 增加静态分配说明，v92 优化跨函数的短期字符串借用，v93 可检查可执行程序是否依赖追踪 GC，v94 增加严格无动态分配检查，v95 增加有界内联证明。Windows x64 最近通过本机验收的便携包包含安全目录枚举。两个平台的验收范围分别记录在[项目状态](status.md#当前自举包和复现)。当前优先开发原生 XTS，TypeScript 迁移与 FaaS 保持暂缓。

## 下一批工作建议

v81 已实现[文件作用域清理](adr/0008-resource-lifetime-and-error.md)、三种流工厂和文件方法委托。读一块和读到末尾可分别用 `read` 和 `readAll`，得到独立的 `Buffer`。`rw` 更新已有文件，`w` 用显式提交发布暂存文件。[文件和流的接口](adr/0007-stream-byte-counts.md)

v82 提供 [prof](spec.md#运行时统计-prof) 和 `--metrics`。后续用同一输入核对流式读写前后的累计分配量、GC 停顿和文件句柄数。需要按类型或跨工作线程归因时，再单独评估统计成本和生命周期。精确存活对象数、CPU 采样和任务时间线尚未实现。

v83 按[静态所有权 ADR](adr/0009-static-ownership-and-string-returns.md)让调用方持有可证明短期消费的同步字符串结果。[专项](../bootstrap/verify_string_return.py)覆盖直接调用、局部绑定、跨模块转发及逃逸回退。

v84 让局部文件读取结果直接持有 I/O 缓冲，允许借用跨越等待写入的挂起点。同步函数的局部集合支持整数 Set 和不可变别名链。[专项](../bootstrap/verify_scoped_storage.py)覆盖逃逸回退、提前退出和覆盖标准库。

v85 为普通 Buffer 构造、切片与拼接提供调用方存储。编译器逐参数检查借用，不能证明时保留原寿命。[示例](../examples/buffer-return.xts) · [专项](../bootstrap/verify_buffer_return.py)。Buffer 没有显式消费操作，文件等可消费资源仍需完善跨函数转移和别名失效诊断。

v86 按字段分析返回记录和判别联合。调用方保留一个字段时，其他字段仍可在局部释放。[示例](../examples/record-return.xts) · [内存对照](adr/0009-static-ownership-and-string-returns.md#v86-实测) · [专项](../bootstrap/verify_record_return.py)

v87 分开判断闭包环境和捕获变量的寿命，直接调用及不可变别名链可以使用栈存储。返回闭包与局部闭包仍能读写同一变量。[示例](../examples/local-closure.xts) · [内存对照](adr/0009-static-ownership-and-string-returns.md#v87-实测) · [专项](../bootstrap/verify_local_closure.py)

v88 已支持同步函数逐参数判断回调借用，跟踪已证明局部所有的 Buffer 和文件读取块到最后一条使用语句。循环、分支和异步写入在完成后才触发释放。[借用示例](../examples/borrowed-callback.xts) · [释放示例](../examples/last-use.xts) · [综合测试](performance-v88.md)

v89 支持[同步回调返回值](spec.md#同步回调返回值)和记录包装。用 HTTP 长连接验证响应内容、分配量、GC 与跨请求保留值。暂不增加专用请求分配区。[示例](../examples/callback-return.xts) · [实测方法](../bench/callback_http.py)

v90 支持按最后一次等待释放任务句柄。同一帧内使用期分离的同型字节数组可复用存储。验证重复等待、循环回边、挂起期间的 I/O 和异常退出。[示例](../examples/async-lifetime.xts) · [串行与批量对照](../bench/async_lifetime.py)

v91 已提供 [`--explain-alloc`](spec.md#静态分配说明)。编译器和编辑器可以解释局部存储、托管区、返回目标和协程帧复用。结合 [prof 示例](../examples/explain-alloc.xts)核对运行时实际分配。

v92 已支持[同步字符串借用](adr/0009-static-ownership-and-string-returns.md#v92-跨函数字符串借用)。以 [measure(text)](../examples/string-borrow.xts) 为例，5 万次调用的累计托管分配从 977,780 字节降为 0。长字符串的创建仍可能分配。[借用回归](../bootstrap/verify_string_borrow.py) · [基准脚本](../bench/string_borrow.py)

v93 已支持 [`--no-gc`](spec.md#无追踪-gc-检查)。从 `main` 沿直接调用检查托管存储需求，失败时给出调用链。通过后构建时可省去追踪回收器。长字符串与局部集合仍允许在作用域内分配。[示例](../examples/no-gc.xts) · [回归](../bootstrap/verify_no_gc.py)

v94 已支持 [`--no-alloc`](spec.md#无动态分配检查)。它在同一入口可达图上拒绝所有仍可能动态分配的存储决策，并为标量数学、时钟、纯字符串查询和 `prof` 计数等内部调用登记无分配契约。通过后省去追踪回收器，且 `--metrics` 可确认堆分配为零。[示例](../examples/no-alloc.xts) · [回归](../bootstrap/verify_no_alloc.py)

v95 增加[有界内联证明](spec.md#有界内联证明)。不可变局部字符串模板、数字格式化、固定数组和长度有界的 `bytes.from`/`fromUtf8`/`slice`/`concat` 在证明不会超过内联容量时通过 `--no-alloc`，并沿局部别名和直接函数返回值传播。超长、未知参数、逃逸和未证明操作仍拒绝。[示例](../examples/no-alloc-bounded.xts) · [回归](../bootstrap/verify_no_alloc.py)

下一步推进 v96：为 `strings.substring`/`trim` 和 `bytes.toUtf8` 建立带显式目标的栈内路径，继续减少 `--no-alloc` 的保守误拒绝。动态长度字符串、`v_object`、请求级 Arena、流式 HTTP 和嵌入式 profile 的完整规划见[内存所有权、动态长度与嵌入式 profile 计划](#ownership-profiles)；这些能力面向 `--no-gc` 或特化 profile，不要求普通 HTTP 通过 `--no-alloc`。间接调用和未知原生调用仍需证明才能放行。暂不引入装饰器。长期共享与弱引用单独评估。

流式接口接下来让 `readInto(buffer)` 返回有效前缀的借用切片。先验证判别联合借用、跨 `await` 传输和缓冲区复用。随后再支持通用 `pipeTo`、HTTP 回显与文件下载。完善消费后的别名诊断和跨函数资源契约，待错误传播机制确定后再讨论直接链式打开。

两端已统一 `fs` 与 `os` 的公开类型和重载。[目录遍历示例](../examples/fs-stat.xts)用 `fs.listDirectory` 枚举，再用 `fs.stat` 区分文件、目录、链接与其他条目。下一步在 Windows x64 上从已有 stage2 和固定 seed 重建，运行[元数据专项](../bootstrap/verify_fs_stat.py)、[文件流](../bootstrap/verify_fs_stream.py)、[工作池 I/O](../bootstrap/verify_task_io.py)与便携包回归，特别核对目录联接、重命名和关闭唤醒。

Windows x64 已完成首轮增量构建提速。52 模块 Release 无改动和私有编辑的 p95 分别为 **239.6 和 337.4 毫秒**，仍高于目标。Windows 固定 seed 恢复已在本机通过，发布方向仍需把恢复流程接入隔离 CI，并在独立宿主复验。异步传输已由入口管理句柄，下一步测量多文件排队与同步提交对事件循环延迟的影响。

| 顺序 | 要交付的结果 | 通过条件 |
| --- | --- | --- |
| P0 macOS 已验证，Windows 待运行 | 文件流支持分块读写、显式提交和放弃。 | [文件流专项](../bootstrap/verify_fs_stream.py)核对空文件、超过 16 MiB、同路径复制、失效句柄和写入失败时保留原文件。 |
| P0 macOS 已验证，Windows 待运行 | `fs.stat(path: string)` 查询末段条目的类型、普通文件大小和修改时间。 | 两代编译器、整程序与分模块模式通过。Windows 已完成 x64 COFF 交叉编译，原生运行待复验。[规格](spec.md#文件元数据) |
| P0 本机已验证 | 两端 `fs.listDirectory(path)` 和 `fs.listDirectory(path, maxEntries)` 返回 `DirectoryResult`。成功后用 `names.size`、`has` 和 `forEach`。 | [目录专项](../bootstrap/verify_fs_directory.py)覆盖空目录、Unicode 文件名、精确上限、超限失败和文件变更后的名称寿命。保留三参数缓冲区接口。 |
| P0 本机已验证 | 两端的文件大小、目录创建、删除、重命名与枚举接受字符串路径。 | [两种路径接口测试](../bootstrap/verify_fs_paths.py)覆盖重载选择、UTF-8 长度限制、失败时保留源文件和完整目录项。 |
| P0 本机已验证 | 两端 `fs.readBytes`、`fs.writeBytes` 与 `bytes.Buffer` 直接配合。 | [验收](../bootstrap/verify_fs_bytes.py)覆盖空文件、奇数长度、非法 UTF-8、超限、独立持有和失败保护。 |
| P0 本机已验证 | `bytes.Buffer` 和两端的 `fs.readText`、`fs.writeText` 共用严格 UTF-8 编解码。 | [字节缓冲区](../bootstrap/verify_bytes.py)覆盖独立持有、切片与拼接。[文件专项](../bootstrap/verify_fs_text.py)覆盖中文路径、跨块编码、超限、原子替换与失败保留。[字符串专项](../bootstrap/verify_strings.py)覆盖两种构建及 DLL 链接。 |
| P0 本机已验证 | 两端自举版 `path` 及 `os` 进程信息，标准库按注册表规模加载。 | [路径](../bootstrap/verify_path.py)覆盖盘符、UNC、中文和长路径。[进程信息](../bootstrap/verify_os_context.py)区分空值与缺失。[临时扩展至 41 项](../bootstrap/verify_standard_registry.py)验证导入去重、补全与缓存。 |
| P0 已验证 | Windows 缓存整程序生成的 C、ABI 和目标文件。 | 每次重新链接，损坏的条目会重建。覆盖工具链配置、并发写入、运行库和外部链接输入变更。[专项](../bootstrap/verify_windows_cache.py) · [整程序基准](../bootstrap/README.md#windows-整程序缓存) |
| P0 已验证 | Map 的回调依次接收值和键，Set 的回调接收元素。覆盖已有键不改变位置，删除重插排到末尾。 | 两代编译器覆盖 35 种 Map 和 5 种 Set。通过别名增删在回调返回时报错，扩容、碰撞、字符串寿命通过 ASan 与 UBSan 检查。[遍历专项](../bootstrap/verify_collection_order.py) · [集合 ADR](adr/0005-collections.md) |
| P1 已验证 | `json.stringify` 支持七种值类型的字符串键 Map。[KV 快照](../examples/http-kv-snapshot.xts) 移除手工维护的键序表。 | 新旧服务相互读取快照，相同输入的文件逐字节一致。写盘失败后新增和更新均不可见。验证 256 KiB 边界和服务重启。[快照专项](../bootstrap/verify_http_kv_snapshot.py) |
| P1 功能已验证 | Windows 通过 `--incremental` 分模块生成 `.exe` 和 `.dll`。 | 52 个模块在无改动、私有函数体编辑、公开布局变更时分别重编 0、1、2 个。两类编辑后的 PE 与禁用缓存的分模块构建逐字节一致。[复现和耗时](../bootstrap/README.md#windows-分模块构建) |
| P1 性能推进中 | Windows 便携包减少入口头文件开销，在符合条件时将模块打成临时归档，直接调用 LLD。 | 54 个示例的禁用缓存、冷缓存和跨阶段热缓存 PE 逐字节一致。Release 无改动和私有编辑 p95 分别下降 52.6% 和 40.9%。[同机对照](../bootstrap/README.md#windows-增量构建实测) |
| P1 已验证 | XTS 自举驱动提供 `check-server` v2，复用未变模块和符合条件的函数检查。 | 两代编译器各 41 次输出与单次命令逐字节一致。服务重启、回退、丢弃过期响应以及 VS Code 保存和修复已验证。[专项与实测](../bootstrap/README.md#windows-常驻检查服务) · [编辑器 ADR](adr/0003-incremental-editor-check.md) |
| P1 已验证 | `await net.connectAsync(endpoint, timeoutMs)` 支持 IPv4 和 IPv6，超时参数可省略。 | 两代编译器通过连接、拒绝、超时和关闭回归。ASan 与 UBSan 覆盖就绪与超时竞争、资源回收和槽位复用。[Windows 验收](../bootstrap/README.md#windows-异步-tcp-主动连接) |
| P1 本机已验证 | Windows x64 固定 `seed-windows-x64-v1-r2` 与 LLVM-MinGW 归档，可离线恢复并从源码重建 seed。 | 固定 seed、上一版 stage2 和恢复后的 stage2 三次引导均通过。六份编译器及其 C、头文件和诊断一致。[恢复流程](../bootstrap/README.md#windows-离线恢复) · [摘要](../bootstrap/results/2026-12-12-windows-x64-recovery.json) |

下面几项可以独立推进。排序是基于现有缺口的建议，尚未确定 0.2.0 的发布时间和范围。

| 方向 | 下一项工作 | 验收依据 |
| --- | --- | --- |
| 标准库 | Windows 原生复验 `fs.stat`、文件流、工作池 I/O 和 0.1.66 编辑器。 | [验收流程](../bootstrap/README.md#windows-标准库入口和命名)覆盖目录联接、普通文件、空目录、中文路径、文件移走、两代编译器和两种构建。 |
| 自举与发布 | 让独立 Windows 宿主和隔离 CI 使用恢复 ZIP 验证固定 seed 与上一版 stage2，保留 macOS 固定 seed 恢复验证。 | 两条路径对齐源码清单、诊断基准和各阶段摘要。按平台留存完整功能与性能记录，再用前一版 stage2 连续完成两次发布。[M5 与发布门禁](adr/0001-self-hosting.md#发布门禁) |
| Windows 构建 | 进一步拆分进程启动、加载源码图、C 生成和发布耗时。评估跨构建复用工具链校验结果的条件，保留头文件变动、同大小同时间戳配置编辑、外部链接输入变更的验证。 | 在同一台主机交替测量 52 模块固定样本，核对命中数、程序输出及 PE 字节。无改动、私有编辑的 p95 目标为 100、300 毫秒。[构建性能](#并行推进的编译器与发布工作) |
| 网络与任务 | 定义外部取消与传输完成并发时的行为。 | 验证取消与超时、关流竞争时只恢复一次，底层操作结束后才回收缓冲区。[异步 ADR](adr/0006-native-async-runtime.md) |
| 编辑器 | 继续测量 VS Code 保存流程，分离文件写入、检查与诊断发布的耗时。 | 在真实宿主同时记录扩展日志和诊断到达时间，增加多模块、跨文件编辑样本，核对修复后旧诊断的清理。[宿主探针](../editors/vscode/test/extension-host.js) |

## 已经能交付什么

| 使用场景 | 当前可用 | 还差什么 |
| --- | --- | --- |
| 写原生 XTS | 记录、判别联合与同步具名函数支持静态泛型。已有闭包、引用类、结构化接口、切片、集合有序遍历、字符串键 Map 编码、受检转换和 C ABI。 | 一般泛型约束、类到接口转换和闭包细粒度回收。 |
| 重建编译器 | macOS 的固定 Rust seed 与上版 stage2 已有双路径记录。Windows 的固定 Rust seed、上一版 stage2 和重新恢复的 stage2 在同一源码上生成相同的编译器与诊断。 | 独立宿主验证、隔离 CI 与连续发布。[自举工程](../bootstrap/README.md) |
| 交付程序 | macOS 可生成可执行文件、`.o` 和 `.dylib`。Windows 可生成 `.exe`、`.obj` 和 `.dll`，已验证 XTS 链接对象及外部调用 DLL 导出。 | Windows 导入库、静态归档、XTS 主动加载动态库和跨宿主 ABI 专项。 |
| 开发和系统调用 | VS Code 支持常驻检查、格式化、补全和回调定义跳转。标准库已有路径、文件、进程、时钟、TCP、UDP 和 HTTP。两端都能直接读取启动参数、环境变量和当前目录，使用字符串路径读写文本和二进制文件、枚举目录。 | Windows 元数据、文件流与工作任务 I/O 原生复验。 |
| 运行 TypeScript | 适配器固定 15 个样例中有 13 个与 Node 输出一致，详见[兼容性示例](../examples/typescript-compatibility/README.md)。 | 迁移恢复后再做 async/await 和仅有 JS 实现及声明文件的包。Windows 便携包未验收该适配器。 |

## 原生 XTS 语言主线

当前集中开发 XTS 本身。语言设计依据是原生程序需要表达的行为、类型安全和运行成本。每项特性用 `xtsc` 直接检查、编译和运行 `.xts` 样例，并交付受影响的 VS Code 支持。已有 TypeScript 适配功能通过 `--source=ts` 显式选择，扩大可转换语义时单独排期。[交付步骤](../work/plan.md#语法变更交付步骤) · [适配器命令](../tools/typescript/README.md#使用)

| 状态 | 能力与边界 | 如何验收 |
| --- | --- | --- |
| 已实现 · 可空值与 Map | 尾部可选参数可省略。`!` 在取值时检查空值，`std.println` 可直接打印可空标量。整数和字符串键的 Map 按具体值类型返回 `V \| null`，共 35 种键值组合。 | 验证缺键、标量零值、UTF-16 内容键、哈希碰撞、扩容、别名和跨模块调用。[可运行示例](../examples/typed-map.xts) · [集合专项](../bootstrap/verify_collect.py) |
| 已实现 · 原生 Set | `Set<K>` 支持五种键类型，提供加入、存在查询、删除和只读大小。 | 验证内容去重、删除后重插、扩容别名和借用字符串寿命。[示例](../examples/set.xts) · [集合专项](../bootstrap/verify_collect.py) |
| 已实现 · 集合遍历 | Map 和 Set 均支持同步 `forEach`，没有用到遍历或 Map 编码时保留原来的桶布局。 | 结构改变会使遍历失效。`Map<string, V>` JSON 编码沿用相同的键序。[遍历示例](../examples/collection-order.xts) · [集合路线](adr/0005-collections.md) |
| 已实现 · 原生 JSON | `json.stringify` 编码类字段和字符串键 Map，`json.parse` 返回可收窄的值。 | [Map 示例](../examples/map-json.xts) · [OC 往返示例](../examples/json.xts) · [语义与查找复杂度](spec.md#25-json-标准模块) · [专项验收](../bootstrap/verify_json.py) |
| 已实现 · 原生引用类 | 具名 `class`、`new`、构造器、字符串、数值、布尔字段和直接方法。引用经赋值和函数返回保留同一实例。 | `xtsc run examples/Counter.xts` 输出 42、41；类专项覆盖构造顺序、整程序与分模块编译、类型错误和分配区回收。[用例](../bootstrap/verify_classes.py) |
| 已实现 · 局部回收 | 可证明局部使用的小对象和数字文本使用栈存储，较长的局部拼接结果在块退出时释放。 | 覆盖循环分支、返回、集合保存、分模块缓存及 ASan/UBSan。 [示例](../examples/local-storage.xts) · [回收基准](../bootstrap/README.md#局部对象与字符串回收) |
| 已实现 · 具名组合 | 类按值保存可递归嵌套的纯数值和布尔记录，通过 `player.position.x` 访问。 | 对照传入坐标、字段快照和实例别名，检查内联布局、嵌套 JSON 与跨模块缓存失效。[玩家示例](../examples/player-position.xts) · [组合 ADR](adr/0004-composition.md) |
| 后续 · 引用对象能力 | 在原生引用类的基础上推进接口互操作、`std.clone(p)` 和运行期回收。克隆依赖稳定的实例身份，可空重载按现有的空值规则定义。 | 从 `.xts` 验证克隆实例有独立身份、回收符合原生生命周期约定，并验证 `std.clone(null)`。[克隆语义](spec.md#24-引用对象的显式克隆设计待实现) |
| 已实现 · 原生动态自有属性 | `v_object` 支持字符串键、读写、共享身份和 `Object.hasOwn`。属性值用带标签的 `v_value` 表达。 | 对照 Node 的可观察结果，核对整程序和分模块构建、循环引用回收和 C ABI 拒绝。[规格](spec.md#216-原生动态对象) · [验证](../bootstrap/verify_v_object.py) |
| 后续 · ECMAScript 对象操作 | 补按 ECMAScript 顺序枚举自有键、删除及属性描述符，再推进原型、动态数组和函数属性。 | 用相同语料对照 Node，覆盖整数键顺序、删除后重新插入、属性标志和原型链。 |
| 已实现 · 原生 TCP | `net` 提供同步 IPv4 监听、连接、接受连接和字节收发。 | 两个平台已跑通[回环示例](../examples/net-loopback.xts)。拒绝连接、对端重置、失效句柄、C 回调重入和退出清理见 [macOS 专项](../bootstrap/verify_net.py)。 |
| 已实现 · 原生函数值 | 无捕获箭头函数、具名 `fn` 作值和 `(value: i32) => i32` 函数类型，支持跨模块传递和调用。 | 验证 `const cb = () => { ... }; cb();`、回调参数、重载选择、求值顺序、C ABI 拒绝和分模块缓存。[回调示例](../examples/callbacks.xts) · [专项](../bootstrap/verify_functions.py) |
| 已实现 · 具名函数类型与只读函数字段 | 给同步函数签名命名，将函数值作为具名记录的只读字段初始化和调用。 | KV 的内存与快照存储通过同一 `Store` 接口注入，核对跨模块别名、闭包复制、间接调用顺序和增量构建。[用例](../examples/callable-records.xts) · [专项](../bootstrap/verify_callable_records.py) |
| 已实现 · 闭包捕获 | 箭头可捕获共享绑定并逃逸创建函数。环境与共享绑定可分别使用栈存储。 | 覆盖多个闭包共享绑定、离开作用域后调用、循环体重复声明、多层转发和原生入口回收。[闭包示例](../examples/closures.xts) · [专项](../bootstrap/verify_functions.py) |
| 后续 · 闭包寿命 | 验证长驻入口的逃逸闭包回收和跨原生 ABI 的回调约定。 | 验证循环中短寿命闭包释放、跨边界调用、长期句柄的所有权和释放顺序。 |
| 已实现 · 原生 UDP | `net` 提供同步 IPv4 UDP 绑定、发送和接收，返回来源和截断信息。 | 两个平台已跑通 [UDP 回环](../examples/net-udp-loopback.xts)。独立系统对端、空报文、失效句柄和截断后读取下一条报文见 [macOS 专项](../bootstrap/verify_udp.py)。 |
| 已实现 · IPv6 TCP | `net.ipv6` 与 TCP 监听、连接重载支持同步 IPv6。IPv6 套接字只接收 IPv6 连接。 | 在 `::1` 验证双向收发、EOF、独立系统对端和非法地址，再回归 IPv4 TCP、UDP。[IPv6 回环](../examples/net-ipv6-loopback.xts) · [专项](../bootstrap/verify_ipv6.py) |
| 已实现 · IPv6 UDP | `bindUdp`、`sendTo`、`receiveFrom`、`receiveFromInto` 和 `close` 支持 IPv6 套接字。接收结果的来源地址可直接用于回包。 | 在 `::1` 验证报文边界、跨地址族句柄校验、独立系统对端和入口清理。[IPv6 UDP 回环](../examples/net-udp-ipv6-loopback.xts) · [专项](../bootstrap/verify_udp_ipv6.py) |
| 两端已验证 · 异步 TCP 主动连接 | `net.connectAsync` 支持 IPv4、IPv6 和可选的单调时钟截止时间。成功时返回可关闭的流。 | 验证回环收发、拒绝、超时、过期句柄和重复唤醒。[示例](../examples/net-async-connect.xts) · [专项](../bootstrap/verify_async_connect.py) |
| 已实现 · 异步 TCP 收发 | `net.readAsync` 和 `net.writeAsync` 等待已建立 TCP 流的就绪，使用固定字节数组。`os.join` 同时等待两个具名异步函数。 | 验证等待数据和发送缓冲区满时定时器都能触发，并检查部分读写、EOF 和关闭唤醒。[回环](../examples/net-async-loopback.xts) · [专项](../bootstrap/verify_async_tcp.py) |
| 已实现 · 异步 TCP 服务端 | 异步接受连接，固定 worker 数量限制活跃连接，读取可设超时。 | 一个客户端空闲时另一个正常收到回复，满载连接等待 worker 空出，空闲连接超时后关闭。[服务端示例](../examples/net-async-server.xts) · [专项](../bootstrap/verify_async_server.py) |
| 已实现 · 最小 HTTP/1.1 | `/health`、中文 `/hello`、带长度上限的二进制 `POST /echo`。请求头和正文共享读取截止时间，每连接最多顺序处理 16 个请求。 | 通过顺序复用、流水线边界、空闲和半包超时、7 字节短写及多客户端验收。[示例](../examples/http-health-server.xts) · [专项](../bootstrap/verify_http_health.py) |
| 已实现 · 异步写入截止 | `net.writeAsync` 支持单次写入超时，HTTP 响应头和正文共用两秒写入预算。 | 真正的发送背压触发超时，验证健康连接仍能回包，慢读连接关闭后 worker 恢复接入。[专项](../bootstrap/verify_http_health.py) |
| 已实现 · HTTP 公共入口 | `http.createServer` 运行用户回调。`await http.fetch` 在 macOS 使用 libcurl multi，在 Windows 使用 WinHTTP。 | Windows 已验收 HTTP 回环与并发定时器，外网 HTTPS 仍待验收。macOS 覆盖超时、UTF-8、同循环并发和增量构建。[规格](spec.md#http-服务端与客户端入口) · [客户端专项](../bootstrap/verify_http_fetch.py) |
| 已实现 · HTTP 分块上传 | `POST /echo` 支持分块二进制正文、扩展和尾部字段，解码正文上限为 16 KiB。 | 核对分段、慢客户端与其他连接并发、正文上限、短写和持久连接边界。[专项](../bootstrap/verify_http_health.py) |
| 已实现 · HTTP 应用正文 | `http.createServerWithBody` 把读完的正文借给同步回调。内存键值服务用 `strings.decodeUtf8` 处理 `PUT` 正文，并用 `GET` 读回。 | 固定长度和分块请求均通过回环测试，覆盖中文、非法 UTF-8、连接复用及普通和增量构建的持续覆写。[示例](../examples/http-kv-server.xts) · [专项](../bootstrap/verify_http_kv.py) |
| 已实现 · 键值快照 | `http-kv-server.xts --snapshot` 用稳定的键插入顺序保存 JSON，启动时校验并恢复 `kv.json`。 | 普通和真实增量构建均通过实际文件写入失败、原文件字节核对和进程重启恢复。[快照专项](../bootstrap/verify_http_kv_snapshot.py) |
| 已实现 · 官方 HTTP 路由 | 在 `http` 中注册方法和路径，使用路径参数和文本、JSON 响应构造。KV 示例复用官方路由。 | 验证 `HEAD`、`404`、带 `Allow` 的 `405`、分块正文、连接复用和真实增量构建。[路由示例](../examples/http-router-server.xts) · [专项](../bootstrap/verify_http_router.py) |
| 后续 · HTTP 和网络模块 | 异步 UDP、独立 DNS、TLS、KCP 和 QUIC 按依赖推进。 | 验证本机互通、错误处理和资源回收。[模块分工](../work/work-17.md#模块划分) |
| 已实现 · 原生异步函数 | `async fn` 支持直接等待具名函数和 `os.sleep(ms)`。调用可跨 XTS 模块并返回标量，分支和循环体支持直接挂起。 | `xtsc run examples/async-functions.xts` 输出 `42`。专项覆盖跨模块、增量构建、跨挂起局部变量和一万层等待链。 [异步 ADR](adr/0006-native-async-runtime.md) · [专项](../bootstrap/verify_async.py) |
| 已实现 · 工作池并行 | `task.spawn` 提交具名同步计算，`await` 读取标量结果，最后一次等待后可释放调用方句柄，调度器也完成通知后回收任务帧。 | 双线程同时运行时，事件循环仍可推进定时器。固定并发的百万次提交验证存活帧和 RSS 平稳。入口退出前等待后台工作完成。[示例](../examples/task-spawn.xts) · [专项](../bootstrap/verify_task_spawn.py) |
| 已实现 · 可迁移定时任务 | `task.spawn` 接受以定时器挂起的具名 `async fn`。等待时归还线程，到期后恢复同一帧。 | 确定性测试分别在整程序和分模块构建中占用原 pthread，验证到期后从另一条线程执行续体。[异步 ADR](adr/0006-native-async-runtime.md) · [示例](../examples/task-async.xts) |
| macOS 已验证 · 工作任务等待 I/O | TCP 由事件循环接管，文件读写使用按需启动的独立线程。 | [专项](../bootstrap/verify_task_io.py)验证单计算线程继续执行、超时与关流、文件忙、写入失败和异常退出。[异步 ADR](adr/0006-native-async-runtime.md) |

### 原生静态泛型

原生泛型在编译期确定类型参数、检查类型约束并单态化。AOT 产物使用具体的值布局和函数签名。同一构建中，具有相同声明和类型实参的实例应复用，并纳入分模块缓存。

具名泛型记录和判别联合已覆盖显式实例化、跨模块复用、普通与增量构建。`Request<T>`、`Option<T>` 和 `Result<T, E>` 共享具体布局和借用规则。`strings.parseInt` 已采用统一返回值。 [规格](spec.md#原生静态泛型与返回值) · [专项](../bootstrap/verify_generics.py)

同步具名函数已支持显式类型实参和从直接调用实参推导。HTTP 示例用 `pipe` 串起解码和校验，把成功正文交给类型化处理函数。相邻阶段类型不匹配时在调用处报错。 [函数规格](spec.md#静态泛型函数) · [HTTP 示例](../examples/http-typed-pipeline.xts)

#### 语言与 HTTP 待办

普通缺值统一用 `T | null`，调用方可省略的参数继续用 `value?: T`。`Result<T, E>` 用布尔 `ok` 收窄成功或失败。`if const` 支持把临时结果限制在一次分支中。仅需区分缺失和显式 `null` 的接口再用现有 `Option<T>`。结果构造器、unit、模式绑定和错误传播简写等待实际接口需求。 [语言规格](spec.md#原生静态泛型与返回值)

- [x] 用现有语法跑通 header、query、guard 和正文校验。查找返回可空值，鉴权和验证失败由 `Result` 传递，失败阶段短路。 [示例](../examples/http-typed-pipeline.xts) · [验收](../bootstrap/verify_http_request_pipeline.py)
- [x] 实现独立的 `jwt` 标准库，用 HS256 验证自有服务签发的访问令牌，并接入 HTTP guard。 [JWT 首版](#jwt-首版)
- [ ] 加入解密管道用例，覆盖解密失败、解密后校验失败和借用边界。
- [ ] 优先验证文件流自动释放。普通绑定和临时结果都从成功获取时开始追踪，局部别名共享同一份关闭责任。覆盖提前退出、显式提交、返回转移和异步借用。首版不增加 `using` 或 `defer` 关键字。[自动释放讨论稿](adr/0008-resource-lifetime-and-error.md)
- [ ] 用文件到 TCP 的传输用例评估错误传播。比较显式返回 `Result`、提前返回简写与静态类型的 `throw` 方案，核对统一 `Error` 捕获后的具体类型、部分写入进度、清理错误和异步调用边界。语法尚未选定。
- [ ] 讨论装饰器的编译期注册、运行顺序、类型诊断和依赖注入边界，用同一份 HTTP 用例对照显式调用与生成产物。
- [ ] 补一般泛型约束、切片与固定数组的符号元素类型、泛型和普通重载共存、单独特化为函数值及诊断的实例化调用链。视端到端案例再推进泛型异步函数。

##### JWT 首版

`jwt.verifyHs256(token, key, policy)` 返回 `Result<VerifiedClaims, JwtError>`。`jwt` 独立于 HTTP，在 macOS arm64 使用系统 HMAC 与恒定时间摘要比较。验收使用 RFC 向量、Python 独立签发与真实 HTTP 回环。 [JWT 规格](spec.md#217-jwt-验证) · [HTTP 示例](../examples/http-jwt-server.xts) · [专项](../bootstrap/verify_jwt.py)

- 将 token 长度限制在 4 KiB，要求三段无填充 Base64url，以原始编码的 `header.payload` 验证 MAC。固定 `HS256`，拒绝重复字段、无效 UTF-8、其他算法和未支持的 JOSE 头参数。现有 `json.get` 对重复键取最后一项，JWT 验证先检查解码后的字段名是否重复。 [JSON 查找](../stdlib/json.xts) · [JWT 安全最佳实践](https://www.rfc-editor.org/rfc/rfc8725.html#section-3)
- 访问令牌要求 `exp`、期望的 `iss` 和 `aud`，其中 `aud` 支持单字符串或字符串数组。有 `nbf` 时一并校验。NumericDate 使用有限的秒数，验证接收显式当前时间，测试固定时间与过期边界。验签和声明校验都通过后才交付声明。 [JWT 声明](https://www.rfc-editor.org/rfc/rfc7519.html#section-4.1)
- 用 RFC 向量和独立实现验收互操作，覆盖篡改、错误密钥、重复字段、错误受众、过期与尚未生效。HTTP guard 读取单个 `Authorization: Bearer`，令牌缺失或无效时返回带 `WWW-Authenticate: Bearer` 的 `401`，认证后权限不足返回 `403`。 [RFC 向量](https://www.rfc-editor.org/rfc/rfc7515.html#appendix-A.1) · [Bearer 错误响应](https://www.rfc-editor.org/rfc/rfc6750.html#section-3)

签发作为后续接口。对接外部身份提供方时补基于公钥的 RS256 或 ES256 验证，以配置的发行者和可信密钥来源为准。 [JWT 密钥与发行者约束](https://www.rfc-editor.org/rfc/rfc8725.html#section-3.8)

### 0.2.0 前的设计边界

0.2.0 的发布日期和完整功能清单仍待确定。

| 议题 | 当前依据 | 处理时机 |
| --- | --- | --- |
| 记录、接口和类 | 记录转字段接口时复制被选中的字段。实测投影后将原记录的数值字段从 1 改为 2，普通和 release 构建均先读出接口的 1，再读出记录的 2。v19 的类引用跨函数调用保留身份。 | 持续验收共享写入、不同实例、构造完成及跨函数返回的寿命。保留已有投影语义，托管引用和含引用的聚合须有明确的 C ABI 边界。类到接口的转换、方法分派和公开对象布局单独设计。[投影发射](../compiler/codegen.xts#L542) · [ABI 检查](../compiler/c_abi.xts#L446) |
| 两套编译器和编辑器 | 扩展 0.1.66 优先使用显式路径，默认查找 PATH，再查找工作区 release 和 debug 构建。Rust 工作区构建及两端自举驱动均提供常驻检查，旧版会回退到单次命令。 | 交付新语法时，用同一份正反例核对终端、默认编辑器和候选编译器，并记录实际路径。[选择顺序](../editors/vscode/diagnostics.js#L153) · [交付步骤](../work/plan.md#语法变更交付步骤) |
| 暂时的语言和标准库写法 | Windows 的 `listDirectory` 已有返回集合的重载。底层目录接口仍使用 `Ptr<u8>` 和容量，当前无法从本地数组构造可写切片。多个结果类型手写标签联合。类型种类的整数编码也同时出现在解析器、检查器和 C 发射器中。 | 二态结果逐步迁移到通用 `Result<T, E>`。安全切片入口与内部类型编号的统一表示单独排期。当前遇到实际的借用、越界或前后端不一致问题，按正确性缺陷修复。[目录接口](../stdlib/fs.xts#L617) · [类型编号](../compiler/check_types.xts#L8) |
| 平台与构建 | 两个平台共用 C11 后端。Windows 在自举快照中替换宿主绑定及 `fs`、`os` 实现，Darwin 继续使用现有文件布局。 | 对两份标准库的公开签名、错误码和路径边界做对照。用相同输入复验目录枚举、文件替换失败与进程输出截断。更换后端前先测端到端构建成本。[Darwin 文件模块](../stdlib/fs.xts) · [Windows 绑定](../bootstrap/windows/) |

走入口分配区的对象在最外层原生入口返回时批量释放。类专项分别计量 8193 个实例的入口回收，以及局部对象与临时文本的循环内回收。按可达性回收与长期持有的对象另行设计。[对象分配区](../src/runtime/objects.c) · [类专项](../bootstrap/verify_classes.py)

相等运算符的拼写、裸指针地址 API 的命名和 `unsafe` 块的表面语法可在 0.2.0 发布后一起复审。实例身份和裸指针地址的含义可以分别通过原生用例验证。TS 迁移继续挂起。

## TypeScript 迁移与 JS 包兼容

已有 TypeScript 子集可通过 `xtsc run --source=ts` 调用。适配器将 TS 的 `function` 转成 XTS 的 `fn`。扩大子集时，以 Node 对照验证项目、顶层执行、共享引用及异常行为。[普通类样例](../examples/typescript-compatibility/convert/classes.ts) · [对象别名样例](../examples/typescript-compatibility/runtime/record-aliasing.ts)

TypeScript 重载迁移后续覆盖 `typeof` 分支特化、运行时 `undefined`、执行分支和副作用。JS/npm 包按现有规格通过显式适配器运行。首个包样例使用 balanced-match，覆盖同一进程连续调用、包抛错和子进程退出，再扩展到 ESM 和 Node-API。[包基线](../examples/typescript-compatibility/packages/README.md) · [npm 适配规格](spec.md#5-npm-兼容)

## 并行推进的编译器与发布工作

- **局部分配与栈帧。** v36 已把作用域回收用于可证明局部使用的小对象和文本。后续测量短期 Map 的反复扩容，以及静态调用图能否省掉无需分配的入口保护。对大型按值数组和记录另测跨模块拷贝与栈帧。以分配次数、栈帧大小、峰值 RSS、构建时延和回调及 FFI 寿命用例验收。[局部存储对照](../bootstrap/README.md#局部对象与字符串回收) · [存储示例](../examples/local-storage.xts)
- **构建性能。** 本轮 Windows 52 模块对照中，Release 无改动时预处理与工具链校验的总耗时中位数从 172.9 降到 90.1 毫秒，准备模块从 45.6 降到 8.3 毫秒，链接从 158.9 降到 63.3 毫秒。保留实际预处理和每次重新链接。私有编辑时，现有计时未细分的启动、前端、清理与发布等步骤合计中位数为 89.7 毫秒，下一轮先拆分这些步骤。[Windows 实测](../bootstrap/README.md#windows-增量构建实测) · [性能目标](spec.md#6-验收)
- **本机自举走向正式发布。** 同一台机器上的两次自编只验证重建一致性。M5 还要求常规构建、测试和发布均无需重编 Rust，固定 seed 可离线恢复，并有干净宿主、隔离 CI、诊断对照、连续两轮性能记录和两版发布证据。[自举 ADR](adr/0001-self-hosting.md#发布门禁)
- **原生互操作。** Windows 已完成 `.obj` 链接和 DLL 导出调用。为 `.lib` 分别验证静态库和导入库，覆盖缺库、缺符号和架构不匹配。XTS 主动加载库、Linux `.so` 及带操作数的内联汇编另行验收。[原生调用规格](spec.md#4-原生调用与加载)

每轮可执行工具变更按人类计划请其他 work 独立复核，验收后更新全局安装，并从仓库外运行代表性样例。[协作计划](../work/plan.md)

<a id="ownership-profiles"></a>

## 内存所有权、动态长度与嵌入式 profile 计划

本节记录已讨论但尚未实现的语言、运行时和标准库能力。当前普通模式仍支持动态 `string`、`v_object` 和托管 GC；v93 的 `--no-gc` 与 v94/v95 的 `--no-alloc` 是可选检查模式，不改变默认语义。`--no-alloc` 定位为操作系统、MCU、bootloader、驱动、DSP 和硬实时等内存受限场景的特化 profile，不作为普通 XTS 或主分支的默认编程模型。

### 设计决定

- **保留一个编译器，按 profile 选择能力。** `--no-alloc`、嵌入式目标和无宿主运行库的代码仍在主仓库共享解析器、类型检查器、C 发射器和测试，不创建长期维护的独立编译器分支。默认构建不开启这些检查时，不应增加运行时成本。
- **区分 `--no-alloc` 和 `--no-gc`。** 任意长度字符串、动态数组和 `v_object` 属于动态分配，目标是在 `--no-gc` 下通过 Arena、所有权转移、最后使用点释放或引用计数确定释放；只有固定容量、借用切片和静态内联路径才应进入 `--no-alloc`。
- **把流式 I/O 与内存所有权分开。** 流式解决一次处理多少字节，所有权解决何时释放。两者可以组合，但 Rust 的 `String`/`Vec` 默认仍是动态堆分配，`no_std` 才对应无宿主，`no_std + alloc` 对应允许动态分配的确定性路线；Rust 的 `Read`/`Write`/`Stream` 和 HTTP body stream 只是流式 API，并非自动零分配。
- **普通 HTTP 和 `v_object` 不强制通过严格检查。** 现阶段 `http.query`、`http.header` 返回托管 `string | null`，`http` 服务器使用固定 4096 字节请求头和 16 KiB body 缓冲；`v_object` 的属性表仍由托管分配区和 GC 管理。这些 API 在普通模式继续可用，在 `--no-gc`/`--no-alloc` 下保持保守拒绝，直到下列所有权和 Arena 能力落地。

### 未实现能力与验收顺序

1. **显式所有权与借用类型。** 增加 `Arena`、`OwnedString`、`StringView`（或等价的只读借用视图）和 `OwnedObject` 概念。规定唯一所有者的最后使用/作用域释放、函数返回时的所有权转移、借用不能逃逸、共享时的引用计数规则。不可变字符串的引用计数可以在最后一个引用释放时立即回收；跨线程共享需明确原子计数策略和竞争成本。
2. **动态长度字符串。** 提供可增长字符串构造器和可转移的拥有型字符串，允许 `string`/`OwnedString` 超过 64 个 UTF-16 码元。HTTP 请求内的临时字符串优先由请求级 `Arena` 持有；需要跨请求保存的值必须显式复制到长期所有者。不能把动态长度字符串伪装成 `--no-alloc` 的固定内联槽。
3. **借用式 HTTP 字段。** 为 `query`、`header` 和路径参数增加不分配的借用视图，例如 `queryView`/`headerView` 返回只指向当前请求缓冲区的切片；需要解码或规范化时提供 `queryInto`/`headerInto`，把结果写入调用方提供的 `MutSlice<u8>` 并返回成功、缺失、非法编码或容量不足。视图在同步回调返回后失效，不能保存到异步帧或 `v_object`。
4. **请求级生命周期。** 每个 HTTP 请求拥有独立 `Arena`，请求解析、query/header 解码、JSON 和响应临时对象从该 Arena 分配，响应发送完成后一次 reset。长驻 KV/会话数据使用显式长期所有者。验收长连接、慢客户端、异常断连和并发请求下的 RSS 平稳，以及跨请求值的独立副本。
5. **流式请求与响应 body。** 增加固定缓冲区分块回调的流式服务器入口，允许大于 16 KiB 的请求和响应 body 在固定内存内处理。验收分块边界、背压、读取/写入截止、慢读连接、半包、连接复用和关闭清理；默认不把完整 body 缓冲到内存，只有显式 `readAll`/缓冲 API 才收集完整 body。
6. **`v_object` 所有权。** 先支持 Arena 所有的动态属性对象及其属性字符串，作用域或请求结束时整体释放；再评估唯一所有者对象的最后使用点释放。可逃逸共享对象需要引用计数；循环引用必须由 Arena 统一释放，或在 `--no-gc` 下拒绝未证明无环的对象，不能简单用引用计数承诺即时释放。普通模式继续保留现有 `v_object` GC 作为兼容路径。
7. **嵌入式 profile。** 规划 `--target`/`--profile=embedded`（名称待定），隐含 `--no-alloc` 和无 GC，支持 freestanding 构建：不链接宿主 OS、libc 堆、文件、网络、HTTP、JSON 或隐式格式化分配；固定栈/静态内存预算、panic/trap abort、链接脚本、目标 ABI/对齐和代码体积检查。QEMU 或硬件实机验证放到后续独立轨道，不阻塞语言和运行库设计。
8. **补齐严格证明缺口。** 在 `--no-alloc` 内继续评估 `bytes.toUtf8`、`strings.substring`、`strings.trim` 以及更多有界标准库调用的显式目标写入路径；只有能证明写入调用方内联/固定存储的操作才放行。未知长度参数、可变绑定、捕获逃逸、间接调用和未知原生调用继续保守拒绝。

### 验收与性能对照

- `--no-gc` + 请求 Arena：在重复 HTTP 请求、动态字符串和 `v_object` 负载下核对 GC 次数为 0、请求结束后 Arena 归零、RSS 随请求数保持平稳；循环引用只能由 Arena 释放或在 `--no-gc` 下明确拒绝。
- `--no-alloc` + 固定缓冲区：固定数组、借用视图和 `queryInto`/`headerInto` 的 `allocatedBytes`、`heapUsed` 和对象分配均为 0；超长和非法编码返回明确错误，不越界。
- 流式 HTTP：在固定工作内存下处理大于 16 KiB 和更大 body，验证慢客户端背压、截止时间、断连和连接复用。
- 嵌入式 profile：检查目标产物不依赖宿主运行库、默认不包含 GC/堆分配入口、固定栈和静态段预算、panic 语义、ABI/对齐和最小代码体积；硬件/QEMU 结果单独记录。
- 性能对照必须同时测普通 GC、`--no-gc` Arena/所有权和 `--no-alloc` 固定缓冲区三种模式，记录吞吐、p50/p99/p999、峰值 RSS、代码体积和编译耗时。引用计数共享可能增加复制/原子操作成本，Arena 会保留到请求结束，不能预设 no-GC 在所有负载下都更快。
- 变更涉及新语法、类型或标准库 API 时，按[语法变更交付步骤](../work/plan.md#语法变更交付步骤)同步编译器、VS Code 补全/诊断/跳转、示例、两代自举、ASan/UBSan 和 macOS/Windows 验收。

### 暂不采用

- 不把 `--no-alloc` 作为默认语义，不要求普通 HTTP、`v_object` 或动态字符串必须通过严格检查。
- 不为嵌入式或 `--no-alloc` 维护长期独立的编译器分支。
- 不承诺对任意循环引用或不可证明的共享对象进行即时释放；这类对象保留 Arena、明确错误或普通 GC 回退。
- 不把 Rust 当作“全部流式、无 GC 即无分配”的先例；只借鉴所有权/RAII、`no_std`/`alloc` 分层和流式 I/O 接口。

### ECS 装饰器提案（讨论中）

`@reflect([std.ecs])` 是候选写法。建议按以下顺序验证这个设计。

1. 先提供显式的 world API。以位置组件为例，`world.spawn(Position, { x: 0, y: 0 })` 创建一个实体并返回句柄。连续调用两次产生两个实体，即使坐标相等。复制句柄后，两份句柄指向同一实体。这里的 API 是设计示意。
2. 让 world 管理组件存储、迁移和释放。句柄要能识别所属 world 和已回收的实体。可按组件组合分组存储，用实际遍历性能决定布局。
3. 出现需要共享类型元数据的第二个使用场景后，再决定是否引入 `@reflect([...])`。装饰器仅描述类型，实例在显式加入某个 world 时才由它管理。普通引用类、`std.clone` 与 ECS 的交互另行定义。
