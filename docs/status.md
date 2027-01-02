# XTS 项目状态

更新于 2027-01-02。XTS 是面向系统编程的静态 TypeScript 方言。自举宿主包括 macOS arm64 和 Windows x64。两个宿主都可以从固定 Rust seed 离线恢复，也可以从同平台已验证的 stage2 自编。正式发布流程仍待切换。

[Windows x64 v121 候选包](../bootstrap/README.md#windows-v121) 支持[原生函数直接返回字符串](spec.md#原生字符串返回)、[只读原生指针与不透明地址](spec.md#只读原生指针)、[复用可变局部字符串的存储](spec.md#可变局部字符串)、[从原生导入生成 C/C++ 头文件](spec.md#原生导入头文件)、[复合赋值、条件表达式、十六进制和二进制整数](spec.md#复合赋值条件表达式和整数进制)、静态多行字符串、[分模块 EXE 复用和外部 C 对象缓存](packages.md#xframe-和原生链接)、[整数和字符串 `switch`](spec.md#整数和字符串-switch)、[同步原生字符串借用](spec.md#原生字符串参数借用)、[记录数组、只读表、模块常量和长度推导](spec.md#模块常量与定长数组)、[字符串按内容比较](spec.md#22-数值和字符串)，原生导入的符号与签名在类型检查阶段验证。继续支持[本地依赖包](packages.md)和[跨模块构造优化](graphics.md#跨模块构造成本)。已验证 stage2 与 stage3 产物一致、诊断及格式化、原生 `.exe`、`.obj`、`.dll` 和 C 头文件导出。文件、进程、时钟、异步任务、TCP、UDP 和 HTTP 的本机示例由 [Windows 验收脚本](../bootstrap/verify_windows.py)覆盖。下文的 Darwin 缓存、POSIX 接口和 macOS 验收记录仍限于原宿主。

devbox-k3s 的 Linux x86_64 验证以 v95-r1 为引导输入。Linux 自编两代产物一致，通过常驻检查、格式化、无动态分配样例、ELF 共享库、单工作线程 TCP 读等待和 HTTP 服务回环。当前使用整程序构建。 [Linux 构建与验收](../bootstrap/linux/README.md)

继续开发时，从本页确认已验收能力和待办。后续优先级与各阶段验收见[项目路线图](roadmap.md)。语言语义与目标以[技术规格](spec.md)为准，引导和发布条件见[自举 ADR](adr/0001-self-hosting.md)，运行命令和测量记录见[自举工程](../bootstrap/README.md)。

## 源码和语言特性

| 能力 | 当前行为 | 实现或用例 |
| --- | --- | --- |
| 文件与模块 | 实现和原生声明统一用 `.xts`。省略扩展名时依次查找 `foo.xts` 与 `foo/index.xts`。相对模块支持具名和命名空间导入，可通过 `alias.Type` 引用导出类型。包含类型导入在内的模块环在加载时报错，模块内函数可递归。 | [加载器](../compiler/loader.xts) · [模块验收](../bootstrap/verify_loader.py) |
| 源码模式 | 原生实现使用 `fn` 和 `declare fn`。自举驱动接受 `--source=ts`，由 PATH 中的 `ts2xts` 转换支持范围内的 TypeScript，再用同一份驱动检查、构建或运行。 | [入口说明](spec.md#31-命令行) · [装机验收](../target/self-host/work-1-v33-source-fn-installed.json) |
| TypeScript 适配 | `ts2xts convert/build/run` 支持项目配置、模块绑定、泛型函数、闭包、数组、普通类及顶层定长基本类型重载的直接调用。普通类支持实例字段、构造器、`this` 方法和共享引用。固定 15 项语料有 13 项原生输出与 Node 一致，后续覆盖 async/await 和只有 JS 实现及声明文件的包。锁定版本的 RxJS 内部 TS 函数通过，balanced-match 公共 JS 入口报 `unsupported_import`。仍待实现对象字面量的共享写入、运行中回收和多项目 references。 | [语义与边界](../tools/typescript/README.md) · [普通类示例](../examples/typescript-compatibility/convert/classes.ts) · [普通类及全局安装验收](../target/self-host/work-1-classes-acceptance/acceptance.json) · [重载验收](../target/self-host/work-1-overloads-final/acceptance.json) · [此前模块验收](../target/self-host/work-1-typescript-modules-acceptance.json) |
| 函数和控制流 | 支持 `const`、`let`、赋值、`if`（花括号块前可省略圆括号）、判别联合穷尽 `switch`、`while`、`for`、无标签的 `break` 和 `continue`、`return`、`++` 和 `--`。Windows v117 还支持[复合赋值和条件表达式](spec.md#复合赋值条件表达式和整数进制)，并沿用 v116 的[整数和字符串分派](spec.md#整数和字符串-switch)。判别联合的选择器限于不可变联合局部或参数的判别字段，case 标签为与判别字段匹配的字符串或布尔字面量，每个 case 体必须是块且没有 fallthrough，case 块不能以 `break` 退出 switch。无 `default` 时覆盖全部变体，`default` 最多一个且位于最后。各 case 按标签收窄 payload，所有分支退出时 switch 也保证退出。稳定诊断覆盖 79–84 和 122，未知标签使用 `unknown_union_tag`。函数参数和返回类型显式声明。 | [switch 示例](../examples/switch.xts) · [switch 验收](../bootstrap/verify_switch.py) |
| 推导和重载 | 从初始化表达式推导局部类型，无固定宽度上下文的数值字面量推导为 `number`。函数按参数匹配选重载，精确类型优先，歧义报错。 | [推导示例](../examples/inference.xts) · [类型检查验收](../bootstrap/verify_typecheck.py) |
| 原生静态泛型 | 具名记录与判别联合支持显式类型实参，按声明和具体实参单态化。同步具名函数支持在直接调用中显式实例化与推导，HTTP 用例检查解码与校验的类型衔接。`strings.parseInt` 返回 `Result<i32, u8>`，可用 `if const result = parseInt(text); result.ok { ... } else { ... }` 建立局部结果绑定并在两个分支收窄。 | [规格](spec.md#原生静态泛型与返回值) · [分支示例](../examples/if-initializer.xts) · [泛型回归](../bootstrap/verify_generics.py) |
| 字段简写与借用记录 | `{ head, body }` 用同名变量初始化字段。具名记录的 `readonly Slice<T>` 字段可随同步 XTS 参数传递，记录的生命期受调用约束。 | [示例](../examples/borrowed-request.xts) · [验证](../bootstrap/verify_borrowed_records.py) |
| 原生动态对象 | `v_object` 支持共享引用、嵌套对象、点号和字符串下标读写。读取得到 `v_value`，提取具体类型时检查标签。`Object.hasOwn` 区分缺失与显式 `undefined`。运行库按需链接。 | [示例](../examples/v-object.xts) · [规格](spec.md#216-原生动态对象) · [验证](../bootstrap/verify_v_object.py) |
| 原生函数值 | 支持函数值传参、返回和跨 XTS 模块间接调用。函数类型可写为 `(value: i32) => i32` 或具名别名。具名记录的只读函数字段可由闭包初始化，并通过成员调用。 | [回调记录示例](../examples/callable-records.xts) · [函数值规格](spec.md#29-原生函数值) · [专项验收](../bootstrap/verify_callable_records.py) |
| 原生闭包 | 箭头可读写外层共享绑定并由函数返回。工厂各次调用和每次执行局部声明的存储独立。局部调用和已证明只借用回调的直接同步调用可用栈环境。共享变量是否放到栈上取决于全部相关闭包和取地址操作。 | [局部闭包](../examples/local-closure.xts) · [逃逸闭包](../examples/closures.xts) · [专项](../bootstrap/verify_local_closure.py) · [函数值规格](spec.md#29-原生函数值) |
| 类型和组合 | `type` 声明按值复制的记录，以及字符串或布尔标签的判别联合，嵌套记录用字面量初始化。记录、联合和接口字段可标记 `readonly`。纯字段 `interface` 支持多个 `extends` 基接口，以声明顺序投影字段。接口仍能声明和继承方法签名，记录只能提供字段。判别联合支持不可变绑定收窄与穷尽 switch。标准库二态结果用 `.ok` 收窄，可写 `if result.ok { ... }`。原生 `class` 支持字符串、数值与布尔字段、构造器和直接实例方法。v22 支持类内联多层具名记录，叶子可为数值或布尔类型。读取坐标为值副本，对实例别名写入会更新同一玩家。分开构造的实例可独立修改，别名和函数返回值保留共享写入。 | [类内联坐标](../examples/player-position.xts) · [类字符串字段](../examples/Player.xts) · [组合设计](adr/0004-composition.md) · [引用类](../examples/Counter.xts) · [记录组合](../examples/composition.xts) · [接口验收](../bootstrap/verify_interface.py) · [switch 验收](../bootstrap/verify_switch.py) |
| 空值和可选参数 | `T \| null` 接受显式空值。尾部 `value?: T` 省略时取 `null`。在非空分支可直接使用局部变量；`v!` 在空值处报告文件和行。可空标量传给 `std.println` 会打印其值或一行 `null`。 | [可选参数](../examples/nullable.xts) · [断言与打印](../examples/non-null.xts) · [可空类型专项](../bootstrap/verify_nullable.py) |
| 标准库入口 | 默认可用 `std.println`、`std.json.parse` 等。支持 `import { collect, json, res, strings } from "std"`。v108 的 16 个模块名全小写，函数和字段用小驼峰，类型用大驼峰。 | [规则与兼容范围](spec.md#标准库入口与大小写) · [示例](../examples/standard-library.xts) · [注册表扩展测试](../bootstrap/verify_standard_registry.py) |
| 跨函数字符串 | 同步具名函数返回的临时模板、拼接和数字文本可直接写入调用方的局部存储。支持 XTS 跨模块调用及同步函数值转发。可能逃逸的结果保持原寿命。 | [设计](adr/0009-static-ownership-and-string-returns.md) · [示例](../examples/string-return.xts) · [验收](../bootstrap/verify_string_return.py) |
| 字符串参数借用 | 逐形参判断同步长度读取和不可变别名转发，允许跨模块调用和已实例化泛型。保留行为不明的值沿用原寿命。 | [示例](../examples/string-borrow.xts) · [专项](../bootstrap/verify_string_borrow.py) |
| 回调效果推导 | 要求 `nogc` 时验证具体实现和不可变别名。常驻检查可复用标量函数摘要，依赖变化后重新验证传递效果。 | [规则](spec.md#nogc-函数与回调契约) · [示例](../examples/nogc-inference.xts) · [专项](../bootstrap/verify_nogc_inference.py) |
| 无追踪 GC 检查 | `--no-gc` 从 `main` 沿调用链检查。通过后省去追踪回收器，仍可有确定性释放的动态分配。 | [约束](spec.md#无追踪-gc-检查) · [示例](../examples/no-gc.xts) · [专项](../bootstrap/verify_no_gc.py) |
| 无动态分配检查 | `--no-alloc` 严格拒绝可达的条件、动态和未知分配。已登记的无分配原生调用可通过，通过后省去追踪回收器。 | [约束](spec.md#无动态分配检查) · [示例](../examples/no-alloc.xts) · [专项](../bootstrap/verify_no_alloc.py) |
| 有界内联证明 | `--no-alloc` 对不超过 64 码元的局部字符串和不超 128 字节的 Buffer 证明内联路径。裁剪输入上限为 64 个 UTF-16 码元，解码输入上限为 64 字节。未知长度、逃逸和超限仍拒绝。 | [规则](spec.md#有界内联证明) · [示例](../examples/no-alloc-bounded.xts) · [专项](../bootstrap/verify_no_alloc.py) |
| 同步回调返回值 | 函数值可将新构造的文本写入调用方存储。通过唯一的包装路径，普通记录之间可以按不同的字段顺序转发。缓存、捕获和写入外部的值保留原寿命。 | [规格](spec.md#同步回调返回值) · [示例](../examples/callback-return.xts) · [专项](../bootstrap/verify_callback_return.py) |
| 记录与联合的返回字段 | 同步具名函数直接返回记录字面量时，字符串、Buffer 的生命周期可以逐字段分析。已支持单态化泛型、不逃逸的局部别名和 `Result<T, E>` 分支。 | [规格](spec.md#记录和判别联合的返回字段) · [示例](../examples/record-return.xts) · [验收](../bootstrap/verify_record_return.py) |
| 跨函数 Buffer | 对已证明不会被保留的同步具名函数参数，编译器允许按参数借用。构造、切片和拼接结果可直接写入调用方存储，最多 128 字节内联。不可变别名可跨挂起保留，无法证明时沿用原寿命。 | [设计](adr/0009-static-ownership-and-string-returns.md#v85-跨函数-buffer-借用与返回) · [示例](../examples/buffer-return.xts) · [验收](../bootstrap/verify_buffer_return.py) |
| 局部存储 | 文件 `read` 和 `readAll` 生成的非逃逸缓冲区由协程帧持有，挂起期间保持有效。同步函数中的局部 Map 和 Set 可通过不可变别名使用，由原绑定统一释放。 | [设计](adr/0009-static-ownership-and-string-returns.md#v84-文件缓冲区与局部集合) · [文件](../examples/file.xts) · [集合](../examples/scoped-collections.xts) · [验收](../bootstrap/verify_scoped_storage.py) |
| 静态分配说明 | `--explain-alloc` 显示存储、分配条件、释放规则和可定位的未证明引用。可选 `--json`。VS Code 可执行 `XTS: Explain Allocations`。 | [示例](../examples/explain-alloc.xts) · [协议](spec.md#静态分配说明) |
| 运行时统计 | `prof.memory()` 读取进程 RSS 和本线程托管堆，`prof.gc()` 读取回收与停顿，`prof.resources()` 查询当前入口句柄。`--metrics` 在程序正常返回时向 stderr 写一行 JSON。 | [字段口径](spec.md#运行时统计-prof) · [示例](../examples/prof.xts) · [统计专项](../bootstrap/verify_prof.py) |
| 原生 Map | 使用 `collect.Map`、`std.collect.Map` 或从 `"collect"` 具名导入。五种键和八种值可组成 40 个具体 Map 类型，`get` 缺键时返回 `null`。字符串键按 UTF-16 内容匹配，赋值和传参共享同一实例。能证明局部使用的实例可在退出作用域时释放桶和键。`forEach` 按插入顺序传入值和键。 | [多类型示例](../examples/typed-map.xts) · [标准库实现](../stdlib/collect.xts) · [集合专项](../bootstrap/verify_collect.py) |
| 原生 Set | 使用 `collect.Set`、`std.collect.Set` 或从 `"collect"` 具名导入，支持 Map 的五种键类型。重复加入只保留一个元素。`forEach` 按插入顺序访问元素，遍历期间增删会在回调返回时报错。引用别名共享修改，字符串按 UTF-16 内容比较。编译器可提前释放能证明局部使用的字符串和整数 Set。无字节集合遍历时，[`Set<u8>`](../examples/byte-set.xts) 使用内联成员位图。 | [示例](../examples/set.xts) · [集合专项](../bootstrap/verify_collect.py) |
| 条件编译 | v106 提供模块和语句级 `when`，支持 `target`、`build` 和 `feature`，未选中导入不加载。 | [语法](spec.md#when-条件编译) · [示例](../examples/when.xts) |
| 图形数学 | v107 增加 binary32 `f32` 和 `math` 模块，支持向量、矩阵、仿射变换、相机与投影。 | [约定](graphics.md#在-cpu-上变换坐标) · [示例](../examples/graphics-math.xts) |
| 原生窗口 | v108 在 Windows x64 提供 `window`、非阻塞轮询与限时等待、键鼠帧状态及事件队列。其他宿主暂未提供窗口后端。 | [用法](graphics.md#驱动窗口和输入) · [示例](../examples/window.xts) |
| 游戏 CPU 基准 | v108.1 在 Windows 上用相同输入实测 XTS、C++、Godot GDScript 和 C#。 | [两次测量与限制](performance-v108-1.md) |
| 本地包管理 | `add`、`remove`、`deps`、`lock`、`--locked`。支持公共子入口、精确版本、传递依赖、包边界和按目标模块链接。外部应用可以直接导入 XFrame。 | [使用方法](packages.md) · [示例](../examples/packages/demo/main.xts) · [专项](../bootstrap/verify_packages.py) |
| 跨模块记录构造 | 分模块 Release 可以内联简单的纯数值和布尔记录构造。调试模式和取函数地址保留原符号。XFrame 填充 16,384 个实例时，两轮构造写法的中位数分别缩短 35.0% 和 46.6%。 | [实测](graphics.md#跨模块构造成本) · [专项](../bootstrap/verify_constructors.py) |
| D3D11 示例 | v109 通过独立 C 桥在硬件和 WARP 上渲染三角形，已验证缩放、暂停和最小化恢复。独立的 XFrame 仓库已验证资源复用、逐个绘制、CPU 合批和 GPU 实例化。 | [首帧](graphics.md#d3d11-首帧) · [像素验收](../bootstrap/results/2027-01-01-windows-x64-v109-d3d11.json) · [XFrame 资源](graphics.md#xframe-图形资源) · [批量绘制](graphics.md#xframe-批量绘制) |
| 数值与字符串 | 支持 binary32 `f32`、binary64 `number`、`u8`、`u32`、`i32`、`usize`、`boolean` 和 UTF-16 `string`。`as f32` 按单精度舍入。其他转换遵守原有检查。`u8`、`u32`、`i32` 可无损转为 `number`，`usize` 仅在不超过 `2^53` 时转为 `number`；整数之间检查符号与范围，`number` 转整数检查有限、整数及目标范围。整数支持位运算与移位，移位量越界时触发 trap。基本类型支持 `.toString()`、字符串 `+` 和模板插值，表达式按源码顺序求值。 | [位运算示例](../examples/bitwise.xts) · [标量生成](../compiler/c_scalar.xts) · [C 生成验收](../bootstrap/verify_codegen.py) |
| JSON | 原生 `json.stringify` 支持类、记录、标量容器和[字符串键 Map](../examples/map-json.xts)。`parse` 返回判别联合，容器按需访问。 | [JSON 规格](spec.md#25-json-标准模块) · [OC 示例](../examples/json.xts) · [JSON 专项](../bootstrap/verify_json.py) |
| TCP | `net` 在 macOS arm64 和 Windows x64 提供同步 IPv4 和 IPv6 TCP。支持监听、连接、接受连接、按字节数读写、EOF 和关闭。句柄由同一运行库实例的当前线程入口持有，入口正常返回时清理仍打开的套接字。 | [IPv6 回环](../examples/net-ipv6-loopback.xts) · [IPv4 回环](../examples/net-loopback.xts) · [接口规格](spec.md#28-原生-tcp-标准模块) |
| UDP | `net` 在 macOS arm64 和 Windows x64 提供同步 IPv4 和 IPv6 UDP。支持绑定、发送和单条接收，返回来源、已写入字节数及截断状态。空报文和零接收容量仍有明确的报文边界。IPv6 来源地址按值返回，可直接用于回包。 | [IPv6 回环](../examples/net-udp-ipv6-loopback.xts) · [IPv4 回环](../examples/net-udp-loopback.xts) · [接口规格](spec.md#210-原生-udp-数据报) |
| 原生异步 | macOS arm64 和 Windows x64 可执行程序支持具名异步函数、跨 XTS 模块调用、布尔和数值传参与返回、直接 `await os.sleep(ms)`。`await` 支持函数体最外层的语句、绑定初始化和返回。事件循环使用单线程无栈协程。两种构建模式共用异步运行库。 | [示例](../examples/async-functions.xts) · [规格](spec.md#211-原生异步入口与定时器) · [专项](../bootstrap/verify_async.py) |
| 并行任务 | `task.spawn` 将具名同步或异步函数提交给 pthread 池，在原事件循环中 `await` 标量结果。异步工作任务等待定时器时归还线程，macOS v80 也支持等待 TCP 和文件传输，完成后可换线程恢复同一帧。最后一次等待后可释放调用方句柄，调度器也完成通知后回收帧。分阶段使用的同型字节数组可复用帧字段，入口退出前收尾未等待的任务。 | [同步示例](../examples/task-spawn.xts) · [异步示例](../examples/task-async.xts) · [专项](../bootstrap/verify_task_spawn.py) |
| 异步 TCP 主动连接 | 两端自举驱动支持 `await net.connectAsync(endpoint)` 和带 `u32` 毫秒超时的形式，覆盖 IPv4 和 IPv6。成功后由调用方关闭流。 | [回环示例](../examples/net-async-connect.xts) · [规格](spec.md#212-异步-tcp-收发) · [专项](../bootstrap/verify_async_connect.py) |
| 异步 TCP | 已建立的 IPv4/IPv6 TCP 流支持 `await net.readAsync` 和 `await net.writeAsync`，以本地固定字节数组为缓冲区。读写均可设截止时间，TCP 就绪和定时器共用单线程事件循环。 | [回环示例](../examples/net-async-loopback.xts) · [规格](spec.md#212-异步-tcp-收发) · [专项](../bootstrap/verify_async_tcp.py) |
| 异步 TCP 服务端 | 支持 `await net.acceptAsync`、分支和循环体内的 `await`、带截止时间的读取，以及 `os.workers` 的固定连接处理容量。 | [多客户端示例](../examples/net-async-server.xts) · [规格](spec.md#213-异步-tcp-服务端) · [专项](../bootstrap/verify_async_server.py) |
| HTTP | 官方 `http` 提供方法与路径注册、单段路径参数、UTF-8 正文和文本或 JSON 响应。同步处理函数可接收 `req: Request<Slice<u8>>`。应用可把已验证的正文传给接收 `Request<Body>` 的函数。路由处理 `HEAD`、`404` 和带 `Allow` 的 `405`。底层 HTTP/1.1 服务端支持持久连接、最多 16 KiB 的固定长度或分块正文和读写截止。`await http.fetch` 异步执行 HTTP 或 HTTPS GET，返回状态与最多 1 MiB 的 UTF-8 正文。 | [应用路由](spec.md#http-应用路由) · [路由示例](../examples/http-router-server.xts) · [键值服务](../examples/http-kv-server.xts) · [客户端示例](../examples/http-fetch-async.xts) |
| 流式 HTTP 请求体 | [`serveStream`](spec.md#流式-http-请求体) 按解码字节限额接收定长和 chunked 请求。每次同步借用最多 512 字节，可暂停或提前响应。响应上限仍为 16 KiB。[上传示例](../examples/http-stream-server.xts) |
| HTTP 字段 | `headerView`、`queryView` 和 `paramView` 同步借用原始字节，后两者保留转义。整数可用 `headerInt`、`queryInt` 和 `paramInt` 直接解析为 `Result<i32, u8>`。 | [字段规范](spec.md#http-字段借用和请求区) · [整数示例](../examples/http-numbers.xts) |
| 文本工具 | `strings` 提供查找、裁剪、切片和严格十进制 `parseInt`。字符串位置按 UTF-16 码元计数。`decodeUtf8` 接收整段字节切片或指定字节范围，成功时返回可独立持有的字符串。 | [示例](../examples/strings.xts) · [接口](../stdlib/strings.xts) · [验收](../bootstrap/verify_strings.py) |
| 通用标准库 | `std` 提供 `print`、`println`、取整、幂、对数、三角函数、欧氏距离和浮点余数。`abs` 有 `number` 和 `i32` 重载，`i32` 最小值触发溢出 trap。 | [标准库](../stdlib/std.xts) · [数学示例](../examples/math.xts) · [数学验收](../bootstrap/verify_std.py) |
| 时间 | `time` 提供 Unix 毫秒、单调纳秒、Gregorian UTC 正向与反向换算、ISO 和可读格式化。`DateTime.year` 覆盖完整 `usize` 秒输入范围，纪元前墙钟触发溢出 trap，UTC 日历计算独立于宿主时区。 | [时间模块](../stdlib/time.xts) · [时间示例](../examples/time.xts) · [时间验收](../bootstrap/verify_time.py) |
| 操作系统 | `os.sleepMillis` 阻塞当前线程，macOS 在 `EINTR` 后等待剩余时长，Windows 使用系统休眠接口，`await os.sleep` 通过事件循环挂起协程。`os` 提供子进程启动和 stdout 捕获。 | [系统模块](../stdlib/os.xts) · [进程验收](../bootstrap/verify_process.py) |
| 文件流 | v81 通过文件方法和流工厂读写。局部文件在离开作用域时释放。暂存写入显式提交，`rw` 原地更新。计算任务可等待已打开的文件和 TCP 流。Windows v104 两代编译器均已通过原生验证。 | [接口](spec.md#文件流) · [文件方法](../examples/file.xts) · [同步复制](../examples/fs-stream.xts) · [异步复制](../examples/task-io.xts) · [TCP 回环](../examples/task-tcp.xts) |
| 二进制文件 | `fs.readBytes` 返回独立的 `bytes.Buffer`，`fs.writeBytes` 写出实际字节。默认读取上限 16 MiB，超限返回 14。 | [接口](spec.md#二进制文件) · [复制示例](../examples/windows/copy-bytes.xts) · [验收](../bootstrap/verify_fs_bytes.py) |
| 字节缓冲区与文本文件 | `bytes.Buffer` 支持复制、UTF-8 编解码、按字节读取、切片和拼接。`fs.readText` 默认上限 16 MiB，`fs.writeText` 使用临时文件原子替换，保留 BOM 和换行。 | [接口](spec.md#字节缓冲区与文本文件) · [示例](../examples/bytes.xts) · [文件验收](../bootstrap/verify_fs_text.py) |
| 路径与进程信息 | `path` 提供 `join`、`normalize`、`dirname`、`basename`、`extname` 和 `isAbsolute`。两个平台的 `os` 提供 `argCount`、`arg`、`env`、`cwd`、`platform`。空参数和空环境变量均保留为空串。 | [规格](spec.md#路径与进程信息) · [配置路径](../examples/windows/config-path.xts) · [路径验收](../bootstrap/verify_path.py) · [进程信息验收](../bootstrap/verify_os_context.py) |
| 文件系统 | `fs` 提供同步文件读写、大小查询、目录枚举、创建、移除和重命名。两端的 `fileSize`、`makeDirectory`、`removeFile`、`removeDirectory`、`renamePath`、`listDirectory` 均接受字符串或 UTF-8 字节切片路径。`listDirectory(path)` 直接返回带文件名集合的结果。`stat(path: string)` 查询类型、普通文件大小与修改时间，末段链接不跟随。覆盖写使用同一文件系统上的临时文件原子替换。 | [macOS 文件模块](../stdlib/fs.xts) · [Windows 文件模块](../bootstrap/windows/stdlib/fs.xts) · [文件验收](../bootstrap/verify_io.py) · [macOS 目录验收](../bootstrap/verify_fs.py) · [目录枚举验收](../bootstrap/verify_fs_directory.py) · [元数据验收](../bootstrap/verify_fs_stat.py) |
| 数组、切片与安全检查 | 固定数组和只读 `Slice<T>` 支持纯值记录及可空项。模块常量可保存只读表。`MutSlice<T>` 保留标量元素限制。下标带边界检查，可写切片使用词法重借用，C ABI 入口检查非空、长度和对齐。 | [记录数组](../examples/record-arrays.xts) · [切片示例](../examples/codegen.xts) · [ABI 验收](../bootstrap/verify_abi.py) |
| 底层操作和 FFI | `unsafe` 内可使用 `Ptr<T>`、显式指针转换、地址偏移、volatile 读写与原生调用。内联汇编目前只支持空模板和 `nop` 变体。`declare fn` 可用 `from "symbol"` 指定链接符号。 | [底层示例](../examples/unsafe.xts) · [FFI 示例](../examples/ffi.xts) |
| 编辑器 | VS Code 扩展识别 `.xts`，支持着色、代码片段、保存检查和 lint、推导提示、`std.`、`json.` 等命名空间补全、`res.Result` 和 `collect.Map` 的补全与定义跳转、`this` 起始的具名记录链、局部类实例及其别名的成员补全、文档格式化及运行命令。扩展把自己注册为 `static-ts` 的默认 formatter，Format Document、保存格式化和 macOS 的 Option+Shift+F 会直接使用 `xtsc fmt --stdin`。标题栏提供 Format 和 Lint 按钮。未配置编译器路径时，默认使用 PATH 中的 `xtsc`，缺失时依次查找工作区 release 和 debug。类方法和构造器的 `this.` 补全显示当前类的字段和方法。Rust 工作区构建与两个平台的 XTS 自举驱动均可在 `xtsc check-server` 进程内处理 check 和 lint，复用模块 AST。自举驱动还可复用最近一次成功检查的完整结果，以及位置和声明稳定、只需恢复内建类型信息的普通函数结果。客户端遇到不支持的旧版或协议故障时回退到单次命令。检查和补全由编译器 JSON 接口提供，编辑期间变化的旧 check/lint 结果会被丢弃，启动或 JSON 协议失败会进入 Problems。每次检查在 `XTS` 输出通道记录实测耗时、诊断数、提示数、编译器来源和传输方式；成功或已解析 JSON 的失败检查不再倾倒完整 JSON。 | [扩展](../editors/vscode/README.md) · [检查会话 ADR](adr/0003-incremental-editor-check.md) |

## 编译和运行

`compiler/driver.xts` 加载静态模块图，完成绑定、类型检查及 C11 生成，再由 Clang 和系统链接器产出机器码。纯原生程序使用随产物按需生成的 C 运行库和系统库，直接遵循 C ABI 和宿主系统调用约定。能证明局部使用的小对象和临时字符串可在退出作用域时回收。部分同步字符串返回值可直接写入调用方存储，可能逃逸的对象和文本由最外层原生入口的线程局部分配区持有。事件循环入口在分配超过阈值时从栈、寄存器和活动协程帧出发做保守标记，回收不可达的分配，批处理编译路径保持原有分配区语义。 [XTS C 后端](../compiler/codegen.xts) · [局部存储示例](../examples/local-storage.xts) · [运行库](../src/runtime)

- `xtsc run` 构建并执行临时程序，可转发参数及退出码。macOS 输出可执行文件、`.o` 和 `.dylib`，Windows 输出 `.exe`、`.obj` 和 `.dll`，两个平台都能输出 C 源和 `.h`。`--emit=decl` 默认生成 `.d.xts`，调用方导入声明并链接对应原生产物。C 测试客户端已经验证动态库加载。 [驱动与 ABI 验收](../bootstrap/README.md#xts-驱动构建原生产物)
- `--check` 也能把内嵌标准库源文件作为根模块检查。标准库输出内建函数按 `std` 身份解析，编辑器打开 `stdlib/std.xts` 时不再产生 `writeStdout` 缺失诊断。类型被当函数调用会使用稳定的 `type_not_callable` 诊断。 [类型检查验收](../bootstrap/verify_typecheck.py)
- Rust CLI 和当前 XTS 自举驱动均提供 `xtsc fmt` 和 `xtsc lint --json`。规则覆盖两空格花括号缩进、同行二元运算符和赋值空格、空行、尾随空白、LF 行尾和文件末尾换行，并保护模板文本与块注释。格式化使用同目录临时文件替换原文件，macOS 保留原权限位。lint 使用编辑器检查协议与稳定规则代码，行级诊断复用布局行索引。文件入口沿用模块加载器的 `.xts` 和目录解析规则。 [格式规则](spec.md#31-命令行) · [验收脚本](../bootstrap/verify_format.py)
- Rust CLI 和当前 XTS 自举驱动均提供 `xtsc init [directory]`。命令在空目录创建 `main.xts`、`README.md` 和 `.gitignore`，拒绝覆盖已有文件或非空目录。 [命令行规格](spec.md#31-命令行) · [验收脚本](../bootstrap/verify_init.py)
- macOS 和 Windows 自举驱动通过 `--cache-dir` 或 `XTSC_CACHE_DIR` 启用 C/ABI 与目标文件缓存。热构建仍解析源码、预处理实际 C 输入并重新链接，链接读取当前原生依赖。`--incremental` 为可执行文件和动态库复用模块对象，按使用的函数签名和类型布局判定失效。[Windows 失效与并发专项](../bootstrap/verify_windows_cache.py) · [macOS 缓存实现](../compiler/driver_cache.xts)
- 两套后端按已绑定调用生成 `std`、`time`、`os` 和 `fs` 的函数，保留传递依赖。字符串临时分配区按实际生成的函数启用。全图类型检查与用户模块的原生导出均参与构建。 [标准库裁剪与体积对照](../bootstrap/README.md#内置-std-函数裁剪)

## 当前自举包和复现

Windows x64 本地候选包为 **`dist/xtsc-windows-x64-v121.zip`**。解压后使用 `stage2/xtsc.exe`。固定 seed 和 v120 的 stage2 分别从 234 项构建输入引导，源码摘要以 `f5897306ade8` 开头。四份编译器的 SHA-256 均以 `6d124d35bd09` 开头，生成的 C、头文件和正反例诊断一致。整程序与分模块各构建 97 个示例并核对 53 个运行输出，全部分模块 PE 通过无缓存、冷缓存、热缓存逐字节对照。解压到带中文和空格的目录后，仅使用系统 PATH 和随包的编译工具链，验证锁定包、只读指针、可变文本、原生借用和原生结果复制。[复现步骤](../bootstrap/README.md#windows-v121) · [验收记录](../bootstrap/results/2027-01-02-windows-x64-v121.json)

**v121 原生字符串返回。** [示例](../examples/native-return/main.xts)用 `copy string` 声明原生返回值。XTS 复制宿主视图，短期使用且不超过 64 个 UTF-16 码元的结果可以直接放在局部槽中。[专项](../bootstrap/verify_native_return.py)覆盖两次调用复用同一地址、空串、内嵌零、65 码元、提前返回、闭包跨挂起和回收。XMediaBar 0.1.16-beta 和 XFrame 0.2.2-dev 的[隔离迁移](reviews/xmediabar-language/README.md#v121-开发观察)通过原生 DLL、交互和截图对照。

**v120 只读原生指针。** [像素示例](../examples/readonly-pointer.xts)演示 `ReadonlyPtr<u8>` 如何观察原持有者更新。`Ptr<void>` 和 `ReadonlyPtr<void>` 可以传递不透明地址。C11、C++20 和 DLL 验收覆盖逐层限定、偏移、签名冲突和改动后的缓存。像素循环只改参数限定时，整程序和分模块各自得到相同的 EXE。XMediaBar 迁移前后，Release EXE 的机器指令段也逐字节相同。

XMediaBar 0.1.15-beta 与 XFrame 0.2.1-dev 的[隔离迁移](reviews/xmediabar-language/README.md#v120-开发观察)保留了像素和帧缓冲的原生只读限定。v119 原版、v120 原版和 v120 迁移版的整程序及分模块构建各通过 342 步隐藏交互，190 张 PNG 完全相同。两组各 12 轮的原版编译对照中，逐轮耗时变化的总体中位数为无改动 +0.59%、单函数改动 +0.04%。

**v119 可变局部字符串。** [短文本示例](../examples/mutable-text.xts)可以通过 `--no-alloc`。在不保留旧值的同步循环中，`s = s + i` 和 `s += i` 各执行 100 万次，XTS 累计堆分配从 13,777,780 B 降至 0 B。单独用原生函数逐字符检查时，两种写法的进程峰值工作集中位数从 20.22 降至 6.77 MiB。跨越 64 个 UTF-16 码元后仍可能分配。保留旧值、取地址、捕获和未知原生调用均沿用现有寿命规则。[实测限制](reviews/xmediabar-language/README.md#v119-开发观察)

XMediaBar 0.1.14-beta 和 XFrame 0.2.1-dev 在隔离副本中通过离线测试。v118 与 v119 的整程序和分模块构建各通过 299 步隐藏交互，163 张 PNG 逐字节相同。四组交互和渲染的 XTS 累计堆分配均为 0 B。图形使用 WARP，未计入原生宿主或驱动分配。分模块 Release 程序增加 2,560 字节，两组各 12 轮的增量构建计时方向相反。

**v118 原生导入头。** `--emit=import-header` 按链接名生成宿主原型，`--import-prefix` 可只选应用自身的接口。冲突统一由检查阶段诊断，报告两处声明。XMediaBar 0.1.13-beta 和 0.1.14-beta 各有 20 个应用导入、10 处借用参数。两份[隔离副本](reviews/xmediabar-language/README.md#v118-开发观察)用 MSVC 编译并运行，分别通过 162 和 163 张 PNG 的逐字节对照。原生托管字符串返回仍需定义所有权，现有调用使用 `Ptr<string>` 写回视图。

**v117 表达式与静态文本。** 新增 10 种复合赋值、右结合条件表达式、十六进制和二进制整数字面量。无插值的反引号文本可直接作为跨模块常量。两代均通过[表达式回归](../bootstrap/verify_expressions.py)，包括目标只读取一次、分支收窄、重载、短路、溢出、泛型闭合、格式化、文本寿命和等长修改。1 万次短文本分支结果的累计 XTS 堆分配为 0 B。当时可变字符串 `+=` 和普通重赋值都有额外分配，v119 已优化其中的同步局部写入。[实验与限制](reviews/xmediabar-language/README.md#v117-开发观察)

XMediaBar 0.1.13-beta 与 XFrame 0.2.1-dev 在临时副本中验证了 31 处赋值改写、两处布局选择及默认着色器常量。迁移前后 1,048,576 组布局计算的 8 个字段相同，299 步隐藏窗口交互和 162 张渲染图通过。两种构建模式的 XTS 堆分配均为 0 B。图形后端使用 WARP。固定原源码的 12 轮配对构建中，v117 无改动和修改单函数的中位数为 592 和 971 毫秒，与 v116.2-r1 相近。

**v116.2 分模块 EXE 复用。** 固定工具链下，驱动核对编译器、链接参数、对象和库的内容，命中时跳过 LLD。r1 在发布锁内按字节比较目标，保留未变化的 EXE，仍修复缺失或损坏的文件及配套头文件。无法追踪间接输入时实际链接。头文件变化和动态宏仍由每轮预处理捕获。

XMediaBar 0.1.12-dev 与 v116.1 配对测量 12 轮，r1 无改动构建中位数为 524 毫秒，单函数修改为 891 毫秒。0.1.12-dev 和 0.1.13-beta 都通过离线测试。每个版本在整程序和分模块模式下各通过 299 步隐藏交互，两种模式的 PNG 分别有 158 张、162 张逐字节相同。交互和渲染期间的 XTS 堆累计分配均为 0 B。图形验证使用 WARP 软件适配器，未测硬件 GPU，内存计数不含原生宿主和驱动。

**v116.1 外部 C 依赖缓存。** 命令行和包内 C 输入按实际预处理结果复用原生对象，保留外部库重新链接。Windows 回归覆盖 94 个示例的无缓存、冷缓存和热缓存产物一致性及 50 个运行输出。两版编译器的 XMediaBar 计时使用相同的源码和固定的链接输入，另用 XFrame 0.2.1-dev 复验已迁移的应用。

**v116 整数和字符串分派。** [普通值示例](../examples/value-switch.xts)演示模块常量与函数选择器。判别联合继续检查收窄和穷尽性。两代均验证了循环跳转、异步恢复、未匹配路径、跨包标签改值和重复诊断。短字符串分派的 1 万次循环累计分配为 0 B。65 个 UTF-16 码元的临时文本每次分配 130 B，1,000 次后存活量为 0 B。

[分派基准](../bench/value_switch.py)使用 XMediaBar 0.1.11-dev 的 29 个场景名、51 个不同动作键。每轮遍历所有键并加两个未命中输入，计时前逐项核对结果。每种写法预热 4 次，轮换进程次序测量 31 次。下表为中位数和 p95，单位为毫秒。独立的 `--metrics` 构建均为 0 B XTS 堆分配。

| 负载 | 写法 | 整程序中位数 / p95 | 分模块中位数 / p95 |
| --- | --- | ---: | ---: |
| 124 万次场景名称查询 | 整数 `if` | 2.540 / 3.078 | 2.504 / 3.157 |
| 同上 | 整数 `switch` | 2.516 / 3.314 | 2.530 / 3.269 |
| 106 万次动作键查询 | 长度与前缀辅助函数 | 8.081 / 13.666 | 17.149 / 36.622 |
| 同上 | `if` 与 `==` | 4.424 / 9.208 | 4.599 / 8.186 |
| 同上 | 字符串 `switch` | 2.774 / 4.268 | 3.012 / 4.684 |

整数查询的中位数相差约 1%。字符串分派先按长度分组，对等长候选做定长内容比较。动作基准只返回编号，不包含真实命令、绘制或输入延迟。另将 v115 和 v116 交替运行 `--check --json`，预热 4 轮后测量 20 轮。编译器入口的中位数分别为 991.4 和 972.0 ms，XMediaBar 入口为 213.0 和 205.6 ms。

[临时副本](../bootstrap/verify_value_routes.py)迁移场景名称、绘制选择和 25 个独立动作键。另 26 个键的共享分支沿用组合条件，并用 `==` 替代辅助函数。两份源码共从 10,552 B 降至 9,979 B。使用测试替身比较 31 个场景输入和 954 组动作输入的记录，两代编译器在两种模式下均与原实现一致。用真实原生库链接后，整程序从 633,856 B 变为 633,344 B，分模块从 650,752 B 变为 647,680 B。原应用未启动，两个外部仓库均未改动。

[68 项语言评审](reviews/xmediabar-language/README.md)中，44 项运行通过，7 项生成 C，17 项在检查阶段拒绝，构建阶段失败 0 项。相对 v115 新通过 `switch-i32`、`switch-string` 和 `switch-expression`。

**v115 原生字符串借用。** [同一份 C 读取函数](../examples/native-borrow/reader.c)经同步 XTS 包装读取 `i.toString() + "%"`。标记 `borrow` 后，1 万和 100 万次调用的 XTS 累计分配及返回时存活量分别由 97,780 B 和 13,777,780 B 降到 0 B。另一份 C 校验逐次核对内容。64 和 65 个 UTF-16 码元同时传入时，前者内联，后者在每次读取期间占 130 B，2,000 次循环结束后活跃文本和容量都为 0 B。

**Release 计时。** [脚本](../bench/native_borrow.py)为每组预热 4 次，再轮换启动 41 个进程，单独计量循环耗时。100 万次读取的整程序中位数从 12.17 ms 降至 9.50 ms，分模块从 12.40 ms 降至 9.42 ms。计时关闭指标采集，分配量另测。

同一份 XMediaBar 源码在 v114 和 v115 上交替执行 `--check --json`。先测 20 组，再单独复测 64 组，后者中位数分别为 217.09 ms 和 217.48 ms。逐对差值的中间一半在 −6.99 ms 和 8.56 ms 之间，本机未观察到稳定的检查耗时变化。

**绘制和应用对照。** [隐藏窗口测试](../bootstrap/verify_window_text.py)只在 XFrame 临时副本给 `fontFamily`、`measure`、`label` 添加借用标注。两个阶段在整程序和分模块下均验证了 128 个标签、64 个缓存项及一致的画布像素校验值，XTS 累计分配从 1,260 B 降至 0 B。原生布局、字体缓存和显卡内存未计入。

XMediaBar 29 个源文件保持原样。依赖副本改动三处声明后，静态报告识别出 874 处同步字符串借用。应用原本没有 `string-join` 站点，117 处 `string-result/managed`、117 处 `library-call/unknown` 和 47 处 `native-call/unknown` 计数均未改变，两种构建模式各自的 PE 也保持一致。已检查和链接应用，未启动它或测量常驻内存和帧率。

**v114 应用对照。** XMediaBar 隔离副本将 40 个显式分支和 1 条兜底配置整理成一张表，用可空记录管理窗口与画布。核对 205 个字段、编号 19 及边界 −1、41。改动的两个文件合计增加 541 字节，去掉了重复的容量数字和句柄重建。锁定依赖的 Release 整程序从 633,856 降至 625,152 字节，分模块从 650,752 降至 643,584 字节。首次更新复用 36 个模块、重编 2 个，再次构建全部 38 个命中。原应用未修改或启动。

[独立基准](../bench/record_arrays.py)使用这 41 条配置，每种写法预热 4 次后计时 48 次。下表给出循环耗时中位数，单位为毫秒。程序校验所有结果，单独记录的 XTS 堆分配和存活量均为 0 B。

| 工作负载 | 写法 | 整程序 | 分模块 |
| --- | --- | ---: | ---: |
| 164 万次读取字符串长度和页面字段 | 分支 / 静态表 | 2.290 / 2.830 | 2.356 / 2.702 |
| 164 万次精确标题匹配 | 分支 / 静态表 | 3.276 / 3.257 | 3.580 / 3.434 |
| 180 万次更新 9 个槽位 | 两个整数数组 / 双字段记录 | 2.478 / 3.203 | 2.580 / 3.141 |
| 同上 | 可空双字段记录 / 完整可空窗口与画布 | 2.670 / 3.534 | 2.634 / 3.490 |

标题匹配两种写法耗时接近。元数据访问和槽位更新值得继续观察，完整槽位还保存画布所有者并检查两层空值。合成数据上的元数据访问则是静态表较快。结果仅覆盖各自的循环，未测原生搜索、绘制或应用帧率。分位数与合成数据见[完整记录](../bootstrap/results/2027-01-01-windows-x64-v114.json)。

此前的 [v108-r1](../bootstrap/results/2027-01-01-windows-x64-v108-r1.json) 解决了分模块构建中 `window` 与性能指标、文件系统或网络共用 Win32 声明的问题。该修订作为构造性能对照基线保留。[原版记录](../bootstrap/results/2027-01-01-windows-x64-v108.json)

此前 v116 的整程序和分模块各构建 94 个示例并核对 50 个运行输出。分模块的无缓存、冷缓存、热缓存 PE 全部逐字节一致。两代均通过整数、字符串和判别联合分派、记录数组、静态表、可空值、模块常量、原生导入、字符串比较、XTS 与原生参数借用、异步生命周期、`--no-alloc` 和 `--no-gc` 回归。Rust 117 项、Python 40 项和 Node 117 项通过，另有 2 项 macOS 专项跳过。Win32 使用隐藏测试窗口和程序投递的消息，D3D11 在硬件和 WARP 上分别核对 6 帧，XFrame 独立消费项目通过 12 次验证。v114 的两个阶段还在整程序和分模块模式下实测了[隐藏窗口槽位](../bootstrap/verify_window_slots.py)，覆盖第 5 个窗口打开失败、9 个窗口全部打开、画布休眠释放、重建重绘和逆序关闭。

Windows 当前用户的全局 `xtsc` 已更新到 v121。PATH 命令和验收版 stage2 的摘要一致，v120 目录保留。锁定包输出 `42`，原生结果示例输出 `Tab 1`、`Tab 2`，只读指针输出 `128` 和 `255`，原生借用输出 `48890`。使用全局命令无缓存检查 XMediaBar 的 34 个源码文件和 1 个测试，以及 XFrame 的 8 个源码文件、8 个测试和 3 个示例，均无诊断。28 个应用文件导入 `xframe/graphics`。真实应用头文件仍包含 20 个声明和 10 个借用参数。窗口和图像对照使用独立副本。

v121 通过 40 组原生回归、117 项 Rust 测试、41 项 Python 测试及 121 项编辑器 Node 测试，另跳过 2 项 macOS 专项。VS Code 1.151.1 的隔离配置使用 0.1.97 VSIX 和全局编译器，确认成员补全保留 `copy string`、变量推导为 `string`、分配报告使用局部槽，并验证错误类型的诊断与格式化。

v118 在 VS Code 1.151.1 的隔离配置中验证了 0.1.95 扩展。使用全局编译器检查跨模块的同名链接冲突，第二个链接名带有第一处声明的位置，修复后诊断清除。保留 v117 多行常量定义跳转、条件类型提示、复合赋值格式化和诊断去重检查。通过 119 项编辑器测试、117 项 Rust 测试和 40 项 Python 测试，另跳过 2 项 macOS 专项。

此前 v116 的编辑器验收使用 VS Code 1.151.1，在隔离工作区加载已安装的 0.1.93 扩展，验证了常量和索引后记录字段的补全、类型提示、定义跳转和改值后的诊断。另核对了 `case` 中导入常量的补全、跳转、格式化和等长依赖修改引起的重复标签诊断，以及原生借用签名、跨模块定义、格式化、`invalid_native_borrow` 诊断和借用标记变化后的分配报告。扩展的检查客户端通过全局命令检查 XMediaBar 的 29 个源文件，包含 24 个导入 `xframe/graphics` 的文件，诊断数为零。

v113 在隔离副本中将 56 个返回图标字符串的函数和 115 处调用改成常量，并让两组数组和循环共用 `ViewCount`。16 个文件合计减少 600 字节。逐项核对 56 个图标内容，原写法和新写法的独立图标测试均分配 0 B。`--locked` Release 整程序从 633,856 降至 632,320 字节，分模块从 650,752 降至 642,560 字节。未修改或启动原应用，未测量界面帧率。[v112 的动作分发对照](../bootstrap/results/2027-01-01-windows-x64-v112.json)仍可查阅。

此前 v108 验收通过 Rust 117 项、Python 39 项和 Node 109 项，Python 另有 2 项 macOS 专项跳过。VS Code 1.151.1 在临时工作区分别验证候选包和用户安装，切换 feature 后补全、提示与定义跳转符合预期。[安装记录](../work/work-19.md#windows-v106-v108)

v105 的[有界整数容器实验](adr/0005-collections.md#v105-有界整数容器实验)在 [macOS arm64](../bootstrap/results/2026-12-29-macos-arm64-v105-layouts.json) 和 [Windows x64](../bootstrap/results/2026-12-31-windows-x64-v105-layouts.json) 分别以 v104-r1、v104 生成的哈希表作对照。两端的 C 探针、14 组输入与 95 个组合的存储记账一致。`collect` 公开接口和自举基线保持不变。

Windows v104 另用自举检查报告里的 11,577 条调用记录做[反向索引实验](adr/0005-collections.md#编译器调用点反向索引)。连续声明编号下 DenseMap 比 Map 建表快 3.41 倍，专用数组在该任务的建表和链头查询中最快。直接使用字节偏移时，DenseMap 的后备存储约为 Map 的 200 倍。两代通过越界、失败注入、ASan 和 UBSan 验证。原型仅在 `bench/` 内使用。[逐轮结果](../bootstrap/results/2026-12-31-windows-x64-v105-references.json)

Windows x64 的[离线恢复包](../bootstrap/README.md#windows-离线恢复)位于 `dist/xtsc-windows-x64-recovery-v1-r2/xtsc-windows-x64-recovery-kit.zip`。默认 seed 为静态链接 C 运行库的 `seed-windows-x64-v1-r2`。在没有预编译副本的临时目录从 65 份归档源码重建 Rust seed，完整 EXE 摘要与六份基准输出均一致。以固定 seed、incremental-r3 的 stage2 和恢复出的 stage2 分别引导，六份 stage2、stage3 编译器及其 C、头文件和诊断一致。三次引导的 PATH 仅含 Windows 系统目录。本次在同一台 Windows x64 机器上验收，独立宿主与 CI 待验证。[对照记录](../bootstrap/results/2026-12-12-windows-x64-recovery.json)

Windows x64 之前的 **`dist/xtsc-windows-x64-v104.zip`** 已验收，解压后使用 `stage2/xtsc.exe`。固定 seed 与 fs-directory 版 stage2 的 196 项源码输入一致，四份编译器摘要均以 `1256cf00ffe5` 开头。整程序和分模块各构建 87 个示例、核对 44 个输出。分模块的禁用缓存、冷缓存和热缓存 PE 全部逐字节一致。仓库外中文与空格路径下，两代均可用包内工具链运行字节位图、`nogc` 推导和 TCP 任务示例。[复现命令](../bootstrap/README.md#windows-标准库入口和命名) · [验收与摘要](../bootstrap/results/2026-12-31-windows-x64-v104.json)

Windows v104 本机通过文件流、目录联接、工作池 I/O、HTTP 字段借用、流式请求体和 `Set<u8>` 等专项。Rust 117 项通过，Python 35 项通过、跳过 2 项 macOS 专项，Node 105 项通过，含单独复跑的链接用例。扩展 0.1.88 在隔离的 VS Code 1.151.1 宿主通过补全、定义跳转及 `--no-gc`、`--no-alloc` 检查。[工作记录](../work/work-19.md#windows-v104-原生验收)

早期 `dist/xtsc-windows-x64-fs-directory.zip` 验证了安全目录枚举。固定 seed 和上一版 stage2 引导时，149 份源码输入一致，四份编译器产物相同。整程序与分模块各构建 60 个示例，核对 25 个输出。VS Code 0.1.64 已验证两种高层目录枚举签名的补全与定义跳转。[复现命令](../bootstrap/README.md#windows-标准库入口和命名) · [验收记录](../work/work-19.md#windows-安全目录枚举)

`dist/xtsc-windows-x64-fs-bytes.zip` 验证了二进制文件读写。固定 seed 和上一版 stage2 的 147 份输入及四份编译器产物相同。整程序与分模块各构建 58 个示例，核对 23 个输出。VS Code 0.1.62 已在隔离宿主验证二进制文件接口。[复现命令](../bootstrap/README.md#windows-标准库入口和命名) · [验收记录](../work/work-19.md#二进制文件读写)

`dist/xtsc-windows-x64-bytes-fs-r2.zip` 验证了字节缓冲区和文本文件。固定 seed 和 path-os 版 stage2 分别引导，145 份源码和四份编译器、C、头文件、诊断一致。编译器 SHA-256 以 `014491fab405` 开头。整程序和分模块分别构建 57 个示例，核对 22 个输出。57 个分模块示例在禁用缓存、冷缓存和跨阶段热缓存时的 PE 逐字节相同。Windows 已实测字节缓冲区、UTF-8 文件读写、DLL 客户端和 VS Code 0.1.61 宿主。[复现命令](../bootstrap/README.md#windows-标准库入口和命名) · [交付记录](../work/work-19.md#windows-字节缓冲区与文本文件)

`dist/xtsc-windows-x64-path-os.zip` 验证了路径和进程信息。固定 seed 和 std-res 版 stage2 两条引导路径的 141 份源码、四份编译器及其 C、头文件和诊断一致。编译器 SHA-256 以 `116717d25823` 开头。整程序和分模块分别构建 56 个示例并核对 21 个输出，全部分模块示例在禁用缓存、冷缓存和跨阶段热缓存时的 PE 逐字节相同。VS Code 1.148.0 隔离宿主已验证扩展 0.1.60 的自动导入、重载和声明跳转。[复现命令](../bootstrap/README.md#windows-标准库入口和命名) · [完整记录](../work/work-19.md#windows-路径与进程信息)

`dist/xtsc-windows-x64-incremental-r3` 验证了分模块构建提速。工作区 Rust seed 和 async-connect 版 stage2 分别引导，两条路径的 136 份源码及各阶段产物摘要一致。四份 stage2、stage3 编译器的 SHA-256 均以 `e8ac0f584d69` 开头。54 个可执行示例分别通过整程序和分模块构建，核对 19 个输出。54 个分模块示例在禁用缓存、冷缓存和跨阶段热缓存时的 PE 逐字节相同。常驻检查、异步 TCP、集合、JSON、KV 和编辑器 Node 测试均通过。[复现命令](../bootstrap/README.md#windows-分模块构建)

`dist/xtsc-windows-x64-async-connect` 已验证异步 TCP 主动连接，入口为 `stage2/xtsc.exe`。工作区 Rust seed 和上一版 check-server 的 stage2 分别引导，136 个源码摘要及四份 stage2、stage3 编译器一致，编译器 SHA-256 以 `01b88c993d6d` 开头。整程序和分模块构建各编译 54 个示例，核对 19 个程序输出。两代通过异步连接、收发、服务端、常驻检查和原有集合、JSON、KV 回归。VS Code 1.148.0 隔离安装扩展 0.1.57 后，验证了四个连接签名、类型提示、丢弃连接结果的诊断和修复。[复现命令](../bootstrap/README.md#windows-异步-tcp-主动连接)

`dist/xtsc-windows-x64-check-server` 提供常驻检查服务。工作区 Rust seed 和 P1 r2 便携包的 stage2 分别引导，四份 stage2、stage3 编译器 SHA-256 均以 `a52894002eb3` 开头。整程序和分模块模式各编译 53 个示例，核对其中 18 个的输出。两代均通过[有序遍历](../bootstrap/verify_collection_order.py)、[Map JSON](../bootstrap/verify_json.py)、[KV 快照](../bootstrap/README.md#windows-kv-快照专项)和[常驻检查](../bootstrap/README.md#windows-常驻检查服务)专项。

扩展 0.1.56 的 Node 测试共 77 项通过，含单独复跑的 Windows 目录联接用例。VS Code 1.148.0 独立测试宿主验证了打包扩展的打开提示、保存诊断和修复。21 次保存中，扩展日志中 check 的中位耗时从 32 降至 2 毫秒，从调用保存到收到检查和 lint 两类诊断的中位耗时为 74.8 和 74.5 毫秒。[宿主记录](../bootstrap/results/2026-12-12-windows-x64-vscode-save.json)

52 模块同机交替对照中，Release 无改动、私有函数体编辑、公开布局编辑的 21 次 p95 分别从 505.1、571.1、673.3 毫秒降到 239.6、337.4、346.0 毫秒。三个场景分别重编 0、1、2 个模块。前两项仍高于 100 和 300 毫秒目标。[分阶段数据](../bootstrap/README.md#windows-增量构建实测)

P0 包在 10,104 行样本上分别运行 21 次，关闭缓存与热构建 p95 为 985 和 528 毫秒。热构建的 C/ABI 和目标文件均命中 21 次。旧版 `dist/xtsc-windows-x64` 及其无缓存基线保留作对照。[候选包与命中数据](../bootstrap/README.md#windows-整程序缓存) · [首版基线](../bootstrap/README.md#windows-x64-构建基线)

macOS arm64 当前全局版本为 **v104-r1**，后续从 `work-2-v104-r1-candidate` 引导。v103-r1 与固定种子各生成两代编译器，196 个源码输入一致，源码摘要 `20feb8acc306`，四份编译器摘要 `d099bc743ad3`。完整验收 90/90，耗时 496.448 秒。Rust 139 项，编辑器 105 项。沿用扩展 0.1.88，隔离的 VS Code 1.151.1 宿主通过字节去重的 `--no-alloc` 检查。12 月 29 日的 macOS 验收另交叉编译了 33 个 Windows x64 COFF 对象。12 月 31 日的 Windows 原生验收单独记录。[完整数据](../bootstrap/results/2026-12-29-macos-arm64-v104.json)

`Set<u8>` 在不需要该类型的 `forEach` 时使用 32 字节成员位图，仍保留对象字段。两代均验证不可变别名、跨模块布局切换和遍历时修改。仓库外复验全局包和 196 个源文件，[示例](../examples/byte-set.xts)冷热构建均输出 5，累计分配 0 字节。冷构建 `module objects: 0 hit, 3 compiled`，热构建 `module objects: 3 hit, 0 compiled`。

[Release 对照](../bootstrap/README.md#v104-字节集合位图基准)每组预热后交错运行 12 轮，查询循环快 1.69–9.71 倍。8 MiB 分成 8,192 个 1 KiB 块分别去重，循环耗时从 67.68 ms 降到 12.71 ms，进程 CPU 中位数从 69.59 ms 降到 14.75 ms。普通构建中空对象额外占 8 字节。有序对照保持同一份生成 C，未观测到稳定加速。

v103-r1 是 v104 的上一版。v102-r2 与固定种子各生成两代编译器，195 项源码输入一致。与 v102 相比，冻结源码只更新了 `stdlib/http.xts` 和上传示例，四份编译器 SHA-256 仍以 `df8d5e735d5d` 开头。请用包源码摘要 `c44769dce5ac` 识别新版。完整验收 89/89，耗时 375.313 秒。Rust 139 项，编辑器 105 项。扩展 0.1.88 已安装，VS Code 1.151.1 隔离宿主验证补全与跳转。Windows x64 交叉编译 32 个 COFF 对象，本轮未在 Windows 或 Linux 原生执行。[验收与测量数据](../bootstrap/results/2026-12-29-macos-arm64-v103.json)

[流式上传](../examples/http-stream-server.xts)在 stage2 和 stage3 均通过整程序、增量及 ASan/UBSan 回环验收。仓库外核对全局包的 195 个源文件，冷构建编译 8 个模块，热构建全部复用。两次均验证 32,774 字节定长和 chunked 请求及复用。原有 `http-numbers.xts` 仍通过 `--no-gc`。

[接收端测量](../bench/http_stream.py)使用 `--release --no-cache`。两代编译器 × 两种传输 × 1 KiB、16 KiB、1 MiB、8 MiB 各启动一个进程。16 次采样中，`start` 至 `end` 生成响应前的 XTS 累计分配增量均为零，采样时托管堆已用 80 字节，进程峰值 RSS 为 1.47–1.50 MiB。增量不含消费者创建、响应生成和系统分配。上传示例整体需要动态分配，未通过 `--no-gc` 或 `--no-alloc`。

v102-r2 是 v103 的上一版。v101-r1 和固定种子各生成两代编译器，194 项输入一致，四份编译器 SHA-256 均以 `df8d5e735d5d` 开头。完整验收 88/88，耗时 402.386 秒。Rust 139 项，编辑器 104 项。扩展 0.1.87 已安装，VS Code 1.151.1 隔离宿主验证新接口的签名和跳转。Windows x64 仅交叉编译 31 个 COFF 对象，未原生执行。

v102 按调用点验证同步借用的末尾回调。两个 HTTP 字段示例以及 [多层回调转发](../examples/borrowed-callback.xts)通过 `--no-gc`，可变别名和借用切片逃逸仍被拒绝。只保留直接读取整数的版本也通过 `--no-alloc`。两代编译器各通过五组 ASan、UBSan 专项，包括真实 HTTP 回环。使用相同的 v102 标准库和运行库与 v101 对照，92 份原有输入生成的 C 相同，预设越界错误相同。

同一台 macOS arm64 主机、同一候选 stage2、相同的请求头和输入，使用 `--release --metrics --no-cache` 构建两份程序。每份预热一次，随后交替运行 9 轮，每个进程对两个 Query 键各读取 10 万次，校验和均为 8,500,000。先取文本再调用 `strings.parseInt` 的累计分配为 800,000 字节，使用 `http.queryInt` 为 0 字节。进程 CPU 时间中位数从 37.160 ms 降至 22.094 ms，减少 40.5%。计时包括进程启动和退出，不含编译和网络 I/O，不能据此推算服务吞吐。 [基准](../bench/http_fields.py) · [验收数据](../bootstrap/results/2026-12-29-macos-arm64-v102.json)

v101-r1 是 v102 的上一版。v100-r1 与固定种子分别引导，193 项输入一致，四份编译器 SHA-256 均以 `bd164606740d` 开头。完整验收 87/87，耗时 454.992 秒。Rust 139 项，编辑器 103 项，零跳过。扩展 0.1.86 已安装，真实 VS Code 1.151.1 验证普通签名、别名提示、依赖改坏和恢复。仓库外运行[示例](../examples/nogc-inference.xts)输出 42，冷编译 2 个模块，热构建全部复用。Windows x64 仅交叉编译 29 个目标。[验收记录](../bootstrap/results/2026-12-29-macos-arm64-v101.json)

v101 对同步具名函数、箭头和不可变别名按需推导 `nogc`。跨模块复核 662 次常驻检查，与单次结果逐字节一致。两代编译器各通过推导、契约、无追踪 GC 和无动态分配的 ASan、UBSan 专项。与 v100 相比，91 份原有输入的 C 输出完全一致，预设越界错误不变。[局部闭包示例](../examples/local-closure.xts)首次通过 `--no-gc`，50 万次调用累计 XTS 分配 0 字节。

对照两版 stage2 的 [check-server 基准](../bench/effect_check.py)，每轮只改依赖模块最末端函数的一个数字。每个规模重复 5 轮，每轮预热 4 次后交替测 41 对响应。合并各 205 对样本，中位数为8 个辅助函数从 4.32 到 4.33 毫秒，500 个辅助函数从 16.18 到 15.87 毫秒。结果限于这两个合成样例，不包含文件写入、VS Code 渲染或完整构建。

v100-r1 是 v101 的上一版。v99-r1 和固定种子各生成两代相同编译器，191 项输入一致，编译器 SHA-256 以 `541ab7928b4d` 开头。完整门禁 86/86，433.497 秒。Rust 139 项，编辑器 102 项。已安装扩展 0.1.85，真实 VS Code 1.151.1 宿主验证定义跳转和普通检查诊断。Windows x64 仅交叉编译 28 个目标。[验收记录](../bootstrap/results/2026-12-29-macos-arm64-v100.json)

v100 加入[同步 nogc 函数和回调契约](spec.md#nogc-函数与回调契约)，普通检查也会拒绝未调用函数内的违规操作。仓库外运行[示例](../examples/nogc-contract.xts)输出 42，冷编译 2 个模块，热构建全部复用。新增专项及无追踪 GC、无动态分配回归均通过两代 ASan、UBSan 检查。与 v99 对照，90 个既有输入生成的 C 逐字节一致，预设反例仍被拒绝。

v99-r1 是 v100 的上一版。v98-r1 和固定种子的 190 项输入一致，四份产物 SHA-256 均以 `63e62b2a841a` 开头。完整门禁 85/85，473.35 秒。Rust 139 项，编辑器 100 项。已安装扩展 0.1.84，VS Code 1.151.1 隔离宿主通过。仓库外 [HTTP 字段示例](../examples/http-views.xts)冷编译 8 个模块，热构建全部命中，输出 3、7、0，累计动态分配为 0。Windows x64 仅交叉编译 27 个目标。[验收记录](../bootstrap/results/2026-12-29-macos-arm64-v99.json)

v99 在同步准备响应时用 4 KiB 请求区承接已证明不会逃逸的局部结果。处理完 8192 次请求时，回环样例累计动态分配由 19,019,628 降到 24 字节，存活堆均为 24 字节，CPU 时间未见改善。保留首个响应的独立场景经历 4 次 GC 后仍能正确读回。[范围与测量](adr/0009-static-ownership-and-string-returns.md#v99-http-同步准备阶段的请求区)

v98-r1 是 v99 的上一版。v97-r2 与固定种子分别引导，189 项输入一致，四份自举产物 SHA-256 均以 `bc198c3456c9` 开头。完整门禁 85/85，407.665 秒。两代编译器的无追踪 GC 和无动态分配专项通过 ASan、UBSan。Rust 139 项和编辑器 100 项通过，已安装 0.1.83，VS Code 1.151.1 隔离宿主验证成功。仓库外冷热增量构建分别编译 5 和 0 个模块，文件复制 16,777,475 字节一致。Windows x64 仅交叉编译 25 个目标。[验收记录](../bootstrap/results/2026-12-29-macos-arm64-v98.json)

v98 扩展同步文本返回和局部 UTF-8 解码。在 macOS arm64 上用 Release 与指标模式运行 10 万次 trim，按 6 种顺序交替测量，每种模式取 18 次中位数。68 码元结果的普通模式峰值 RSS 从 18.84 降到 1.44 MiB，CPU 时间从 6.402 降到 6.052 ms。累计分配均为 13,600,000 字节，退出前的存活量从 13,600,000 字节降为 0。4 码元结果累计分配从 800,000 降为 0。[示例](../examples/owned-text.xts)

v97-r2 是 v98 的上一版。Clang 23.1.8 上以 v96-r2 的 188 项原始输入重建上代，再和固定种子分别引导。四份 stage2/stage3 SHA-256 均以 `59ba9df72025` 开头。全量门禁 85/85，403.647 秒。Rust 139 项、编辑器 99 项和两代严格检查 ASan/UBSan 通过。已安装扩展 0.1.82，VS Code 1.151.1 隔离宿主验证有界通过和未知长度拒绝。仓库外示例冷编译 5 个模块，热构建全部命中。Windows x64 仅交叉编译 24 个目标文件。[验收与测量](../bootstrap/results/2026-12-29-macos-arm64-v97.json)

v97 为 `--no-alloc` 增加有界裁剪和解码。Release 下循环 10 万次裁剪、截取和 UTF-8 解码，普通模式与严格模式各测 17 次取中位数。累计 XTS 分配从 3,000,002 字节降到 0，峰值 RSS 从 5.25 降到 1.41 MiB，进程 CPU 从 5.327 降到 4.640 ms。包含启动的总耗时分别为 9.204 和 9.192 ms，此样例不能推断一般服务吞吐。

v96-r2 是 v97 的上一版。v96 新增 `xtsc init [directory]`，在空目录创建 `main.xts`、`README.md` 和 `.gitignore`，拒绝覆盖已有文件或非空目录。固定 `seed-v3-switch` 引导恢复包，再由恢复包 stage2 自举生成候选包，四份 stage2/stage3 编译器一致。完整门禁 85/85（含 `init` 专项），Rust 139 项测试、格式检查和 Clippy 通过。已安装全局编译器；仓库外验证模板创建、运行输出 `Hello, XTS!`、帮助参数及非空目录保护。[候选验收](../target/self-host/work-3-v96-init-r2-acceptance.json) · [装机记录](../target/self-host/work-3-v96-init-r2-installed.json)

v95-r1 是 v96 的上一版，新增 `--no-alloc` 有界内联证明。v94-r1 和固定 `seed-v3-switch` 的 187 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `6b2d588c4fb3` 开头。完整门禁 84/84，耗时 449.648 秒。编辑器 98/98，Rust 135/135。已安装扩展 0.1.81，真实隔离宿主验证无动态分配检查、调用链定位和普通检查清理。仓库外冷热增量构建、有界示例零分配统计和 16,777,475 字节复制校验通过。Windows 驱动及 23 个示例完成 24 个 x64 COFF 目标交叉编译，尚未原生复验。[验收记录](../bootstrap/results/2026-12-18-macos-arm64-v95.json)

v95 为 `--no-alloc` 增加有界内联证明：局部不可变字符串模板和 `+` 在静态上界不超过 64 个 UTF-16 码元时通过，固定 `Array<u8, N>`（N <= 128）、`bytes.fromUtf8`、`bytes.slice` 和 `bytes.concat` 在 UTF-8/字节上界不超过 128 时通过；证明沿不可变别名和直接同步函数返回值传播。`examples/no-alloc-bounded.xts` 输出 `xitem-7`、`2`、`5`、`4`，`--metrics` 的 `allocatedBytes`、`heapUsed`、`objectAllocations` 和 GC 次数均为 0。未知参数长度、可变绑定、逃逸、超长值和 `bytes.toUtf8`/`strings.substring`/`trim` 等未证明路径仍拒绝。61 对交替 `--check --json` 的耗时中位数为普通 9.456、`--no-gc` 11.947、`--no-alloc` 11.685 ms，Release 体积均为 50,792 字节。

macOS arm64 v94-r1 是 v95 的上一版。v93-r2 和固定 `seed-v3-switch` 的 185 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `5ddbe2459936` 开头。完整门禁 84/84，耗时 433.409 秒。编辑器 98/98，Rust 135/135。已安装扩展 0.1.80，真实隔离宿主验证无动态分配检查及调用链定位。仓库外冷热增量构建、诊断及模式切换均通过。Windows 驱动及 22 个示例完成 23 个 x64 COFF 目标交叉编译，尚未原生复验。[验收记录](../bootstrap/results/2026-12-18-macos-arm64-v94.json)

v94 的 `--no-alloc` 复用入口可达图与 C 发射时的存储决策，严格拒绝条件、动态和未知分配；内部原生无分配契约覆盖标量数学、时钟与休眠、字符串查询和整数解析、向调用方缓冲区写入 UTF-8、`bytes.at` 与 `prof` 计数。未知原生和间接调用、未知长度的字符串拼接、Map/Set、任务与定时器、JSON、文件与网络仍会拒绝。`--no-alloc --check --json` 失败返回 `no_alloc_violation`，沿用 `--no-gc` 的调用链协议；两代专项均通过 ASan/UBSan。

v94 的[无动态分配示例](../examples/no-alloc.xts) 的固定数组、标量记录、递归、纯数学、字符串查询、时钟和 `prof` 读取输出 `xts`、`10`、`9`、`3`、`9`、`true`、`1`、`true`、`true`、`true`、`true`、`0`，运行时统计为 `allocatedBytes=0`、`heapUsed=0`、`objectAllocations=0`，GC 次数为 0。在 macOS arm64 上，普通、`--no-gc` 和 `--no-alloc` 的 Release 体积均为 51,304 字节；61 对交替 `--check --json` 的耗时中位数为 10.919、13.395、13.493 ms，包含进程启动和 JSON 输出。`async-lifetime.xts` 的普通与 `--no-gc` 体积分别为 53,192 和 36,376 字节。

macOS arm64 v93-r2 是 v94 的上一版。v92-r1 和固定 `seed-v3-switch` 的 184 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `623a07486715` 开头。完整门禁 83/83，耗时 426.44 秒。编辑器 96/96，Rust 135/135。已安装扩展 0.1.79，真实隔离宿主验证无追踪 GC 检查及调用链定位。仓库外冷热增量构建、诊断及模式切换均通过。Windows 驱动及 22 个示例完成 x64 COFF 交叉编译，尚未原生复验。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v93.json)

两代编译器和使用 ASan、UBSan 构建的编译器对 86 个示例与编译器入口给出一致的受检结果。26 个程序通过，56 个缺少无追踪 GC 保证，4 个库缺少入口，另有 1 个预设越界反例。通过的 26 个输入在普通与受检构建下输出和退出状态一致，含两个预期运行时陷阱。固定同一份源码和标准库后，普通模式的 86 份有效 C 输出与 v92 逐字节一致。

在 macOS arm64 上，普通和受检 [定时器示例](../examples/no-gc.xts) 均输出 `7890`。两份 Release 可执行文件分别为 52,104 和 51,640 字节，未启用运行时统计，未额外去符号。预热一次后交替测 21 对 `--check --json`，耗时中位数分别为 7.19 和 7.85 ms，含启动进程与读取结果。检查耗时与导入图及发射范围有关。

macOS arm64 v92-r1 是 v93 的上一版。v91-r3 和固定 `seed-v3-switch` 的 182 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `6bedcd25ed21` 开头。完整门禁 82/82，耗时 388.152 秒。编辑器 94/94，Rust 135/135。已安装扩展 0.1.78，真实隔离宿主核对局部返回与借用传参的分配说明。仓库外已验证冷热增量构建。Windows 驱动及 21 个示例通过 x64 COFF 交叉编译，原生复验待完成。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v92.json)

将 [measure(text)](../examples/string-borrow.xts) 放大到 100 万次，v91 → v92 的 CPU 时间中位数为 12.84 → 8.37 ms，进程总耗时 16.51 → 14.51 ms，峰值 RSS 为 29.50 → 1.66 MiB。独立运行时统计显示累计托管分配为 21,777,780 → 0 字节。在 macOS arm64 上使用 Release 程序，预热一对后交替运行 9 对，包含启动和退出。计时关闭统计，另行使用 `--metrics` 测分配量。只代表这组短字符串。 [测量脚本](../bench/string_borrow.py) · [借用范围](adr/0009-static-ownership-and-string-returns.md#v92-跨函数字符串借用)

macOS arm64 v91-r3 是 v92 的上一版。v90-r1 和固定 `seed-v3-switch` 两条路径的 180 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `749dc398b288` 开头。完整门禁 81/81，耗时 322.785 秒。编辑器 93/93，Rust 135/135。已安装扩展 0.1.77，真实隔离宿主验证了 `XTS: Explain Allocations` 命令。仓库外验证文本、JSON 和冷热增量构建。Windows 驱动和 20 个示例通过 x64 COFF 交叉编译，原生复验待完成。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v91.json)

[分配说明示例](../examples/explain-alloc.xts)的 JSON 查询耗时中位数为 6.32 ms，编译器入口为 188.84 ms，包含启动、分析、生成与读取输出。两代及消毒器构建对全部 84 个示例和编译器入口返回一致的报告或诊断。固定源码和标准库后，84 份有效输入的 C 输出与 v90 逐字节一致。仅 `bounds.xts` 按预期报告越界。[分析边界](adr/0009-static-ownership-and-string-returns.md#v91-解释编译器的存储选择)

macOS arm64 v90-r1 是 v91 的上一版。v89-r2 和固定 `seed-v3-switch` 两条路径的 178 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `d4b122250981` 开头。完整门禁 80/80，耗时 368.74 秒。编辑器 91/91，Rust 135/135。已安装扩展 0.1.76，真实隔离宿主验证了任务句柄及两次等待的类型提示。仓库外运行[示例](../examples/async-lifetime.xts)输出 `42`，热构建命中全部 4 个模块，复制 16,777,475 字节后哈希一致。Windows 驱动和 19 个示例完成 x64 COFF 交叉编译，原生复验待完成。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v90.json)

单工作线程运行 96 个分阶段使用字节数组的任务，每个句柄等待两次。逐个等待时，v89 到 v90 峰值 RSS 中位数为 15.27 → 1.89 MiB，进程 CPU 为 6.66 → 4.82 ms。全部提交后再等待时，峰值 RSS 为 15.25 → 9.22 MiB，仍保留全部 96 帧。批量耗时的波动范围重叠。[测量方法及限制](adr/0009-static-ownership-and-string-returns.md#v90-实测)

macOS arm64 v89-r2 是 v90 的上一版。v88-r2 和固定 `seed-v3-switch` 两条路径的 176 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `f366b637cf49` 开头。完整门禁 79/79，耗时 362.99 秒。编辑器 90/90，Rust 135/135。已安装扩展 0.1.75，真实隔离宿主验证了回调返回记录的字段补全和跳转。仓库外热构建命中 2 个模块，复制 16,777,475 字节后哈希一致。Windows 驱动和 18 个示例完成 x64 COFF 交叉编译，原生复验待完成。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v89.json)

[同步回调返回](../examples/callback-return.xts)运行 50 万轮，v88 到 v89 的进程 CPU 中位数为 9.56 → 7.98 ms，峰值 RSS 为 15.44 → 1.63 MiB。HTTP 动态响应峰值 RSS 从 7.20 降到 1.78 MiB，两版累计分配相同。保存第一份响应的对照组经过 4 次 GC 后仍可读回正确正文。[实现边界与实测](adr/0009-static-ownership-and-string-returns.md#v89-跨同步调用的返回值存储)

macOS arm64 v88-r2 是 v89 的上一版。v87-r1 和固定 `seed-v3-switch` 两条路径的 174 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `bbb16ae4ede8` 开头。完整门禁 78/78，耗时 383.548 秒。编辑器 89/89，Rust 135/135。已安装扩展 0.1.74，真实隔离宿主验证回调跳转及模块函数返回记录的字段补全。仓库外热构建命中 2 个模块，复制 16,777,475 字节后哈希一致。Windows 驱动和 17 个示例完成 x64 COFF 交叉编译，原生复验待完成。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v88.json)

[跨函数回调](../examples/borrowed-callback.xts)运行 50 万轮，v87 到 v88 的进程 CPU 中位数 7.42 → 2.61 ms，峰值 RSS 11.45 → 1.64 MiB。[最后使用点](../examples/last-use.xts)允许在使用完局部缓冲区后提前释放。纯计算、HTTP 与编译开销仍需单独观察。[四版综合测试](performance-v88.md)

macOS arm64 v87-r1 是 v88 的上一版。v86-r2 和固定 `seed-v3-switch` 两条路径的 171 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `3149636d5368` 开头。完整门禁 77/77，耗时 343.036 秒。编辑器 88/88，Rust 135/135。已安装扩展 0.1.73，真实隔离宿主验证了闭包推导提示和具名函数跳转。仓库外冷编译 2 个模块，热构建全部命中，复制 16,777,475 字节后哈希一致。Windows x64 驱动和 15 个示例完成 COFF 交叉编译，待原生复验。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v87.json)

[局部闭包](../examples/local-closure.xts)每版各运行 7 次，每次循环 50 万轮。同步峰值 RSS 中位数 11.45 → 1.64 MiB，托管对象分配 100 万次 → 0 次。返回闭包的对照组保持 100 万次分配。异步入口调用同一同步循环时，GC 1 → 0 次。[测量与边界](adr/0009-static-ownership-and-string-returns.md#v87-实测)

macOS arm64 v86-r2 是 v87 的上一版。v85-r4 和固定 `seed-v3-switch` 两条路径的 169 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `d22b104676e1` 开头。完整门禁 76/76，耗时 375.109 秒。编辑器 87/87，Rust 135/135。已安装扩展 0.1.72，真实隔离宿主验证了记录字段补全和函数跳转。仓库外冷编译 3 个模块，热构建全部命中，复制 16,777,475 字节后哈希一致。Windows x64 驱动和 14 个示例完成 COFF 交叉编译，待原生复验。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v86.json)

[记录和联合字段](../examples/record-return.xts)的内存对照使用与直接返回相同的字符串。每版各运行 7 次，每次循环 50 万轮。同步入口中普通记录和 Result 的峰值 RSS 中位数均为 61.08 → 1.66 MiB。异步入口调用同一个同步函数时 GC 次数均为 11 → 0。[测量与边界](adr/0009-static-ownership-and-string-returns.md#v86-实测)

macOS arm64 v85-r4 是 v86 的上一版。v84-r1 和固定 `seed-v3-switch` 两条路径的 167 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `6e8573a7c0a2` 开头。完整门禁 75/75，耗时 394.887 秒。编辑器 86/86，Rust 135/135。已安装扩展 0.1.71，真实隔离宿主验证 Buffer 的字段补全和函数跳转。仓库外冷编译 3 个模块，热构建全部命中，复制 16,777,475 字节后哈希一致。Windows x64 驱动和 13 个示例完成 COFF 交叉编译，原生复验待完成。[验收记录](../bootstrap/results/2026-12-16-macos-arm64-v85.json)

[Buffer 示例](../examples/buffer-return.xts)每版各运行 7 次。50 万轮短 Buffer 的同步入口峰值 RSS 中位数从 8.05 MiB 降至 1.64 MiB，异步入口从 7.11 MiB 降至 1.66 MiB。5 万轮长 Buffer 的同步入口从 27.81 MiB 降至 1.66 MiB，累计堆分配仍为 19,700,000 字节，退出时的占用降为 0。[统计口径和适用范围](adr/0009-static-ownership-and-string-returns.md#v85-实测)

macOS arm64 v84-r1 是 v85 的上一版。v83-r2 和固定 `seed-v3-switch` 两条路径的 165 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `b087c476ea13` 开头。完整门禁 74/74，耗时 322.902 秒。编辑器 85/85，Rust 135/135。已安装扩展 0.1.70，真实隔离宿主验证集合别名补全和调用跳转。仓库外冷编译 3 个模块，热构建全部命中，复制 16,777,475 字节后哈希一致。Windows x64 驱动与 12 个示例完成 COFF 交叉编译，原生复验待完成。[验收记录](../bootstrap/results/2026-12-15-macos-arm64-v84.json)

[文件复制](../examples/file.xts)每版单次复制 256 MiB 加 17 字节，外部峰值 RSS 从 12.66 MiB 降至 1.92 MiB，GC 从 64 次降至 0 次。[集合示例](../examples/scoped-collections.xts)每版运行 7 次，同步入口峰值 RSS 中位数从 37.62 MiB 降至 1.98 MiB，异步入口从 5.78 MiB 降至 1.98 MiB。两种入口都调用同步函数。存在逃逸或无法证明生命周期时沿用原分配策略。[测量口径](adr/0009-static-ownership-and-string-returns.md#v84-文件缓冲区与局部集合)

macOS arm64 v83-r2 是 v84 的上一版。v82-r1 和固定 seed 两条路径的 164 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `2131f10c80e4` 开头。完整门禁 73/73，编辑器 84/84，Rust 135/135。VS Code 0.1.69 已安装，隔离宿主验证 `render(i).length` 定义跳转。仓库外冷编译 2 个模块，热构建全部命中。Windows x64 驱动和 11 个示例完成 COFF 交叉编译，原生复验待完成。[验收记录](../bootstrap/results/2026-12-15-macos-arm64-v83.json)

[字符串返回示例](../examples/string-return.xts)在 Release 下运行 50 万次。两版各测 7 次，外部峰值 RSS 中位数从同步 61.06 MiB 降至 1.66 MiB，异步 7.14 MiB 降至 1.64 MiB。异步入口收集次数从 11 降至 0。两种入口都调用同步辅助函数。超长字符串仍需分配，能证明短期使用时会在作用域结束时释放。详见 [ADR 0009](adr/0009-static-ownership-and-string-returns.md)。

macOS arm64 v82-r1 是 v83 的上一版。v81-r1 和固定 seed 路径的 163 项输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `75aca9b3164b` 开头。完整门禁 72/72，编辑器 83/83，VS Code 0.1.68 已安装并通过隔离宿主自动导入、补全和跳转验收。仓库外冷构建编译 5 个模块，热构建全部命中。Windows x64 驱动与 9 个示例完成 COFF 交叉编译，待原生复验。[验收记录](../bootstrap/results/2026-12-15-macos-arm64-v82.json)

同一份 256 MiB 加 17 字节的文件，单工作线程下用 `file` 复制时，进程峰值 14.80 MiB，收集 64 次。用 `task-io` 复用固定数组时，峰值 1.78 MiB，收集 0 次。两种方式分别测试 1 MiB 和 256 MiB 加 17 字节，四次 `peakRss` 均与外部 `wait4` 读数一致。每组单次运行，仅用于验证统计口径。

macOS arm64 v81-r1 是 v82 的上一版。v80-r1 和固定 seed 的 159 项输入相同，四份 stage2/stage3 编译器 SHA-256 均以 `a165ed77974f` 开头。完整门禁 71/71，编辑器 83/83，VS Code 0.1.67 已安装并在隔离宿主验证。文件方法、固定数组和工作任务三种复制示例均通过仓库外冷、热增量运行。Windows x64 完成 API 对照和 9 个示例的 COFF 交叉编译，尚待原生复验。[验收摘要](../bootstrap/results/2026-12-15-macos-arm64-v81.json)

macOS arm64 v80-r1 是 v81 的上一版。v79-r2 与固定 seed 两条路径的 158 个输入一致，四份 stage2/stage3 编译器 SHA-256 均以 `129ec905c79f` 开头。完整门禁 70/70，编辑器 82/82，VS Code 0.1.66 已安装并在真实隔离宿主验证补全与跳转。仓库外运行文件复制示例冷编译 6 个模块，第二次全部命中。单计算线程 TCP 回环输出 `pong`。文件流与工作池 I/O 已通过两代编译器专项和 ASan、UBSan。Windows 仅做 API 对照与 8 个示例的 x64 COFF 交叉编译，原生验证待完成。[v80 基线](../bootstrap/results/2026-12-14-macos-arm64-v80.json) · [设计](adr/0006-native-async-runtime.md) · [文件流](spec.md#文件流)

macOS arm64 v79-r2 是 v80 的上一版。完整门禁 68/68，编辑器 81/81，VS Code 0.1.65 已安装。仓库外增量构建冷编译 7 个模块，热构建全部命中。v79 在 v78 上加入 [`fs.stat(path)`](spec.md#文件元数据)。两条路径的 152 项输入和四份编译器一致，stage2 的 SHA-256 以 `2ccfa861eb15` 开头。Windows 覆盖模块已参加公开 API 对照。在 macOS 上选择 Win32 发射分支后，四个文件示例、元数据示例和专项探针均交叉编译为 x64 COFF。Windows 原生自举、链接、目录联接和执行尚待复验，现有 Windows 目录枚举包没有 `fs.stat`。[自举记录](../bootstrap/results/2026-12-14-macos-arm64-v79.json) · [使用示例](../examples/fs-stat.xts)

macOS arm64 v78-r2 对齐了 Windows 版的路径、文件和进程信息，并纳入字节缓冲区、常驻检查、集合遍历与异步 TCP 主动连接等验收。上一版 stage2 和 `seed-v3-switch` 恢复路径使用相同的 151 个输入，四份编译器摘要一致。66 项完整门禁通过，VS Code 0.1.64 在隔离宿主复验。[v78 基线](../target/self-host/work-2-v78-r2-candidate/report.json) · [验收](../target/self-host/work-2-v78-final-acceptance.json)

macOS arm64 v77 已交付路由跳转和 HTTP JWT。`jwt.verifyHs256` 完成签名和声明验证，HTTP Bearer 示例区分 `401` 与 `403`。VS Code 0.1.54 可从 `http.route(..., createItem)` 跳到函数定义。两条自举链的 116 个源文件和四份 stage2/stage3 一致。55 项完整门禁、74 项编辑器回归和真实隔离宿主通过，装机后在仓库外复验跳转与 HTTP JWT。[v77 候选、编辑器和安装记录](../work/work-2.md#2026-12-11--v77-路由回调跳转与-http-jwt)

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


以下是 macOS arm64 的复现命令，需有相应的本地 v104-r1 包和匹配工具链。从仓库根目录执行，使用新的输出目录。Windows 请使用[便携包命令](../bootstrap/README.md#windows-x64)。

```sh
python3 bootstrap/self_host.py --from-stage target/self-host/work-2-v104-r1-candidate \
  --source-root target/self-host/work-2-v104-r1-candidate/sources --output target/self-host/next
python3 bootstrap/verify_bundle_resources.py target/self-host/next
XTSC_TEST_BUNDLE=target/self-host/next python3 bootstrap/test_standard_library.py
python3 bootstrap/verify_os_context.py --bundle target/self-host/next
python3 bootstrap/verify_fs_paths.py --bundle target/self-host/next
python3 bootstrap/verify_fs_directory.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_fs_text.py --bundle target/self-host/next
python3 bootstrap/verify_fs_bytes.py --bundle target/self-host/next
python3 bootstrap/verify_fs_stat.py --bundle target/self-host/next
python3 bootstrap/verify_fs_stream.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_file_lifetime.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_prof.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_string_return.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_scoped_storage.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_buffer_return.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_record_return.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_local_closure.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_callback_borrow.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_callback_return.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_task_io.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_async_lifetime.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_explain_alloc.py --bundle target/self-host/next
python3 bootstrap/verify_string_borrow.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_http_request_pipeline.py --bundle target/self-host/next
python3 bootstrap/verify_http_fields.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_http_stream.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_byte_set.py --bundle target/self-host/next --sanitize
python3 bench/http_fields.py --bundle target/self-host/next --rounds 9
python3 bootstrap/verify_nogc_contract.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_nogc_inference.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_no_gc.py --bundle target/self-host/next --sanitize
python3 bootstrap/verify_no_alloc.py --bundle target/self-host/next --sanitize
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

macOS 首次引导可使用 `python3 bootstrap/self_host.py --seed seed-v3-switch --output target/self-host/first`。固定 seed 二进制缺失时，按[恢复流程](../bootstrap/README.md#校验和恢复)从锁定源码重建。

## 待办与暂缓决策

近期建议在独立 Windows 宿主和隔离 CI 上复验恢复流程，继续跟踪增量构建的前端、校验和发布耗时。具体依赖和验收见[下一批工作建议](roadmap.md#下一批工作建议)。

- **内存与所有权。** 流式请求已验证暂停、断连、未读数据和连接复用。流式响应与下载仍待设计。可消费资源的跨函数转移及消费后别名诊断仍待完善。`--no-gc` 与 `--no-alloc` 已提供入口级静态保证；严格检查仍会保守拒绝未知长度的字符串拼接、局部 Map 和部分内部调用。
- **构建速度与发布。** 52 模块真实构建使用等效参数比较 Apple Clang 系统入口和直连入口。直连使两轮私有编辑 p95 下降，无改动 p95 的变化方向随轮次翻转。直连结果仍高于无改动 100 ms 和私有编辑 300 ms 的目标。Windows 自举驱动的编辑器检查已支持常驻服务，检查缓存只在当前会话内有效。正式发布还需独立宿主与 CI 验收、完整性能记录、更广的固定 seed 诊断语料和连续发布验证。 [Clang 对照](../work/work-1.md#同一-apple-clang-的两种入口) · [发布门禁](adr/0001-self-hosting.md#发布门禁)
- **类型与工具链。** 当前接口值支持只读字段访问，以及单基和多基 `extends`。类到接口的转换、动态方法分派、泛型约束和逃逸闭包的细粒度回收待推进。HTTP 请求头、查询参数、路径参数的同步借用及整数解析已落地，守卫继续由普通函数实现。解密用例、装饰器与通用泛型约束见[语言与 HTTP 待办](roadmap.md#语言与-http-待办)。派生暂缓。ECS 反射与存储策略见[讨论提案](roadmap.md#ecs-装饰器提案讨论中)。Formatter 和 lint 已覆盖花括号缩进、行尾空白、行内运算符间距和行尾规则，自动折行与更复杂的续行排版待推进。 [接口协作记录](../work/work-3.md) · [接口验收](../bootstrap/verify_interface.py)
- **标准库。** 下一步在 Windows x64 原生复验 `fs.stat`、目录联接、文件流和工作池 I/O。本地时区、时区数据库、日期解析与本地化格式、数学常量、随机数、追加写和按偏移读写、递归删除等功能待实现。
- **包管理。** 已支持本地路径依赖。后续验证依赖随项目分发、离线重建和内容校验。尚未实现远程包源、版本范围求解和发布。
- **原生和 npm 兼容。** Windows x64 已验证通过包清单链接 LLVM-MinGW 的目标文件和静态归档。DLL 导入库发布、其他工具链互操作、带操作数和寄存器约束的内联汇编、从 XTS 主动加载动态库及 Node.js 兼容进程待推进。[原生加载与 npm 规格](spec.md#4-原生调用与加载)
- **网络、异步与部署。** `net` 支持同步 IPv4/IPv6 TCP 和 UDP，两端自举包都支持异步 TCP 主动连接、接入、收发和连接与读写超时。HTTP 提供回调路由、固定长度与分块请求正文、持久连接和异步 GET。工作任务外部取消、独立 DNS 和 TLS 仍在路线图上。[轻量 FaaS](roadmap.md#faas-lite) 已恢复设计。首项为受信原生调用上下文和取消收尾，尚未实现宿主或多租户隔离。裸机、MMIO 与 QEMU 后续走单独的实验轨道。 [项目路线图](roadmap.md) · [FaaS ADR](adr/0002-faas-runtime-isolation.md)

每次变更语言行为、ABI、工具链或引导入口时，同步更新这里对应的一行和验收入口。测量结果保存在自举工程文档中。接续开发时以当前代码和可复现的验收结果校对本页。
