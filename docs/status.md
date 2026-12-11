# XTS 项目状态

更新于 2026-12-11。XTS 是面向系统编程的静态 TypeScript 方言。当前本机验收范围是 macOS arm64。以 XTS 编写的编译器已完成 19 模块自编，含标准库。固定 Rust seed 和上一版 XTS 编译器均可作为引导入口。正式发布流程仍待切换。

继续开发时，从本页确认已验收能力和待办。后续优先级与各阶段验收见[项目路线图](roadmap.md)。语言语义与目标以[技术规格](spec.md)为准，引导和发布条件见[自举 ADR](adr/0001-self-hosting.md)，运行命令和测量记录见[自举工程](../bootstrap/README.md)。

## 源码和语言特性

| 能力 | 当前行为 | 实现或用例 |
| --- | --- | --- |
| 文件与模块 | 实现和原生声明统一用 `.xts`。省略扩展名时依次查找 `foo.xts` 与 `foo/index.xts`。相对模块支持具名和命名空间导入，类型用具名导入。包含类型导入在内的模块环在加载时报错，模块内函数可递归。 | [加载器](../compiler/loader.xts) · [模块验收](../bootstrap/verify_loader.py) |
| 源码模式 | 原生实现使用 `fn` 和 `declare fn`。自举驱动接受 `--source=ts`，由 PATH 中的 `ts2xts` 转换支持范围内的 TypeScript，再用同一份驱动检查、构建或运行。 | [入口说明](spec.md#31-命令行) · [装机验收](../target/self-host/work-1-v33-source-fn-installed.json) |
| TypeScript 适配 | `ts2xts convert/build/run` 支持项目配置、模块绑定、泛型函数、闭包、数组、普通类及顶层定长基本类型重载的直接调用。普通类支持实例字段、构造器、`this` 方法和共享引用。固定 15 项语料有 13 项原生输出与 Node 一致，后续覆盖 async/await 和只有 JS 实现及声明文件的包。锁定版本的 RxJS 内部 TS 函数通过，balanced-match 公共 JS 入口报 `unsupported_import`。仍待实现对象字面量的共享写入、运行中回收和多项目 references。 | [语义与边界](../tools/typescript/README.md) · [普通类示例](../examples/typescript-compatibility/convert/classes.ts) · [普通类及全局安装验收](../target/self-host/work-1-classes-acceptance/acceptance.json) · [重载验收](../target/self-host/work-1-overloads-final/acceptance.json) · [此前模块验收](../target/self-host/work-1-typescript-modules-acceptance.json) |
| 函数和控制流 | 支持 `const`、`let`、赋值、`if`（花括号块前可省略圆括号）、判别联合穷尽 `switch`、`while`、`for`、无标签的 `break` 和 `continue`、`return`、`++` 和 `--`。switch selector 限于不可变联合局部或参数的判别字段，case 标签为与判别字段匹配的字符串或布尔字面量，每个 case 体必须是块且没有 fallthrough，case 块不能以 `break` 退出 switch。无 `default` 时覆盖全部变体，`default` 最多一个且位于最后。各 case 按标签收窄 payload，所有分支退出时 switch 也保证退出。稳定诊断覆盖 79–84 和 122，未知标签使用 `unknown_union_tag`。函数参数和返回类型显式声明。 | [switch 示例](../examples/switch.xts) · [switch 验收](../bootstrap/verify_switch.py) |
| 推导和重载 | 从初始化表达式推导局部类型，无固定宽度上下文的数值字面量推导为 `number`。函数按参数匹配选重载，精确类型优先，歧义报错。 | [推导示例](../examples/inference.xts) · [类型检查验收](../bootstrap/verify_typecheck.py) |
| 原生静态泛型 | 具名记录与判别联合支持显式类型实参，按声明和具体实参单态化。同步具名函数支持在直接调用中显式实例化与推导，HTTP 用例检查解码与校验的类型衔接。`strings.parseInt` 返回 `Result<i32, u8>`，可用 `if const result = parseInt(text); result.ok { ... } else { ... }` 建立局部结果绑定并在两个分支收窄。 | [规格](spec.md#原生静态泛型与返回值) · [分支示例](../examples/if-initializer.xts) · [泛型回归](../bootstrap/verify_generics.py) |
| 字段简写与借用记录 | `{ head, body }` 用同名变量初始化字段。具名记录的 `readonly Slice<T>` 字段可随同步 XTS 参数传递，记录的生命期受调用约束。 | [示例](../examples/borrowed-request.xts) · [验证](../bootstrap/verify_borrowed_records.py) |
| 原生动态对象 | `v_object` 支持共享引用、嵌套对象、点号和字符串下标读写。读取得到 `v_value`，提取具体类型时检查标签。`Object.hasOwn` 区分缺失与显式 `undefined`。运行库按需链接。 | [示例](../examples/v-object.xts) · [规格](spec.md#216-原生动态对象) · [验证](../bootstrap/verify_v_object.py) |
| 原生函数值 | 支持函数值传参、返回和跨 XTS 模块间接调用。函数类型可写为 `(value: i32) => i32` 或具名别名。具名记录的只读函数字段可由闭包初始化，并通过成员调用。 | [回调记录示例](../examples/callable-records.xts) · [函数值规格](spec.md#29-原生函数值) · [专项验收](../bootstrap/verify_callable_records.py) |
| 原生闭包 | 箭头可读写外层共享绑定并由函数返回。工厂各次调用和每次执行局部声明的存储独立。捕获存储和环境随最外层原生入口正常退出回收。 | [闭包示例](../examples/closures.xts) · [函数值规格](spec.md#29-原生函数值) |
| 类型和组合 | `type` 声明按值复制的记录，以及字符串或布尔标签的判别联合，嵌套记录用字面量初始化。记录、联合和接口字段可标记 `readonly`。纯字段 `interface` 支持多个 `extends` 基接口，以声明顺序投影字段。接口仍能声明和继承方法签名，记录只能提供字段。判别联合支持不可变绑定收窄与穷尽 switch。标准库二态结果用 `.ok` 收窄，可写 `if result.ok { ... }`。原生 `class` 支持字符串、数值与布尔字段、构造器和直接实例方法。v22 支持类内联多层具名记录，叶子可为数值或布尔类型。读取坐标为值副本，对实例别名写入会更新同一玩家。分开构造的实例可独立修改，别名和函数返回值保留共享写入。 | [类内联坐标](../examples/player-position.xts) · [类字符串字段](../examples/Player.xts) · [组合设计](adr/0004-composition.md) · [引用类](../examples/Counter.xts) · [记录组合](../examples/composition.xts) · [接口验收](../bootstrap/verify_interface.py) · [switch 验收](../bootstrap/verify_switch.py) |
| 空值和可选参数 | `T \| null` 接受显式空值。尾部 `value?: T` 省略时取 `null`。在非空分支可直接使用局部变量；`v!` 在空值处报告文件和行。可空标量传给 `std.println` 会打印其值或一行 `null`。 | [可选参数](../examples/nullable.xts) · [断言与打印](../examples/non-null.xts) · [可空类型专项](../bootstrap/verify_nullable.py) |
| 原生 Map | 显式导入 `collect`。五种键和七种值可组成 35 个具体 Map 类型，`get` 缺键时返回 `null`。字符串键按 UTF-16 内容匹配，赋值和传参共享同一实例。能证明局部使用的实例可在退出作用域时释放桶和键。 | [多类型示例](../examples/typed-map.xts) · [标准库实现](../stdlib/collect.xts) · [集合专项](../bootstrap/verify_collect.py) |
| 原生 Set | 从 `collect` 导入，支持 Map 的五种键类型。重复加入只保留一个元素。引用别名共享修改，字符串按 UTF-16 内容比较。编译器可提前释放能证明局部使用的字符串 Set。 | [示例](../examples/set.xts) · [集合专项](../bootstrap/verify_collect.py) |
| 数值与字符串 | 支持 binary64 `number`、`u8`、`u32`、`i32`、`usize`、`boolean` 和 UTF-16 `string`。`as` 提供受检的精确数值转换：`u8`、`u32`、`i32` 可无损转为 `number`，`usize` 仅在不超过 `2^53` 时转为 `number`；整数之间检查符号与范围，`number` 转整数检查有限、整数及目标范围。整数支持位运算与移位，移位量越界时触发 trap。基本类型支持 `.toString()`、字符串 `+` 和模板插值，表达式按源码顺序求值。 | [位运算示例](../examples/bitwise.xts) · [标量生成](../compiler/c_scalar.xts) · [C 生成验收](../bootstrap/verify_codegen.py) |
| JSON | v20 自举包提供原生 `json.stringify`、`parse`、`get`、`at`、`keyAt`。静态编码支持类、记录和标量容器；解析返回判别联合，容器按需访问。 | [JSON 规格](spec.md#25-json-标准模块) · [OC 示例](../examples/json.xts) · [JSON 专项](../bootstrap/verify_json.py) |
| TCP | `net` 提供 macOS arm64 同步 IPv4 和 IPv6 TCP。支持监听、连接、接受连接、按字节数读写、EOF 和关闭。句柄由同一运行库实例的当前线程入口持有，入口正常返回时清理仍打开的套接字。 | [IPv6 回环](../examples/net-ipv6-loopback.xts) · [IPv4 回环](../examples/net-loopback.xts) · [接口规格](spec.md#28-原生-tcp-标准模块) |
| UDP | `net` 提供 macOS arm64 同步 IPv4 和 IPv6 UDP。支持绑定、发送和单条接收，返回来源、已写入字节数及截断状态。空报文和零接收容量仍有明确的报文边界。IPv6 来源地址按值返回，可直接用于回包。 | [IPv6 回环](../examples/net-udp-ipv6-loopback.xts) · [IPv4 回环](../examples/net-udp-loopback.xts) · [接口规格](spec.md#210-原生-udp-数据报) |
| 原生异步 | macOS arm64 可执行程序支持具名异步函数、跨 XTS 模块调用、布尔和数值传参与返回、直接 `await os.sleep(ms)`。`await` 支持函数体最外层的语句、绑定初始化和返回。普通与分模块构建共用单线程无栈协程运行时。 | [示例](../examples/async-functions.xts) · [规格](spec.md#211-原生异步入口与定时器) · [专项](../bootstrap/verify_async.py) |
| 并行任务 | `task.spawn` 将具名同步或异步函数提交给 pthread 池，在原事件循环中 `await` 标量结果。异步工作任务在 `await os.sleep(...)` 时归还线程，到期后可换线程恢复同一帧。句柄离开作用域且调度器完成通知后回收帧，入口退出前收尾未等待的任务。 | [同步示例](../examples/task-spawn.xts) · [异步示例](../examples/task-async.xts) · [专项](../bootstrap/verify_task_spawn.py) |
| 异步 TCP | 已建立的 IPv4/IPv6 TCP 流支持 `await net.readAsync` 和 `await net.writeAsync`，以本地固定字节数组为缓冲区。读写均可设截止时间，TCP 就绪和定时器共用单线程事件循环。 | [回环示例](../examples/net-async-loopback.xts) · [规格](spec.md#212-异步-tcp-收发) · [专项](../bootstrap/verify_async_tcp.py) |
| 异步 TCP 服务端 | 支持 `await net.acceptAsync`、分支和循环体内的 `await`、带截止时间的读取，以及 `os.workers` 的固定连接处理容量。 | [多客户端示例](../examples/net-async-server.xts) · [规格](spec.md#213-异步-tcp-服务端) · [专项](../bootstrap/verify_async_server.py) |
| HTTP | 官方 `http` 提供方法与路径注册、单段路径参数、UTF-8 正文和文本或 JSON 响应。同步处理函数可接收 `req: Request<Slice<u8>>`。应用可把已验证的正文传给接收 `Request<Body>` 的函数。路由处理 `HEAD`、`404` 和带 `Allow` 的 `405`。底层 HTTP/1.1 服务端支持持久连接、最多 16 KiB 的固定长度或分块正文和读写截止。`await http.fetch` 异步执行 HTTP 或 HTTPS GET，返回状态与最多 1 MiB 的 UTF-8 正文。 | [应用路由](spec.md#http-应用路由) · [路由示例](../examples/http-router-server.xts) · [键值服务](../examples/http-kv-server.xts) · [客户端示例](../examples/http-fetch-async.xts) |
| 文本工具 | `strings` 提供查找、裁剪、切片和严格十进制 `parseInt`。字符串位置按 UTF-16 码元计数。`decodeUtf8` 接收整段字节切片或指定字节范围，成功时返回可独立持有的字符串。 | [示例](../examples/strings.xts) · [接口](../stdlib/strings.xts) · [验收](../bootstrap/verify_strings.py) |
| 通用标准库 | `std` 提供 `print`、`println`、取整、幂、对数、三角函数、欧氏距离和浮点余数。`abs` 有 `number` 和 `i32` 重载，`i32` 最小值触发溢出 trap。 | [标准库](../stdlib/std.xts) · [数学示例](../examples/math.xts) · [数学验收](../bootstrap/verify_std.py) |
| 时间 | `time` 提供 Unix 毫秒、单调纳秒、Gregorian UTC 正向与反向换算、ISO 和可读格式化。`DateTime.year` 覆盖完整 `usize` 秒输入范围，纪元前墙钟触发溢出 trap，UTC 日历计算独立于宿主时区。 | [时间模块](../stdlib/time.xts) · [时间示例](../examples/time.xts) · [时间验收](../bootstrap/verify_time.py) |
| 操作系统 | `os.sleepMillis` 阻塞当前线程并在 `EINTR` 后等待剩余时长，`await os.sleep` 通过事件循环挂起协程。`os` 提供子进程启动和 stdout 捕获。 | [系统模块](../stdlib/os.xts) · [进程验收](../bootstrap/verify_process.py) |
| 文件系统 | `fs` 提供同步文件读写、大小查询、目录枚举、创建、移除和重命名。路径使用 UTF-8 字节切片。目前在 macOS arm64 验收。 | [文件系统模块](../stdlib/fs.xts) · [文件验收](../bootstrap/verify_io.py) · [目录验收](../bootstrap/verify_fs.py) |
| 数组、切片与安全检查 | 固定数组 `Array<T, N>`、只读 `Slice<T>`、从调用方存储进入的 `MutSlice<T>`。下标带边界检查，可写切片使用词法重借用，C ABI 入口检查非空、长度和对齐。 | [切片示例](../examples/codegen.xts) · [ABI 验收](../bootstrap/verify_abi.py) |
| 底层操作和 FFI | `unsafe` 内可使用 `Ptr<T>`、显式指针转换、地址偏移、volatile 读写与原生调用。内联汇编目前只支持空模板和 `nop` 变体。`declare fn` 可用 `from "symbol"` 指定链接符号。 | [底层示例](../examples/unsafe.xts) · [FFI 示例](../examples/ffi.xts) |
| 编辑器 | VS Code 扩展识别 `.xts`，支持着色、代码片段、保存检查和 lint、推导提示、`std.`、`json.` 等命名空间补全、`this` 起始的具名记录链、局部类实例及其别名的成员补全、文档格式化及运行命令。扩展把自己注册为 `static-ts` 的默认 formatter，Format Document、保存格式化和 macOS 的 Option+Shift+F 会直接使用 `xtsc fmt --stdin`。标题栏提供 Format 和 Lint 按钮。未配置编译器路径时，默认使用 PATH 中的 `xtsc`，缺失时依次查找工作区 release 和 debug。类方法和构造器的 `this.` 补全显示当前类的字段和方法。当前 Rust 工作区构建的 `xtsc check-server` 在同一进程内处理 check 和 lint，复用模块 AST，并在接口摘要、函数源码和函数声明范围均未变化时跳过对应函数体检查；修改依赖、签名、类型布局、导入拓扑或函数位置会使相关缓存失效。XTS 自举驱动尚未实现该协议，客户端检测到不支持时回退单次进程。检查和补全由编译器 JSON 接口提供，编辑期间变化的旧 check/lint 结果会被丢弃，启动或 JSON 协议失败会进入 Problems。每次检查在 `XTS` 输出通道记录实测耗时、诊断数、提示数、编译器来源和传输方式；成功或已解析 JSON 的失败检查不再倾倒完整 JSON。 | [扩展](../editors/vscode/README.md) · [检查会话 ADR](adr/0003-incremental-editor-check.md) |

## 编译和运行

`compiler/driver.xts` 加载静态模块图，完成绑定、类型检查及 C11 生成，再由 Clang 和系统链接器产出机器码。纯原生程序使用随产物按需生成的 C 运行库和系统库，直接遵循 C ABI 和宿主系统调用约定。能证明局部使用的小对象和临时字符串可在退出作用域时回收。跨作用域的对象和文本由最外层原生入口的线程局部分配区持有。事件循环入口在分配超过阈值时从栈、寄存器和活动协程帧出发做保守标记，回收不可达的分配，批处理编译路径保持原有分配区语义。 [XTS C 后端](../compiler/codegen.xts) · [局部存储示例](../examples/local-storage.xts) · [运行库](../src/runtime)

- `xtsc run` 构建并执行临时程序，可转发参数及退出码。可输出可执行文件、`.o`、`.dylib`、C 源和 `.h`。`--emit=decl` 默认生成 `.d.xts`，调用方导入声明并链接对应原生产物。C 测试客户端已经验证动态库加载。 [驱动与 ABI 验收](../bootstrap/README.md#xts-驱动构建原生产物)
- `--check` 也能把内嵌标准库源文件作为根模块检查。标准库输出内建函数按 `std` 身份解析，编辑器打开 `stdlib/std.xts` 时不再产生 `writeStdout` 缺失诊断。类型被当函数调用会使用稳定的 `type_not_callable` 诊断。 [类型检查验收](../bootstrap/verify_typecheck.py)
- Rust CLI 和当前 XTS 自举驱动均提供 `xtsc fmt` 和 `xtsc lint --json`。规则覆盖两空格花括号缩进、同行二元运算符和赋值空格、空行、尾随空白、LF 行尾和文件末尾换行，并保护模板文本与块注释。格式化用同目录临时文件原子替换并保留权限。lint 使用编辑器检查协议与稳定规则代码，行级诊断复用布局行索引。文件入口沿用模块加载器的 `.xts` 和目录解析规则。 [格式规则](spec.md#31-命令行) · [验收脚本](../bootstrap/verify_format.py)
- `--cache-dir` 或 `XTSC_CACHE_DIR` 启用 C/ABI 与目标文件缓存。`--incremental` 为可执行文件和动态库复用模块对象，按使用的函数签名和类型布局判定失效。热构建仍解析源码、预处理实际 C 输入并重新链接，链接读取当前原生依赖。 [缓存实现与验收](../compiler/driver_cache.xts) · [基准](../bootstrap/README.md#2026-11-27-xts-原生构建基准)
- 两套后端按已绑定调用生成 `std`、`time`、`os` 和 `fs` 的函数，保留传递依赖。字符串临时分配区按实际生成的函数启用。全图类型检查与用户模块的原生导出均参与构建。 [标准库裁剪与体积对照](../bootstrap/README.md#内置-std-函数裁剪)

## 当前自举包和复现

全局使用 v77，下一代引导可使用 `work-2-v77-http-jwt-r2-candidate`。`jwt.verifyHs256` 完成签名和声明验证，HTTP Bearer 示例区分 `401` 与 `403`。VS Code 0.1.54 可从 `http.route(..., createItem)` 跳到函数定义。两条自举链的 116 个源文件和四份 stage2/stage3 一致。55 项完整门禁、74 项编辑器回归和真实隔离宿主通过，装机后在仓库外复验跳转与 HTTP JWT。 [候选](../target/self-host/work-2-v77-http-jwt-r2-candidate/report.json) · [完整门禁](../target/self-host/work-2-v77-http-jwt-acceptance.json) · [编辑器](../target/self-host/work-2-v77-http-jwt-editor.json) · [装机](../target/self-host/work-2-v77-http-jwt-installed.json)

v76 交付具名异步工作任务，定时器到期后可换 pthread 恢复。双路径自举的 114 个源文件和四份 stage2/stage3 一致。54 项完整门禁、72 项编辑器回归与 VS Code 0.1.53 的真实隔离宿主均通过。安装后从仓库外运行定时任务示例输出 `42`，四个增量对象全部热命中。[候选](../target/self-host/work-18-v76-task-async-candidate/report.json) · [完整门禁](../target/self-host/work-18-v76-task-async-acceptance-r2.json) · [编辑器](../target/self-host/work-18-v76-task-async-editor.json) · [装机](../target/self-host/work-18-v76-task-async-installed.json)

v75 交付任务帧随作用域回收。四路并发下累计提交 100 万次，峰值 5–6 个任务帧和 1.80–1.81 MiB RSS。双路径自举产物一致，54 项完整门禁和 71 项编辑器回归通过。仓库外复验任务示例、补全、四个增量对象的全部热命中及 v74 HTTP 回环。[候选](../target/self-host/work-18-v75-task-lifetime-candidate/report.json) · [完整门禁](../target/self-host/work-18-v75-task-lifetime-acceptance.json) · [回收数据](../target/self-host/work-18-v75-task-lifetime-memory.json) · [装机](../target/self-host/work-18-v75-task-lifetime-installed.json)

v74 新增 HTTP 标准库的 `header` 和 `query`，类型管道示例使用同步守卫。双路径的 113 个源文件和四份 stage2/stage3 一致，编译器二进制沿用 v73。54 项完整门禁和 VS Code 0.1.52 的 71 项编辑器回归通过。仓库外以安装资源复验回环、补全以及八个增量对象的全部热命中。 [候选](../target/self-host/work-2-v74-http-request-candidate/report.json) · [完整门禁](../target/self-host/work-2-v74-http-request-final-acceptance.json) · [装机](../target/self-host/work-2-v74-http-request-installed.json)

v73 交付 `task.spawn`，保留 v72 的 `if const` 和 `Result` 的布尔 `.ok` 收窄。双路径的 113 个源文件和四份 stage2/stage3 一致。53 项完整门禁及 71 项编辑器回归通过。VS Code 0.1.52 的隔离宿主验证了 `task.spawn` 补全、诊断和类型提示。仓库外以安装资源复验了示例、冷热增量构建和 v72 示例。[候选](../target/self-host/work-18-v73-task-spawn-candidate/report.json) · [完整门禁](../target/self-host/work-18-v73-task-spawn-acceptance.json) · [编辑器](../target/self-host/work-18-v73-task-spawn-editor.json) · [装机](../target/self-host/work-18-v73-task-spawn-installed.json)

v72 交付 `if const` 与 `Result` 的布尔 `.ok` 收窄，保留 v71 的 M:N 原型。双路径的 109 个源文件和四份 stage2/stage3 一致。52 项完整门禁和 69 项编辑器测试通过，VS Code 0.1.51 的隔离宿主验证分支类型提示、格式化和作用域诊断。仓库外使用安装资源运行示例，成功与失败分支输出符合预期，四个对象全部热命中。[候选](../target/self-host/work-2-v72-if-result-candidate/report.json) · [完整门禁](../target/self-host/work-2-v72-if-result-frozen-acceptance.json) · [编辑器](../target/self-host/work-2-v72-if-result-editor.json) · [装机](../target/self-host/work-2-v72-if-result-installed.json)

v71 交付 M:N 原型资源包。双路径的 108 个源文件和四份 stage2/stage3 一致，编译器机器码沿用 v70。51 项完整门禁和 67 项编辑器回归通过。仓库外使用安装资源运行 XTS 调度示例，核对四线程迁移及校验和。[候选](../target/self-host/work-18-v71-mn-prototype-candidate/report.json) · [完整门禁](../target/self-host/work-18-v71-mn-prototype-acceptance.json) · [装机](../target/self-host/work-18-v71-mn-prototype-installed.json)

v70 交付同步具名泛型函数的实参推导和跨模块单态化。50 项完整门禁和 67 项编辑器回归通过。VS Code 0.1.50 已安装，仓库外复验 HTTP 类型管道回环和 8 个增量模块对象热命中。[v70 候选](../target/self-host/work-2-v70-generic-fn-r2-candidate/report.json) · [装机](../target/self-host/work-2-v70-generic-fn-r2-installed.json) · [编辑器](../target/self-host/work-2-v70-generic-fn-r2-editor.json)

v69 交付原生泛型记录和判别联合。保留 v68 r2 性能优化。两条自举链的 104 个源文件与四份 stage2/stage3 产物一致。49 项完整门禁和 65 项编辑器测试通过。当时使用 VS Code 0.1.49，隔离宿主验证泛型提示、诊断和格式化。仓库外复验类型化 HTTP 请求、`parseInt` 和真实增量构建。 [候选](../target/self-host/work-2-v69-generics-candidate/report.json) · [完整门禁](../target/self-host/work-2-v69-generics-acceptance.json) · [装机](../target/self-host/work-2-v69-generics-installed.json) · [编辑器](../target/self-host/work-2-v69-generics-editor.json)

v68 r2 交付动态对象性能优化。从 v67 和固定 seed 自举的 102 个源文件与四份 stage2/stage3 产物一致。48 项完整门禁和 63 项编辑器回归通过。仓库外复验动态对象、局部数值对象及分模块缓存。相比 v66，局部固定字段读改写快约 14 倍，跨模块固定键读改写快 2.25–2.43 倍。[v68 r2 候选](../target/self-host/work-18-v68-v-object-r2-candidate/report.json) · [完整门禁](../target/self-host/work-18-v68-v-object-r2-acceptance.json) · [装机验收](../target/self-host/work-18-v68-v-object-r2-installed.json) · [性能](../work/work-18.md#r2-性能)

v67 交付具名函数类型和只读函数字段。当时使用 VS Code 0.1.48，仓库外复验函数字段示例、KV 增量缓存和快照恢复。[v67 候选](../target/self-host/work-18-v67-candidate/report.json) · [装机验收](../target/self-host/work-18-v67-installed.json)

v66 交付原生动态对象。47 项完整门禁和 63 项编辑器测试通过，隔离宿主复验动态类型提示、诊断和格式化，仓库外复验动态对象示例及分模块缓存。[完整门禁](../target/self-host/work-18-v66-acceptance-r2.json) · [装机验收](../target/self-host/work-18-v66-installed.json) · [性能基准](../work/work-18.md#v66-原生动态对象)

v65 交付字段简写和同步借用记录。46 项完整门禁和 61 项编辑器测试通过。[v65 候选](../target/self-host/work-18-v65-candidate/report.json) · [装机验收](../target/self-host/work-18-v65-installed.json)

v64 交付官方 HTTP 路由。45 项完整门禁和 61 项编辑器测试通过，仓库外复验普通和真实增量构建。[v64 候选](../target/self-host/work-18-v64-candidate/report.json) · [装机验收](../target/self-host/work-18-v64-installed.json)

v63 交付 `--snapshot`。实际文件写入失败后保留原快照，重启可读回旧值。44 项完整门禁和 61 项编辑器测试通过，仓库外用全局编译器复验冷增量编译 11 个模块对象，热构建全部命中。[完整门禁](../target/self-host/work-18-v63-acceptance-r2.json) · [装机验收](../target/self-host/work-18-v63-installed.json)

v62 交付 `createServerWithBody`、`decodeUtf8` 和内存键值示例。43 项完整门禁和 61 项编辑器测试通过。VS Code 0.1.45 通过编译器协议提供新接口的补全和定义跳转。仓库外用全局编译器构建并运行了内存键值服务，冷增量编译 8 个模块对象，热构建全部命中。[候选验收](../target/self-host/work-18-v62-acceptance.json) · [装机验收](../target/self-host/work-18-v62-installed.json)

v61 修复增量构建的跨模块回收、集合桶预算、同步局部 Map 扩容和 `strings` 的跨产物链接。双路径自举一致，完整门禁 42 项与编辑器 59 项通过。仓库外以全局编译器用增量模式运行了 `strings` 和异步定时器示例。[候选验收](../target/self-host/work-18-v61-acceptance-r2.json) · [装机验收](../target/self-host/work-18-v61-installed.json)

v60 r10 交付异步入口的保守回收、`strings` 和分层门禁，并纳入 HTTP/1.1 分块上传。`POST /echo` 回显最多 16 KiB 的解码正文，保留流水线中下一条请求。 [v60 记录](../work/work-18.md) · [分块上传验收](../target/self-host/work-1-http-chunked-acceptance.json)

v59 r2 将标准库 18 个二态结果迁到 `.ok`，`if` 和 `else if` 可在块前省略圆括号。v58 r2 与固定 seed 引导的四份 stage2/stage3 一致。39 项候选门禁和 59 项编辑器测试通过。仓库外复验了文件成功与失败分支、增量构建、异步 HTTP 和两种 `if` 的格式化，真实 VS Code 验证了收窄诊断。[候选验收](../target/self-host/work-3-v59-ok-if-r2-acceptance.json) · [装机验收](../target/self-host/work-3-v59-ok-if-r2-installed.json) · [编辑器验收](../target/self-host/work-3-v59-ok-if-r2-editor.json)

v58 交付异步 `http.fetch` 和 VS Code 0.1.44。v57 和固定 seed 两条引导链得到一致的四份 stage2/stage3，39 项门禁和 58 项编辑器测试通过。使用全局编译器从仓库外验证了慢响应、并发请求、定时器和冷、热增量构建。实际 VS Code 宿主验证了两个异步 `fetch` 签名、声明跳转和缺少 `await` 的诊断。[候选验收](../target/self-host/work-1-v58-async-fetch-acceptance.json) · [装机验收](../target/self-host/work-1-v58-async-fetch-installed.json)

v57 交付了 `http.createServer` 和首版 `http.fetch`。57 项编辑器测试和 HTTP、函数值、异步、ABI 等专项通过。[专项](../target/self-host/work-1-v57-http-api-regression.json) · [装机](../target/self-host/work-1-v57-http-api-installed.json)

v56 拆分 `fs`，由 v55 和固定 `seed-v3-switch` 分别引导。38 项候选门禁和 56 项编辑器测试通过。仓库外复验了 `fs` 普通与增量构建、同步文件、进程和异步定时器。真实 VS Code 验证了 `fs.` 补全、定义跳转和旧 `os.fileSize` 诊断。[候选验收](../target/self-host/work-3-v56-fs-acceptance.json) · [装机验收](../target/self-host/work-3-v56-fs-installed.json) · [编辑器验收](../target/self-host/work-3-v56-fs-editor.json)

v55 交付异步 TCP 写截止，HTTP 响应头和正文共用两秒预算。v54 和固定 seed 引导的四份 stage2/stage3 一致。异步 TCP、HTTP 真实背压、包资源、冻结类型检查和 C 生成专项通过。56 项编辑器用例及全局 VS Code 的四参补全与声明跳转通过。[专项](../target/self-host/work-1-v55-write-deadline-regression.json) · [装机](../target/self-host/work-1-v55-write-deadline-installed.json)

v54 拆分时间与系统 API。v53 和固定 `seed-v3-switch` 分别引导，四份 stage2/stage3 一致。38 项候选门禁和 56 项编辑器测试通过。仓库外验证了时间普通与增量构建、异步定时器、文件和进程示例，真实 VS Code 验证两个模块的补全和定义跳转。[候选验收](../target/self-host/work-3-v54-time-os-acceptance.json) · [装机验收](../target/self-host/work-3-v54-time-os-installed.json) · [编辑器验收](../target/self-host/work-3-v54-time-os-editor.json)

v53 的 HTTP 示例支持连接复用、按顺序回复流水线请求、空闲关闭和每连接 16 请求上限。v52 和固定 seed 引导 v53 得到一致的四份 stage2/stage3。HTTP、异步 TCP、包资源和 55 项编辑器回归通过。仓库外用全局编译器复验连接复用和 HTTP 补全协议。[v53 专项](../target/self-host/work-1-v53-http-keepalive-regression.json) · [v53 装机](../target/self-host/work-1-v53-http-keepalive-installed.json)

v51 验收 HTTP 路由与中文响应后，v52 交付固定长度二进制回显，仓库外复验三个路由及 HTTP 补全协议。[v51 装机](../target/self-host/work-1-v51-http-routes-installed.json) · [v52 专项](../target/self-host/work-1-v52-http-echo-regression.json) · [v52 装机](../target/self-host/work-1-v52-http-echo-installed.json)

v50 修复 `await os.sleep(...)` 的声明跳转。v49 和固定 seed 引导的四份 stage2/stage3 一致，55 项编辑器测试及包资源、定时器、异步 TCP 与 HTTP 专项通过。仓库外使用全局编译器和真实 VS Code 验证跳转。[专项回归](../target/self-host/work-1-v50-timer-definition-regression.json) · [装机验收](../target/self-host/work-1-v50-timer-definition-installed.json)

v49 从 v48 r2 和固定 `seed-v3-switch` 分别引导，四份 stage2/stage3 的 SHA-256 均为 `917c8d965f0d437cc1649287c12733ff6ccd728924dc2a8f77734214a4bdfad1`。38 项候选门禁和 54 项编辑器测试通过。仓库外复验 HTTP 健康端点、IPv4/IPv6 异步 TCP 服务端和真实 VS Code 补全。[候选验收](../target/self-host/work-1-v49-http-health-acceptance.json) · [装机验收](../target/self-host/work-1-v49-http-health-installed.json)

v48 r2 交付异步 TCP 服务端和 VS Code 0.1.39。v47 r2 和固定 `seed-v3-switch` 分别引导，四份 stage2/stage3 的 SHA-256 均为 `3f86655de17fd711b1bd513fcdcb4ac096b74b20392d6f008c58b21af027bd84`。37 项门禁和 54 项编辑器测试通过。仓库外 IPv4/IPv6 验证两个 worker 的连接上限、回包和空闲读超时。真实 VS Code 通过补全、诊断和格式化复验。[候选验收](../target/self-host/work-1-v48-async-server-r2-acceptance.json) · [装机验收](../target/self-host/work-1-v48-async-server-r2-installed.json)

v47 r2 交付异步 TCP 收发和 VS Code 0.1.38 的装机验收。v46 r3 和固定 `seed-v3-switch` 分别引导，四份 stage2/stage3 的 SHA-256 均为 `5d7734e213117e1d777f99b1fc0ec0c9446ea2dab0da3efb8a74fa3ab38119ce`。36 项候选门禁和 54 项编辑器测试全部通过。仓库外运行了异步 TCP、原有 IPv4/IPv6 TCP 与 UDP、具名异步函数和定时器示例。真实 VS Code 宿主验证了异步收发与 `os.join` 补全。[候选验收](../target/self-host/work-1-v47-async-tcp-r2-acceptance.json) · [装机验收](../target/self-host/work-1-v47-async-tcp-r2-installed.json)

v46 交付具名异步函数和 VS Code 0.1.38。v45 和固定 `seed-v3-switch` 的引导产物一致，35 项候选门禁和 54 项编辑器测试全部通过。仓库外验证具名异步函数的普通和增量构建、异步定时器、同步示例和 IPv6 UDP。真实扩展宿主验证了异步签名补全、格式化和诊断。[候选验收](../target/self-host/work-3-v46-async-functions-r3-acceptance.json) · [装机验收](../target/self-host/work-3-v46-async-functions-r3-installed.json) · [编辑器验收](../target/self-host/work-3-v46-async-functions-editor.json)

v45 交付 IPv6 UDP 的标准库、运行库和回环示例。v44 和固定 `seed-v3-switch` 两条引导链的产物一致。35 项候选门禁和 54 项编辑器测试通过。仓库外验证了 IPv6/IPv4 的 UDP 和 TCP、异步定时器以及真实 VS Code 的 `net` 重载补全。[候选验收](../target/self-host/work-1-v45-udp6-acceptance.json) · [装机验收](../target/self-host/work-1-v45-udp6-installed.json)

v44 交付原生异步入口、定时器和 VS Code 0.1.37。v43 r2 和固定 `seed-v3-switch` 两条引导链的产物一致。聚合验收在沙箱内通过 31 项，三项网络回环因绑定限制改在沙箱外复跑通过。54 项编辑器测试零跳过。[候选验收](../target/self-host/work-3-v44-async-acceptance.json) · [装机验收](../target/self-host/work-3-v44-async-installed.json)

v43 r2 随包提供新版网络标准库、运行库和 `::1` 示例。v42 和固定 `seed-v3-switch` 分别引导，四份 stage2/stage3 一致。33 项候选门禁和 52 项编辑器测试通过。仓库外依次运行 IPv6 TCP、IPv4 TCP 和 IPv4 UDP，真实扩展宿主验证了 `net.ipv6` 与两种端点的重载补全。 [候选验收](../target/self-host/work-1-v43-ipv6-r2-acceptance.json) · [装机验收](../target/self-host/work-1-v43-ipv6-r2-installed.json)

v41 交付原生闭包和 VS Code 0.1.35。v40 和固定 `seed-v3-switch` 两条引导链一致。31 项候选门禁和 52 项编辑器测试通过。仓库外验证普通和 Release 的逃逸闭包，以及真实扩展宿主的签名补全、推导提示、借用捕获诊断和格式化。[候选验收](../target/self-host/work-1-v41-closures-acceptance.json) · [装机验收](../target/self-host/work-1-v41-closures-installed.json)

v40 交付原生无捕获函数值和 VS Code 0.1.34。v39 和固定 `seed-v3-switch` 分别引导，四份 stage2/stage3 的 SHA-256 均为 `bf61f150bce39bd4d08b3d49bca7810685e7753b33e37615b3292c9606be430d`。31 项候选门禁和 52 项编辑器测试通过。仓库外验证了普通和 Release 回调示例，并用已安装的扩展核对签名补全、推导提示、捕获诊断和格式化。[候选验收](../target/self-host/work-1-v40-function-values-acceptance.json) · [装机验收](../target/self-host/work-1-v40-function-values-installed.json)

v39 交付 VS Code 函数定义跳转。Cmd+点按已绑定的函数调用名可定位声明，包括跨文件重载。v38 和固定 `seed-v3-switch` 引导的四份 stage2/stage3 均为 `e92ab922ba962f99da5c95e747d074b6ac2b289face545e9c16cc8fc2bb1eb44`。30 项候选门禁和 50 项编辑器测试通过，仓库外以实际安装的扩展验证了未保存入口和跨文件跳转。[定义查询](spec.md#31-命令行) · [候选验收](../target/self-host/work-1-v39-definition-acceptance.json) · [装机验收](../target/self-host/work-1-v39-definition-installed.json)

v38 交付同步 TCP 与 VS Code 0.1.32 的 `net.` 补全。v37 r2 与固定 `seed-v3-switch` 分别引导，四份 stage2/stage3 的 SHA-256 均为 `5b11650527268b2d3c0ccef5160db70e28d38b43faff215cf638aa2b8d639116`。30 项候选门禁通过，其中编辑器 47 项通过。仓库外核对 65 个安装源文件，使用全局编译器跑通 TCP 回环和分模块冷热缓存，并在真实 VS Code 扩展宿主复验 `net.` 补全、格式化和裸指针调用诊断。[候选验收](../target/self-host/work-1-v38-net-verified.json) · [装机验收](../target/self-host/work-1-v38-net-installed.json) · [VSIX](../dist/static-ts-vscode-0.1.32.vsix)

v37 r2 的 Map 将最多四个 UTF-16 码元的键存入槽位，查询直接使用原字符串计算哈希。5000 万次插入并读回校验时，v36 Release、v37 r2 Release 和 Bun 1.4.4 的同场七轮中位数为 912.34、752.01 和 943.56 ms。v36 与固定 seed 分别引导，四份 stage2/stage3 的 SHA-256 均为 `75f846b0f0675173930ef4bc6c9d3a0b08616bc11905c6c7a78dd42a13dd937c`。29 项候选门禁通过，仓库外核对全部 61 个安装文件、Release 运行及分模块缓存。[原始样本](../target/benchmarks/v37-map-number/release-r2.json) · [查询对照](../target/benchmarks/v37-map-number/lookup-r2.json) · [候选验收](../target/self-host/work-1-v37-map-inline-key-r2-verified.json) · [装机验收](../target/self-host/work-1-v37-map-inline-key-r2-installed.json)

v36 交付的局部类与临时文本回收，在 100 万次局部类与字符串处理的 Release 对照中把循环中位数从 22.84 降至 13.17 ms，峰值 RSS 从 46.89 降至 1.64 MiB。[原始样本](../target/benchmarks/v36-local-storage/comparison.json) · [装机验收](../target/self-host/work-1-v36-local-storage-installed.json)

v35 交付的局部 Map 回收、数字字符串实参借用和两位十进制格式化，把 500 万次字符串 Map 插入的 Release 循环中位数从 236.3 降至 133.9 ms，峰值 RSS 从 612.6 降至 1.78 MiB。[原始样本](../target/benchmarks/v35-map-strings/release-comparison.json) · [装机验收](../target/self-host/work-1-v35-map-strings-installed.json)

v34 交付的格式化覆盖行内逗号、冒号、可选参数、箭头与花括号。[格式化装机验收](../target/self-host/work-1-v34-format-spacing-installed.json)

全局 `ts2xts` 为 `0.1.0-d3766eaff8841043`。显式 TypeScript 入口和 `fn` 语法在 v33 交付，曾通过 309 项 TypeScript 回归。[v33 验收](../target/self-host/work-1-v33-source-fn-installed.json)

v32 交付的字符串 Set 支持临时数字键借用及可证明局部使用时的作用域回收。M1 Pro 的 50 万个单键 Set 基准中，峰值内存由 110.92 MiB 降至 1.69 MiB。v33 的局部 Map 对照中，15,000 组各写 100 个键，XTS 与 Go 的循环中位数分别为 25.8 ms 和 55.6 ms，峰值 RSS 分别为 77.8 MiB 和 10.3 MiB。[Set 原始样本](../target/benchmarks/v32-set-scopes/comparison.json) · [Map 对照](../target/benchmarks/v33-stack/map-lifetime.json)

构造检查采用按 AST 节点压位的内部标记。在 80,042 节点、4 字段的对照模块，标记分配从 80,042 字节降至 10,006 字节。两轮测量均未建立稳定的全进程耗时或峰值 RSS 改善。冻结检查器经过 112 个 ASan/UBSan 正反例。[计时与内存对照](../bootstrap/README.md#构造字段标记) · [跨版本诊断](../target/self-host/work-1-v23-field-marks-independent.json) · [检查器消毒器报告](../target/self-host/work-1-v23-field-marks-sanitized.json)


以下命令从仓库根目录执行。当前自举包使用 Homebrew Clang 22.1.6 和 SDK build 26B118。为下一次引导选择新的输出目录。

```sh
python3 bootstrap/self_host.py --from-stage target/self-host/work-18-v67-candidate \
  --source-root target/self-host/work-18-v67-candidate/sources --output target/self-host/next
python3 bootstrap/verify_bundle_resources.py target/self-host/next
python3 bootstrap/verify_async.py --bundle target/self-host/next
python3 bootstrap/verify_async_tcp.py --bundle target/self-host/next
python3 bootstrap/verify_async_server.py --bundle target/self-host/next
python3 bootstrap/verify_http_health.py --bundle target/self-host/next
python3 bootstrap/verify_http_kv.py --bundle target/self-host/next
python3 bootstrap/verify_http_kv_snapshot.py --bundle target/self-host/next
python3 bootstrap/verify_http_router.py --bundle target/self-host/next
python3 bootstrap/verify_borrowed_records.py --bundle target/self-host/next
python3 bootstrap/verify_callable_records.py --bundle target/self-host/next
python3 bootstrap/verify_http_fetch.py --bundle target/self-host/next
python3 bootstrap/verify_strings.py --bundle target/self-host/next
python3 bootstrap/verify_gc.py --bundle target/self-host/next
python3 bootstrap/verify_http_soak.py --bundle target/self-host/next --requests 10000
python3 bootstrap/verify_format.py --bundle target/self-host/next
python3 bootstrap/verify_classes.py --bundle target/self-host/next
python3 bootstrap/verify_nullable.py --bundle target/self-host/next
python3 bootstrap/verify_functions.py --bundle target/self-host/next
python3 bootstrap/verify_collect.py --bundle target/self-host/next
python3 bootstrap/verify_ipv6.py --bundle target/self-host/next
python3 bootstrap/verify_net.py --bundle target/self-host/next
python3 bootstrap/verify_udp_ipv6.py --bundle target/self-host/next
python3 bootstrap/verify_udp.py --bundle target/self-host/next
python3 bootstrap/verify_json.py --bundle target/self-host/next
python3 bootstrap/verify_interface.py --bundle target/self-host/next
python3 bootstrap/verify_io.py --bundle target/self-host/next --reference target/debug/xtsc
python3 bootstrap/verify_fs.py --bundle target/self-host/next --reference target/debug/xtsc
python3 bootstrap/verify_driver.py --bundle target/self-host/next
python3 bootstrap/verify_abi.py --bundle target/self-host/next
python3 bootstrap/verify_std.py --bundle target/self-host/next
python3 bootstrap/verify_switch.py --bundle target/self-host/next --reference target/debug/xtsc
python3 bootstrap/verify_time.py --bundle target/self-host/next
XTSC_TEST_BUNDLE=target/self-host/next node --test editors/vscode/test/*.test.js
target/self-host/next/stage2/xtsc run examples/switch.xts
```

首次引导可使用 `python3 bootstrap/self_host.py --seed seed-v3-switch --output target/self-host/first`。固定 seed 二进制缺失时，按[恢复流程](../bootstrap/README.md#校验和恢复)从锁定源码重建。

## 待办与暂缓决策

- **构建速度与发布。** 52 模块真实构建使用等效参数比较 Apple Clang 系统入口和直连入口。直连使两轮私有编辑 p95 下降，无改动 p95 的变化方向随轮次翻转。直连结果仍高于无改动 100 ms 和私有编辑 300 ms 的目标。编辑器检查已改为常驻服务并复用未修改函数，但 XTS 自举驱动尚未移植该协议，也没有跨进程持久化。正式发布还需独立宿主与 CI 验收、完整性能记录、固定 seed 的诊断 golden 对照和连续发布验证。 [Clang 对照](../work/work-1.md#同一-apple-clang-的两种入口) · [发布门禁](adr/0001-self-hosting.md#发布门禁)
- **类型与工具链。** 当前接口值支持只读字段访问，以及单基和多基 `extends`。类到接口的转换、动态方法分派、泛型约束和闭包细粒度回收待推进。构造器、错误传播、HTTP 请求校验管道与装饰器见[语言与 HTTP 待办](roadmap.md#语言与-http-待办)。派生暂缓。ECS 反射与存储策略见[讨论提案](roadmap.md#ecs-装饰器提案讨论中)。Formatter 和 lint 已覆盖花括号缩进、行尾空白、行内运算符间距和行尾规则，自动折行与更复杂的续行排版待推进。 [接口协作记录](../work/work-3.md) · [接口验收](../bootstrap/verify_interface.py)
- **标准库。** 本地时区、时区数据库、日期解析与本地化格式、数学常量、随机数、追加/流式/偏移读写、递归删除和文件元数据 API 待实现。
- **原生和 npm 兼容。** 包清单、带操作数和寄存器约束的内联汇编、从 XTS 主动加载动态库、静态库专门验收及 Node.js 兼容进程待推进。Linux `.so`、Windows `.lib` 和 `.dll`、Node-API `.node` 分别需要目标平台或宿主 ABI 验收。 [原生加载与 npm 规格](spec.md#4-原生调用与加载)
- **网络、异步与部署。** `net` 支持同步 IPv4/IPv6 TCP 和 UDP，也支持异步 TCP 接入、收发和读写超时。HTTP 提供回调路由、固定长度与分块请求正文、持久连接和异步 GET。异步主动连接、独立 DNS 和 TLS 仍在路线图上。FaaS ADR 已挂起，保留无栈协程、共享线程池和调用级资源隔离的设计。裸机、MMIO 与 QEMU 后续走单独的实验轨道。 [项目路线图](roadmap.md) · [FaaS ADR](adr/0002-faas-runtime-isolation.md)

每次变更语言行为、ABI、工具链或引导入口时，同步更新这里对应的一行和验收入口。测量结果保存在自举工程文档中。接续开发时以当前代码和可复现的验收结果校对本页。
