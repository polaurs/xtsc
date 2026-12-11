# XTS 路线图

本机以 macOS arm64 验收。已验收的语言行为、安装版本和测试入口以[项目状态](status.md)为准。

## 已经能交付什么

| 使用场景 | 当前可用 | 还差什么 |
| --- | --- | --- |
| 写原生 XTS | `.xts` 可经 C11、Clang 编成可执行文件和库。已有局部推导、重载、可返回的闭包、结构化接口、固定布局记录、引用类、判别联合、切片、受检转换、unsafe 指针及 C ABI。 | 更广的类字段类型、原生用户泛型和闭包细粒度回收。 |
| 重建编译器 | 上一版本和固定 Rust seed 两条引导链产出一致的 stage2 和 stage3。 | 干净宿主、隔离 CI、固定 seed 诊断基准、完整性能记录及连续两次发布验证。[历次本机候选验收](status.md#当前自举包和复现) |
| 运行 TypeScript | `ts2xts run` 可处理支持范围内的项目配置、模块初始化、实时导出绑定、泛型函数、闭包、动态数组、顶层定长基本类型重载和具名普通类。转换工具使用 Node，生成的原生程序可独立运行。 | 固定 15 个用例中有 13 个与 Node 输出一致。剩余用例是 async/await 和仅提供 JS 实现及声明文件的包。 |
| 开发和系统调用 | 已有全局 `xtsc`、`ts2xts`，VS Code 支持格式化、诊断、类型提示、补全和函数调用到声明的跳转。`std` 提供打印和数学。`time` 提供时钟和 UTC 日期接口，`os` 提供休眠和进程，`fs` 提供同步文件和目录接口。`net` 提供同步 IPv4/IPv6 TCP 和 UDP。 | XTS 自举驱动的常驻编辑器检查、更多网络协议、异步调度及其他平台的原生加载验收。 |

12 月 1 日的 TS 适配器在 v17 上全量回归 286/286、stage3 专项 42/42，全局安装后 4 项仓库外验证通过。固定样例和两个真实包入口分别统计。[本轮验收](../target/self-host/work-1-overloads-final/acceptance.json) · [v18 自举门禁](../target/self-host/work-1-v18-acceptance-r2.json) · [此前模块验收](../target/self-host/work-1-typescript-modules-acceptance.json) · [兼容性示例](../examples/typescript-compatibility/README.md)

## 原生 XTS 语言主线

当前集中开发 XTS 本身。语言设计依据是原生程序需要表达的行为、类型安全和运行成本。每项特性用 `xtsc` 直接检查、编译和运行 `.xts` 样例，并交付受影响的 VS Code 支持。已有 TypeScript 适配功能通过 `--source=ts` 显式选择，扩大可转换语义时单独排期。[交付步骤](../work/plan.md#语法变更交付步骤) · [适配器命令](../tools/typescript/README.md#使用)

| 优先级 | 建议交付 | 如何验收 |
| --- | --- | --- |
| 已实现 · 可空值与 Map | 尾部可选参数可省略。`!` 在取值时检查空值，`std.println` 可直接打印可空标量。整数和字符串键的 Map 按具体值类型返回 `V \| null`，共 35 种键值组合。 | 验证缺键、标量零值、UTF-16 内容键、哈希碰撞、扩容、别名和跨模块调用。[可运行示例](../examples/typed-map.xts) · [集合专项](../bootstrap/verify_collect.py) |
| 已实现 · 原生 Set | `Set<K>` 支持五种键类型，提供加入、存在查询、删除和只读大小。 | 验证内容去重、删除后重插、扩容别名和借用字符串寿命。[示例](../examples/set.xts) · [集合专项](../bootstrap/verify_collect.py) |
| 后续 · 集合遍历 | 统一 Map 和 Set 的遍历行为。再为 `Map<string, V>` 加入 JSON 编码。 | 确定插入顺序、修改后迭代器失效和编码时的键顺序。[集合路线](adr/0005-collections.md) |
| 已实现 · 原生 JSON | `json.stringify(oc)` 编码类字段，`json.parse` 返回可收窄的值。 | [OC 往返示例](../examples/json.xts) · [语义与查找复杂度](spec.md#25-json-标准模块) · [专项验收](../bootstrap/verify_json.py) |
| 已实现 · 原生引用类 | 具名 `class`、`new`、构造器、字符串、数值、布尔字段和直接方法。引用经赋值和函数返回保留同一实例。 | `xtsc run examples/Counter.xts` 输出 42、41；类专项覆盖构造顺序、整程序与分模块编译、类型错误和分配区回收。[用例](../bootstrap/verify_classes.py) |
| 已实现 · 局部回收 | 可证明局部使用的小对象和数字文本使用栈存储，较长的局部拼接结果在块退出时释放。 | 覆盖循环分支、返回、集合保存、分模块缓存及 ASan/UBSan。 [示例](../examples/local-storage.xts) · [回收基准](../bootstrap/README.md#局部对象与字符串回收) |
| 已实现 · 具名组合 | 类按值保存可递归嵌套的纯数值和布尔记录，通过 `player.position.x` 访问。 | 对照传入坐标、字段快照和实例别名，检查内联布局、嵌套 JSON 与跨模块缓存失效。[玩家示例](../examples/player-position.xts) · [组合 ADR](adr/0004-composition.md) |
| 后续 · 引用对象能力 | 在原生引用类的基础上推进接口互操作、`std.clone(p)` 和运行期回收。克隆依赖稳定的实例身份，可空重载按现有的空值规则定义。 | 从 `.xts` 验证克隆实例有独立身份、回收符合原生生命周期约定，并验证 `std.clone(null)`。[克隆语义](spec.md#24-引用对象的显式克隆设计待实现) |
| 已实现 · 原生动态自有属性 | `v_object` 支持字符串键、读写、共享身份和 `Object.hasOwn`。属性值用带标签的 `v_value` 表达。 | 对照 Node 的可观察结果，核对整程序和分模块构建、循环引用回收和 C ABI 拒绝。[规格](spec.md#216-原生动态对象) · [验证](../bootstrap/verify_v_object.py) |
| 后续 · ECMAScript 对象操作 | 补按 ECMAScript 顺序枚举自有键、删除及属性描述符，再推进原型、动态数组和函数属性。 | 用相同语料对照 Node，覆盖整数键顺序、删除后重新插入、属性标志和原型链。 |
| 已实现 · 原生 TCP | `net` 在 macOS arm64 提供同步 IPv4 监听、连接、接受连接和字节收发。 | 回环验证读写、EOF、拒绝连接、对端重置和失效句柄。C 回调重入验证缓冲区和退出清理。[回环示例](../examples/net-loopback.xts) · [TCP 专项](../bootstrap/verify_net.py) |
| 已实现 · 原生函数值 | 无捕获箭头函数、具名 `fn` 作值和 `(value: i32) => i32` 函数类型，支持跨模块传递和调用。 | 验证 `const cb = () => { ... }; cb();`、回调参数、重载选择、求值顺序、C ABI 拒绝和分模块缓存。[回调示例](../examples/callbacks.xts) · [专项](../bootstrap/verify_functions.py) |
| 已实现 · 具名函数类型与只读函数字段 | 给同步函数签名命名，将函数值作为具名记录的只读字段初始化和调用。 | KV 的内存与快照存储通过同一 `Store` 接口注入，核对跨模块别名、闭包复制、间接调用顺序和增量构建。[用例](../examples/callable-records.xts) · [专项](../bootstrap/verify_callable_records.py) |
| 已实现 · 闭包捕获 | 箭头可捕获共享绑定并逃逸创建函数。当前由最外层原生入口批量回收。 | 覆盖多个闭包共享绑定、离开作用域后调用、循环体重复声明、多层转发和原生入口回收。[闭包示例](../examples/closures.xts) · [专项](../bootstrap/verify_functions.py) |
| 后续 · 闭包寿命 | 评估长驻入口的细粒度回收，以及跨原生 ABI 回调的调用约定。 | 验证循环中短寿命闭包释放、跨边界调用、长期句柄的所有权和释放顺序。 |
| 已实现 · 原生 UDP | `net` 在 macOS arm64 提供同步 IPv4 UDP 绑定、发送和接收，返回来源和截断信息。 | 验证独立系统对端、空报文、失效句柄和截断后读取下一条报文。[UDP 回环](../examples/net-udp-loopback.xts) · [专项](../bootstrap/verify_udp.py) |
| 已实现 · IPv6 TCP | `net.ipv6` 与 TCP 监听、连接重载支持同步 IPv6。IPv6 套接字只接收 IPv6 连接。 | 在 `::1` 验证双向收发、EOF、独立系统对端和非法地址，再回归 IPv4 TCP、UDP。[IPv6 回环](../examples/net-ipv6-loopback.xts) · [专项](../bootstrap/verify_ipv6.py) |
| 已实现 · IPv6 UDP | `bindUdp`、`sendTo`、`receiveFrom`、`receiveFromInto` 和 `close` 支持 IPv6 套接字。接收结果的来源地址可直接用于回包。 | 在 `::1` 验证报文边界、跨地址族句柄校验、独立系统对端和入口清理。[IPv6 UDP 回环](../examples/net-udp-ipv6-loopback.xts) · [专项](../bootstrap/verify_udp_ipv6.py) |
| 已实现 · 异步 TCP 收发 | `net.readAsync` 和 `net.writeAsync` 等待已建立 TCP 流的就绪，使用固定字节数组。`os.join` 同时等待两个具名异步函数。 | 验证等待数据和发送缓冲区满时定时器都能触发，并检查部分读写、EOF 和关闭唤醒。[回环](../examples/net-async-loopback.xts) · [专项](../bootstrap/verify_async_tcp.py) |
| 已实现 · 异步 TCP 服务端 | 异步接受连接，固定 worker 数量限制活跃连接，读取可设超时。 | 一个客户端空闲时另一个正常收到回复，满载连接等待 worker 空出，空闲连接超时后关闭。[服务端示例](../examples/net-async-server.xts) · [专项](../bootstrap/verify_async_server.py) |
| 已实现 · 最小 HTTP/1.1 | `/health`、中文 `/hello`、带长度上限的二进制 `POST /echo`。请求头和正文共享读取截止时间，每连接最多顺序处理 16 个请求。 | 通过顺序复用、流水线边界、空闲和半包超时、7 字节短写及多客户端验收。[示例](../examples/http-health-server.xts) · [专项](../bootstrap/verify_http_health.py) |
| 已实现 · 异步写入截止 | `net.writeAsync` 支持单次写入超时，HTTP 响应头和正文共用两秒写入预算。 | 真正的发送背压触发超时，验证健康连接仍能回包，慢读连接关闭后 worker 恢复接入。[专项](../bootstrap/verify_http_health.py) |
| 已实现 · HTTP 公共入口 | `http.createServer` 运行用户回调。`await http.fetch` 通过系统 libcurl multi 获取 HTTP 或 HTTPS 文本，等待时允许事件循环处理其他请求与定时器。 | 验证可复用服务端、短写、客户端超时、UTF-8、同循环并发、普通与增量构建和实际 VS Code 补全。[规格](spec.md#http-服务端与客户端入口) · [客户端专项](../bootstrap/verify_http_fetch.py) |
| 已实现 · HTTP 分块上传 | `POST /echo` 支持分块二进制正文、扩展和尾部字段，解码正文上限为 16 KiB。 | 核对分段、慢客户端与其他连接并发、正文上限、短写和持久连接边界。[专项](../bootstrap/verify_http_health.py) |
| 已实现 · HTTP 应用正文 | `http.createServerWithBody` 把读完的正文借给同步回调。内存键值服务用 `strings.decodeUtf8` 处理 `PUT` 正文，并用 `GET` 读回。 | 固定长度和分块请求均通过回环测试，覆盖中文、非法 UTF-8、连接复用及普通和增量构建的持续覆写。[示例](../examples/http-kv-server.xts) · [专项](../bootstrap/verify_http_kv.py) |
| 已实现 · 键值快照 | `http-kv-server.xts --snapshot` 用稳定的键插入顺序保存 JSON，启动时校验并恢复 `kv.json`。 | 普通和真实增量构建均通过实际文件写入失败、原文件字节核对和进程重启恢复。[快照专项](../bootstrap/verify_http_kv_snapshot.py) |
| 已实现 · 官方 HTTP 路由 | 在 `http` 中注册方法和路径，使用路径参数和文本、JSON 响应构造。KV 示例复用官方路由。 | 验证 `HEAD`、`404`、带 `Allow` 的 `405`、分块正文、连接复用和真实增量构建。[路由示例](../examples/http-router-server.xts) · [专项](../bootstrap/verify_http_router.py) |
| 后续 · HTTP 和网络模块 | 异步主动连接。异步 UDP、独立 DNS、TLS、KCP 和 QUIC 按依赖推进。 | 验证本机互通、错误处理和资源回收。[模块分工](../work/work-17.md#模块划分) |
| 已实现 · 原生异步函数 | `async fn` 支持直接等待具名函数和 `os.sleep(ms)`。调用可跨 XTS 模块并返回标量，分支和循环体支持直接挂起。 | `xtsc run examples/async-functions.xts` 输出 `42`。专项覆盖跨模块、增量构建、跨挂起局部变量和一万层等待链。 [异步 ADR](adr/0006-native-async-runtime.md) · [专项](../bootstrap/verify_async.py) |
| 已实现 · 工作池并行 | `task.spawn` 提交具名同步计算，`await` 读取标量结果，句柄离开作用域且完成通知后回收任务帧。 | 双线程同时运行时，事件循环仍可推进定时器。固定并发的百万次提交验证存活帧和 RSS 平稳。入口退出前等待后台工作完成。[示例](../examples/task-spawn.xts) · [专项](../bootstrap/verify_task_spawn.py) |
| 已实现 · 可迁移定时任务 | `task.spawn` 接受仅以定时器挂起的具名 `async fn`。等待时归还线程，到期后恢复同一帧。 | 确定性测试分别在整程序和分模块构建中占用原 pthread，验证到期后从另一条线程执行续体。[异步 ADR](adr/0006-native-async-runtime.md) · [示例](../examples/task-async.xts) |
| 待推进 · 工作任务等待 I/O | 把一种真实 I/O 的就绪与超时接到工作池，并明确资源归属和取消顺序。 | 验证挂起释放线程、恢复一次和缓冲区安全回收。[异步 ADR](adr/0006-native-async-runtime.md) |

### 原生静态泛型

原生泛型在编译期确定类型参数、检查类型约束并单态化。AOT 产物使用具体的值布局和函数签名。同一构建中，具有相同声明和类型实参的实例应复用，并纳入分模块缓存。

具名泛型记录和判别联合已覆盖显式实例化、跨模块复用、普通与增量构建。`Request<T>`、`Option<T>` 和 `Result<T, E>` 共享具体布局和借用规则。`strings.parseInt` 已采用统一返回值。 [规格](spec.md#原生静态泛型与返回值) · [专项](../bootstrap/verify_generics.py)

同步具名函数已支持显式类型实参和从直接调用实参推导。HTTP 示例用 `pipe` 串起解码和校验，把成功正文交给类型化处理函数。相邻阶段类型不匹配时在调用处报错。 [函数规格](spec.md#静态泛型函数) · [HTTP 示例](../examples/http-typed-pipeline.xts)

#### 语言与 HTTP 待办

普通缺值统一用 `T | null`，调用方可省略的参数继续用 `value?: T`。`Result<T, E>` 用布尔 `ok` 收窄成功或失败。`if const` 支持把临时结果限制在一次分支中。仅需区分缺失和显式 `null` 的接口再用现有 `Option<T>`。结果构造器、unit、模式绑定和错误传播简写等待实际接口需求。 [语言规格](spec.md#原生静态泛型与返回值)

- [x] 用现有语法跑通 header、query、guard 和正文校验。查找返回可空值，鉴权和验证失败由 `Result` 传递，失败阶段短路。 [示例](../examples/http-typed-pipeline.xts) · [验收](../bootstrap/verify_http_request_pipeline.py)
- [x] 实现独立的 `jwt` 标准库，用 HS256 验证自有服务签发的访问令牌，并接入 HTTP guard。 [JWT 首版](#jwt-首版)
- [ ] 加入解密管道用例，覆盖解密失败、解密后校验失败和借用边界。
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
| 两套编译器和编辑器 | 扩展 0.1.45 默认优先选择 PATH 中的编译器，再查找工作区 release 和 debug 构建。Rust 工作区构建提供常驻检查，v59 r2 使用单次原生检查。 | 交付新语法时，用同一份正反例核对终端、默认编辑器和候选编译器，并记录实际路径。常驻检查移植单独排期。[选择顺序](../editors/vscode/diagnostics.js#L153) |
| 暂时的语言和标准库写法 | `listDirectory` 使用 `Ptr<u8>` 和容量，因为当前无法从本地数组构造可写切片。多个结果类型手写标签联合；类型种类的整数编码也同时出现在解析器、检查器和 C 发射器中。 | 二态结果逐步迁移到通用 `Result<T, E>`。安全切片入口与内部类型编号的统一表示单独排期。当前遇到实际的借用、越界或前后端不一致问题，按正确性缺陷修复。[目录接口](../stdlib/fs.xts#L617) · [类型编号](../compiler/check_types.xts#L8) |
| 平台与构建 | 标准库文件实现直接读取 Darwin arm64 的 `stat` 字段偏移。C11/Clang 后端已经支持本机自举。 | 当前按 macOS arm64 标注实现范围。接入第二个平台时收拢平台布局并交叉验收；更换代码生成后端需要端到端构建数据支持。[文件布局](../stdlib/fs.xts) · [构建实验](../work/work-1.md#同一-apple-clang-的两种入口) |

走入口分配区的对象在最外层原生入口返回时批量释放。类专项分别计量 8193 个实例的入口回收，以及局部对象与临时文本的循环内回收。按可达性回收与长期持有的对象另行设计。[对象分配区](../src/runtime/objects.c) · [类专项](../bootstrap/verify_classes.py)

相等运算符的拼写、裸指针地址 API 的命名和 `unsafe` 块的表面语法可在 0.2.0 发布后一起复审。实例身份和裸指针地址的含义可以分别通过原生用例验证。TS 迁移继续挂起。

## TypeScript 迁移与 JS 包兼容

已有 TypeScript 子集可通过 `xtsc run --source=ts` 调用。适配器将 TS 的 `function` 转成 XTS 的 `fn`。扩大子集时，以 Node 对照验证项目、顶层执行、共享引用及异常行为。[普通类样例](../examples/typescript-compatibility/convert/classes.ts) · [对象别名样例](../examples/typescript-compatibility/runtime/record-aliasing.ts)

TypeScript 重载迁移后续覆盖 `typeof` 分支特化、运行时 `undefined`、执行分支和副作用。JS/npm 包按现有规格通过显式适配器运行。首个包样例使用 balanced-match，覆盖同一进程连续调用、包抛错和子进程退出，再扩展到 ESM 和 Node-API。[包基线](../examples/typescript-compatibility/packages/README.md) · [npm 适配规格](spec.md#5-npm-兼容)

## 并行推进的编译器与发布工作

- **局部分配与栈帧。** v36 已把作用域回收用于可证明局部使用的小对象和文本。后续测量短期 Map 的反复扩容，以及静态调用图能否省掉无需分配的入口保护。对大型按值数组和记录另测跨模块拷贝与栈帧。以分配次数、栈帧大小、峰值 RSS、构建时延和回调及 FFI 寿命用例验收。[局部存储对照](../target/benchmarks/v36-local-storage/comparison.json) · [栈探针](../target/benchmarks/v33-stack/probe.xts)
- **构建性能。** 在 v17 重测 1 万行、52 模块样本，保留真实预处理、链接和干净构建产物对照。无改动、私有编辑分别以 p95 ≤ 100 ms、≤ 300 ms 为目标。此前 Clang 入口实验使用较早的自举包，不能充当 v17 基线。另按规格度量运行速度和发布体积，包括与同语义 C 的对照、最小 CLI 的 strip 后体积及依赖。[构建实验](../work/work-1.md#同一-apple-clang-的两种入口) · [性能目标](spec.md#6-验收)
- **本机自举走向正式发布。** 在干净 macOS arm64 宿主和隔离 CI 分别验证自举与恢复，补固定 seed 的诊断对照、1 万和 10 万行基准，以及从上版 stage2 开始的连续两次发布。M5 要求常规构建、测试和发布均无需重编 Rust。编辑器当前由 Rust release 提供常驻检查，移植到 XTS 驱动时，对照单次检查的 JSON 和实测时延。[自举 ADR](adr/0001-self-hosting.md#发布门禁) · [编辑器 ADR](adr/0003-incremental-editor-check.md)
- **原生互操作。** macOS 已能生成动态库并由 C 客户端加载。XTS 主动加载库、静态库链接验收、Linux `.so`、Windows `.lib/.dll` 及带操作数的内联汇编分别需要相应 ABI 和目标平台测试。[原生调用规格](spec.md#4-原生调用与加载)

每轮可执行工具变更按人类计划请其他 work 独立复核，验收后更新全局安装，并从仓库外运行代表性样例。[协作计划](../work/plan.md)

### ECS 装饰器提案（讨论中）

`@reflect([std.ecs])` 是候选写法。建议按以下顺序验证这个设计。

1. 先提供显式的 world API。以位置组件为例，`world.spawn(Position, { x: 0, y: 0 })` 创建一个实体并返回句柄。连续调用两次产生两个实体，即使坐标相等。复制句柄后，两份句柄指向同一实体。这里的 API 是设计示意。
2. 让 world 管理组件存储、迁移和释放。句柄要能识别所属 world 和已回收的实体。可按组件组合分组存储，用实际遍历性能决定布局。
3. 出现需要共享类型元数据的第二个使用场景后，再决定是否引入 `@reflect([...])`。装饰器仅描述类型，实例在显式加入某个 world 时才由它管理。普通引用类、`std.clone` 与 ECS 的交互另行定义。
