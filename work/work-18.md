# work-18：长驻回收、strings 与门禁分层

**状态** 已交付 · 2026-12-10

## 目标

1. 为异步长驻入口增加安全点回收，让回调和协程任务结束后可回收的分配不再等到入口返回。
2. 新增 `strings` 基础模块，先交付不依赖可增长数组的文本接口。
3. 把门禁分成内环快速检查和冻结完整检查，互相独立的套件并行执行。

## 分工

- work-18（主线程）：运行时回收、对照程序与 HTTP 长时间运行验收、最终集成、自举和安装。
- strings：`strings` 模块、运行库、内置声明、补全、示例和验收。
- gate：门禁分层与并行验收脚本。
- soak：分配型 HTTP 示例与 RSS 长时间运行脚本。

## 验收

- 200 万次跨函数字符串分配的峰值 RSS 从 228.69 MiB 降到有界水平。
- 分配型 HTTP 服务在长时间请求下 RSS 保持平稳。
- `strings` 示例与验收通过，旧模块行为不变。
- 快速门禁明显快于完整门禁，完整门禁结果不变。
- `cargo fmt --check`、`cargo test`、`cargo clippy --all-targets -- -D warnings`、自举候选和编辑器测试通过。
- 完成后安装全局编译器和扩展，并记录版本与验收。

## 约束

- 工作目录不是 Git 仓库，不初始化、不提交。
- 不覆盖其他线程的改动，日志追加到 `work/talk.md`。
- 回收只在安全点触发，不改变编译器批处理路径的语义和性能。

## 交付记录

事件循环入口加入保守回收。分配超过 4 MiB 阈值时，从当前栈、寄存器、活动协程帧和集合缓冲区出发标记，回收不可达的字符串块、对象块和集合桶。批处理入口不设置回收上下文，编译器自身的构建路径保持原有分配区语义和性能。拆分构建由首个单元持有隐藏的线程局部状态，整程序构建把它留在单一翻译单元内，动态库导出符号保持不变。

验收结果：

- 200 万次跨函数字符串分配的峰值 RSS 从 68.9 MiB 降到 7.4 MiB，输出与改造前一致。
- 4 万次请求的分配型 HTTP 服务峰值 RSS 为 7.19 MiB，相对预热基线增长 4.08 MiB，低于 8 MiB 阈值。改造前同样负载为 107.66 MiB，增长 104.58 MiB。
- 固定 seed 与 v59 r2 两条引导链的 stage2/stage3 一致，SHA-256 为 `72754cad36ed7d063fe3ff93228ff6877594714b26556ec5d454044671f21a89`。
- 完整门禁 39/39 通过，`cargo fmt --check`、`cargo test`、`cargo clippy --all-targets -- -D warnings` 和 59 项编辑器测试通过。
- 已安装全局 `work-18-v60-gc-r10-candidate-a58530699533`，仓库外验证 `strings` 示例可构建运行。

同轮交付的 `strings` 模块见 [work-18-strings](work-18-strings.md)，门禁分层见 [work-18-gate](work-18-gate.md)，HTTP 长驻验收见 [work-18-soak](work-18-soak.md)。

## 已知限制

- 回收只在事件循环运行期间触发，普通批处理入口仍在退出时统一释放。
- 标记是保守的，栈或寄存器中残留的整数若与堆地址重合，会延长个别分配的生命周期。
- 回收器扫描整段活动栈，栈很深或活动对象很多时会有停顿，尚未做分代或并发回收。
- 用户泛型、可增长数组和 Map/Set 遍历仍未实现。

## v61 审查修复

分模块构建由入口单元提供回收函数，其他模块的字符串和对象分配纳入同一预算。集合桶的登记链移出保守扫描区，桶内引用能保留所属对象块。分配预算计入桶和登记的大小，删除时清除空槽中的旧引用。同步局部集合直接替换桶。 `strings` 的原生实现使用内部链接，编译器只为实际使用的文本函数发射所需运行库。

冻结候选与恢复包的 93 个源文件摘要一致，四份 stage2/stage3 的 SHA-256 为 `f0c9ebf62a9708ca96155334cba4570071084e7fb6910459fb15fb5eb25f4e2d`。

独立复验测得 100 万次跨模块分配在普通和真实增量构建中峰值 RSS 约 7.1 MiB。50 万次丢弃 Map 测得约 7 MiB。同步 Release 对照先分配 10 万个跨函数 Map，再计时 10 万次局部 Map 构造与写入，五次中位数为 v59 r2 的 2.493 ms、v60 r10 的 1203.252 ms 和 v61 的 2.514 ms。

完整候选门禁新增 `strings`、`gc` 和 `http_soak`。两个编译阶段分别验证文本跨产物链接、真实模块缓存与回收。HTTP 专项对普通和增量构建做回环压力并逐字节核对正文。ASan/UBSan 回收专项使用真实栈，启用 ASan 假栈时沿用入口分配区。

最终 42 项门禁通过，套件用时 271.937 秒，编辑器 59 项通过。普通和增量 HTTP 各通过 10,000 次请求，峰值 RSS 均为 7.23 MiB，相对预热增长 4.12 MiB。已全局安装 v61 并核对 93 个安装源文件的摘要。仓库外 `strings` 和异步定时器示例均实际编译三个模块对象并运行成功。 [最终验收](../target/self-host/work-18-v61-acceptance-r2.json) · [装机验收](../target/self-host/work-18-v61-installed.json)

## v62 HTTP 正文与键值服务

`http.createServerWithBody` 将最多 16 KiB 的已解码正文作为只读切片交给同步处理函数。首部和正文共用两秒读取预算，已读取的下一条请求留在当前连接内。`strings.decodeUtf8` 返回可独立持有的字符串，范围重载可直接解码首部中的路径片段。内存键值示例使用 `Map<string, string>`，接受 `PUT /kv/<key>` 并用 `GET` 读回，进程退出后数据随之释放。[HTTP 规格](../docs/spec.md#http-服务端与客户端入口) · [示例](../examples/http-kv-server.xts)

分工由主线程负责 HTTP 和冻结集成，`v62_utf8` 负责字符串解码、共享 C 运行库和文本专项，`next_service_slice` 负责 KV 示例和回环验收，`v62_editor` 负责编辑器协议回归和规格。正文借用、分帧和 KV 用例经两个独立工作线程复核，补入带非空正文的 GET 及新入口回显用例。HTTP 内置模块使用私有受检切片视图，产品语法和扩展运行代码沿用 v61。

从 v61 与固定 `seed-v3-switch` 分别引导。95 个源文件的源码树摘要为 `7fcf612f6363accbf98317803596525f1d7cf72fbbb6a7cda46f3acf7222caf8`，两条路径的四份 stage2/stage3 摘要均为 `f4f396e0cb89815f54956d964abab64188e5a9df006fe82ba1913dc71bc0d9e8`。[候选](../target/self-host/work-18-v62-candidate/report.json) · [恢复包](../target/self-host/work-18-v62-recovery/report.json)

2026-12-11 交付。43 项完整门禁耗时 218.167 秒，编辑器 61 项全部通过。两代编译器分别在普通和增量模式进行 8,000 次约 4 KiB 同键覆写，每组峰值 RSS 为 7.50–7.52 MiB。两种正文分帧的 0、4 和 16,384 字节回显也均通过。VS Code 0.1.45 的新接口补全和跳转经协议测试，真实窗口未复验。[完整门禁](../target/self-host/work-18-v62-acceptance.json)

已全局安装 `work-18-v62-candidate-7fcf612f6363`，核对实际启动路径、编译器摘要和 95 个安装源文件。仓库外以全局 `xtsc` 检查、构建并运行 KV 回环，冷增量编译 8 个模块对象，第二次构建命中 8 个。[装机验收](../target/self-host/work-18-v62-installed.json)

## v63 键值快照与重启恢复

现有键值示例接受 `--snapshot`，从当前目录的 `kv.json` 恢复并在每次 `PUT` 时保存。快照是按键插入顺序编码的 JSON 对象，上限 64 个键、16 KiB 单值和 256 KiB 文件。无参数时使用内存模式。快照发布后才更新内存，文件读取或校验失败在监听前退出。同步保存面向单进程所有的快照目录。[使用说明](../README.md#standard-library) · [快照实现](../examples/http-kv-snapshot.xts)

`v63_bytes` 实现 UTF-8 编码、定长存储读取和前缀写入，`v63_acceptance` 负责持续写入与重启专项，`v63_review` 独立复核事务顺序、启动行为和缓冲区边界。限定文件大小的子进程触发实际暂存写失败。专项验证覆盖旧键和新增键均返回 500，磁盘字节和旧 GET 值保持，解除限制后重启读回旧值，同一载荷随后可成功保存并再次恢复。[专项](../bootstrap/verify_http_kv_snapshot.py)

v62 与固定 `seed-v3-switch` 双路径引导一致。96 个源文件的源码树摘要为 `76fbb6e0eaa1451a118c3bbb6ef65029e5af395068f60c6e9d72f55d4131d94d`。四份 stage2/stage3 摘要均为 `f4f396e0cb89815f54956d964abab64188e5a9df006fe82ba1913dc71bc0d9e8`，与 v62 编译器相同。新基线包含用例、标准库和运行库变更。[候选](../target/self-host/work-18-v63-candidate/report.json) · [恢复包](../target/self-host/work-18-v63-recovery/report.json)

2026-12-11 交付。首轮完整门禁发现编辑器用例仍预期旧版 `writeFile` 签名，已补齐 v63 两个文件重载和 UTF-8 编码签名的回归，v62 和 v63 的 61 项编辑器测试均通过。最终完整门禁 44 项耗时 250.180 秒。已全局安装 `work-18-v63-candidate-76fbb6e0eaa1`，仓库外复验快照写失败和重启，冷增量编译 11 个模块对象，热构建命中 11 个。VS Code 0.1.45 的补全经协议测试。[最终门禁](../target/self-host/work-18-v63-acceptance-r2.json) · [装机验收](../target/self-host/work-18-v63-installed.json)

## v64 官方 HTTP 路由

`http.router()`、`http.route()` 和 `http.serveRoutes()` 支持按方法和路径注册同步处理函数，复用已有 HTTP/1.1 正文、持久连接和超时机制。新接口提供单段路径参数、UTF-8 正文、文本和 JSON 响应，生成 `HEAD`、`404` 和带实际方法列表的 `405`。匹配按注册顺序逆序读取请求字节，分配只发生在用户主动解码参数等需要自有字符串的操作。KV 示例复用官方路由并保留已有快照事务语义。[规格](../docs/spec.md#http-应用路由) · [路由示例](../examples/http-router-server.xts) · [KV 示例](../examples/http-kv-server.xts)

`http_dispatch_api` 实现路由和路径参数，`http_framework_acceptance` 实现回环示例和构建验收，`http_framework_review` 负责 KV 迁移和独立复核。主线程负责兼容底层 HTTP 接口的响应编码、直接 ASCII 比较、编辑器回归和冻结交付。

从 v63 与固定 `seed-v3-switch` 双路径自举一致。97 个源文件的源码树摘要为 `5791dc1ec439336e266bec9e4ad0ce2043a222a6a51de090dca6515dc05d2572`，四份 stage2/stage3 摘要均为 `f4f396e0cb89815f54956d964abab64188e5a9df006fe82ba1913dc71bc0d9e8`。[候选](../target/self-host/work-18-v64-candidate/report.json) · [恢复包](../target/self-host/work-18-v64-recovery/report.json)

2026-12-11 交付。完整门禁 45 项耗时 208.053 秒，61 项编辑器回归全部通过。独立复核对照 576 种旧版响应首部，v63 与 v64 逐字节一致。自动 `405` 输出匹配路由的实际方法，应用用 `http.empty(405)` 自行返回的响应不带 `Allow`。已全局安装 `work-18-v64-candidate-5791dc1ec439`，仓库外以普通和真实增量构建复验路由。[最终门禁](../target/self-host/work-18-v64-acceptance.json) · [装机验收](../target/self-host/work-18-v64-installed.json)

## v65 字段简写和 HTTP 请求对象

`{ head, body }` 初始化同名字段，普通记录也能混用简写和显式字段。具名记录的 `readonly` 切片字段可随同步函数参数传递，`req.body.length` 和索引读取使用已有的边界检查。官方 HTTP 路由接受单个 `Request` 参数，执行同期借用。对象简写在 XTS 和 Rust 参考解析器均已覆盖，借用记录由 XTS 自举编译器实现。[独立示例](../examples/borrowed-request.xts) · [HTTP 示例](../examples/http-router-server.xts)

从 v64 与固定 `seed-v3-switch` 双路径引导。98 个源文件的源码树摘要为 `bccf71ed9fa691fb000ea33262b94c3bf30014c488b22abf5b26f51abf7a87f0`，四份 stage2/stage3 编译器摘要均为 `a91de576781d97b2a1aaad7eb780a8bc0224253f1804df382933b2d9cb4ca401`。独立复核覆盖同步调用、字段读取、跨模块增量编译及返回、捕获、异步和 C ABI 的拒绝路径。[借用专项](../bootstrap/verify_borrowed_records.py) · [候选](../target/self-host/work-18-v65-candidate/report.json) · [恢复包](../target/self-host/work-18-v65-recovery/report.json)

完整门禁 46 项耗时 258.797 秒，61 项编辑器测试零跳过。Rust 参考的 `cargo test --locked --offline` 通过。已全局安装 `work-18-v65-candidate-bccf71ed9fa6` 和 VS Code 0.1.46。仓库外核对了 VSIX 文件、两份请求示例的检查、简写示例输出 `3` 和路由签名的补全协议。真实编辑器窗口未复验。[最终门禁](../target/self-host/work-18-v65-acceptance.json) · [装机验收](../target/self-host/work-18-v65-installed.json)

## v66 原生动态对象

在原生语言、C 后端和可选链接的 C 运行库中加入 `v_object`。首版包含自有属性的读写、共享引用、`Object.hasOwn`、严格相等和 `v_value` 受检提取。运行库为小对象内联四个字段，之后通过保序数组和哈希索引扩容。Rust seed 用于引导新编译器。[规格](../docs/spec.md#216-原生动态对象) · [示例](../examples/v-object.xts)

前端、运行时和性能语料分工实现。独立审查复现了两处问题，调用被同名函数遮蔽的 `Object.hasOwn` 时类型表可能已扩容，局部模板字符串经 `.toString()` 装箱返回时可能悬空。分别更新接收者类型表引用和局部借用规则，并加入回归。回归覆盖跨模块动态签名、编译冷/热缓存、原生 ABI 拒绝、Node 结果对照和异步入口内的循环引用回收。[专项](../bootstrap/verify_v_object.py)

以 v65 和固定 `seed-v3-switch` 分别引导 101 个冻结输入。源码树 SHA-256 为 `ec5f2042834f1a53133c6fe534f65a2c43dc40576ee3dcbbf20bd62b046ff326`，两条链的 stage2/stage3 均为 `d0d4b0b7c4abe38af334cbae69c949f92ca0ecb6a66db6f95477e06c2b8b7703`。[候选](../target/self-host/work-18-v66-candidate/report.json) · [恢复](../target/self-host/work-18-v66-recovery/report.json)

旧可空测试原先要求独立使用 `undefined` 报错。更新后检查可选 `i32` 参数拒绝接收 `undefined`，候选二进制维持同一摘要。最终通过 47 项门禁，耗时 267.355 秒。63 项编辑器测试通过且零跳过。真实 VS Code 1.150.0 的隔离扩展宿主通过语法关联、`v_value` 类型提示、诊断和格式化，测试进程退出 0，隔离启动器由外层脚本结束。[完整门禁](../target/self-host/work-18-v66-acceptance-r2.json) · [真实扩展宿主](../target/self-host/work-18-v66-v-object-editor.json)

macOS arm64，Clang 22.1.6 `-O2`，相同三字段和校验和，每项七次采样。

| 指标 | 静态记录 | 静态引用类 | `v_object` |
| --- | ---: | ---: | ---: |
| 800 万次固定字段读改写，中位耗时 | 20.748 ms | 20.888 ms | 283.467 ms |
| 固定字段读改写，最高峰值 RSS | 1.66 MiB | 1.64 MiB | 1.64 MiB |
| 20 万次局部构造并读取，中位耗时 | 0.673 ms | 0.675 ms | 18.150 ms |
| 局部构造，最高峰值 RSS | 1.66 MiB | 1.64 MiB | 64.61 MiB |
| `strip -x` 后可执行文件 | 34,144 B | 50,768 B | 50,896 B |

局部静态类启用栈分配，静态字段可直接寻址。动态属性要按键查找并检查值标签，构造时还会分配对象和保留键。同步入口分配区持有这些对象直至退出。独立的异步入口专项覆盖 40 万组短命循环引用和仍可达的对象，两代编译器的普通和分模块运行在 7.05 MiB 以内。[基准脚本](../bootstrap/bench_v_object.py) · [逐次测量数据](../target/self-host/work-18-v66-v-object-benchmark.json)

2026-12-11 已全局安装 `work-18-v66-candidate-ec5f2042834f` 和 VS Code 0.1.47。装机验收核对 101 个源码资源和 10 个扩展文件。仓库外检查并运行示例，输出 `42 XTS 完成`，冷增量编译 2 个模块对象，热构建命中 2 个。[装机验收](../target/self-host/work-18-v66-installed.json) · [VSIX](../dist/static-ts-vscode-0.1.47.vsix)

## v67 具名函数类型与只读函数字段

同步函数类型可以命名、导出、导入和转发，按展开后的签名匹配。具名记录支持只读函数字段和成员调用。KV 用 `Store` 将内存和快照实现注入同一套路由，保留失败事务及重启恢复行为。别名解析、后端和示例由独立工作线程分别实现和复核。[用例](../examples/callable-records.xts) · [KV 示例](../examples/http-kv-server.xts)

本轮先以 v65 隔离开发，随后叠加到已验收并全局安装的 `v_object` v66。从 v66 与固定 seed 分别引导。102 个源文件的源码树摘要为 `2a3117580ab96ec480cf8831764fc93bea653f07f4d17acb216d847bdf92534a`，四份 stage2/stage3 编译器摘要均为 `1974123aac62b0a47c6fb9ee8f34b770824bfcee910a8fb8b77fb8a4e5a41af9`。专项复核覆盖透明别名、函数成员的求值顺序、含闭包记录的复制和 C ABI 边界。[候选](../target/self-host/work-18-v67-candidate/report.json) · [恢复包](../target/self-host/work-18-v67-recovery/report.json)

完整门禁 48 项耗时 257.580 秒，63 项编辑器测试零跳过。已全局安装 v67 与 VS Code 0.1.48 并同步工作区。仓库外运行函数字段示例得到 `42`，KV 在冷增量编译 11 个模块后全部热命中，快照失败后的重启恢复复验通过。编辑器验收覆盖编译器协议与安装包内容。[最终门禁](../target/self-host/work-18-v67-acceptance.json) · [装机验收](../target/self-host/work-18-v67-installed.json)

## v68 动态对象性能

对 v66 生成的 C 做消融，800 万次固定字段读改写中，启用编译期键哈希和静态键复用，使中位耗时从 298.685 ms 降到 131.434 ms。把 20 万次局部构造改成静态插槽模型后，确认可以消去对象分配。随后在编译器中复用现有逃逸分析，限定为同步函数、1–4 个不同字段的 `const v_object` 字面量，并且只通过点号读写已有字段。运行时入口支持编译期键哈希与静态 UTF-16 键，分模块的值转换可直接内联。值标签检查、求值顺序、任意字符串键的内容匹配和 GC 语义都有专门回归。[消融报告](../target/self-host/work-18-v66-perf-probe/ablation-whole.json) · [专项](../bootstrap/verify_v_object.py)

以 v67 快照叠加 `compiler/codegen.xts` 和 `src/runtime/v_object.c/.h`，共 102 个冻结输入。从 v67 与固定 `seed-v3-switch` 分别引导，源码树 SHA-256 为 `7aeb271a6885a7b3e2b2571abcb252aa35b9dfd05126ebf561c0cad76eddd585`，两条链的 stage2/stage3 均为 `4e8f4a2824c61a4226540520077a84c64400d626e3aa5c1c91c7c8bdb46f3dbb`。[候选](../target/self-host/work-18-v68-v-object-candidate/report.json) · [恢复](../target/self-host/work-18-v68-v-object-recovery/report.json)

首轮 48 项门禁和 63 项编辑器测试通过。整程序 A/B 和汇编复核发现，Clang 在局部数值赋值时保留了一次字符串持有函数调用，分模块构建则成功消除了调用。r2 在 C 后端按原始类型发射局部赋值，仅对字符串和类型仍为 `v_value` 的值保留字符串寿命处理。最终候选的源码树摘要为 `68d69d8bbfed0a5ed883b56caae07ca973254900023668b2aa0fc93eea0fe84d`，两条链的四份 stage2/stage3 摘要均为 `bd55439637cf68188838e551daa796bc21a0d6c144228b3a807c45777f8b8c3f`。[首轮门禁](../target/self-host/work-18-v68-v-object-acceptance.json) · [r2 候选](../target/self-host/work-18-v68-v-object-r2-candidate/report.json) · [r2 恢复](../target/self-host/work-18-v68-v-object-r2-recovery/report.json)

### r2 性能

macOS arm64，Clang 22.1.6 `-O2`。v66 与 r2 轮换七次，逐次核对校验和。表中静态列为 r2 记录和引用类的中位耗时范围。

| 工作负载 | 构建 | v66 | r2 | 静态 |
| --- | --- | ---: | ---: | ---: |
| 800 万次局部读改写 | 整程序 | 283.854 ms | 20.555 ms | 20.817–20.879 ms |
| 800 万次局部读改写 | 分模块 | 288.297 ms | 21.221 ms | 20.720–20.982 ms |
| 20 万次局部构造并读取 | 整程序 | 16.551 ms | 0.622 ms | 0.593 ms |
| 20 万次局部构造并读取 | 分模块 | 17.826 ms | 0.593 ms | 0.594–0.609 ms |
| 800 万次跨模块读改写 | 整程序 | 289.514 ms | 128.594 ms | 20.823–20.938 ms |
| 800 万次跨模块读改写 | 分模块 | 414.695 ms | 170.841 ms | 21.010–21.218 ms |

局部构造的峰值 RSS 从 64.62 MiB 降至 1.66 MiB。该负载由编译器省去局部对象分配。跨模块固定键用例仍执行真实动态查找和标签检查，r2 分别加速 2.25 倍与 2.43 倍。[复现命令](../bootstrap/README.md#动态对象与静态类型基准) · [整程序原始数据](../target/self-host/work-18-v68-v-object-r2-benchmark.json) · [分模块原始数据](../target/self-host/work-18-v68-v-object-r2-benchmark-incremental.json)

2026-12-11 已全局安装 v68 r2。48 项完整门禁和 63 项编辑器测试全部通过。回归覆盖哈希碰撞、换序布局、扩容、字符串逃逸及 GC 保活。仓库外核对 102 个安装资源，动态示例输出 `42 XTS 完成`，局部对象峰值 RSS 为 1.64 MiB，冷分模块构建编译两个模块对象，热构建命中两个。生成的局部数值循环直接使用局部槽。[完整门禁](../target/self-host/work-18-v68-v-object-r2-acceptance.json) · [装机验收](../target/self-host/work-18-v68-v-object-r2-installed.json)

随后全局切换到 v69 泛型候选。v69 冻结源码包含同一份 r2 动态对象优化。仓库外使用全局 v69 重跑 20 万次局部读写用例，校验和一致，峰值 RSS 为 1.66 MiB，生成 C 直接访问局部槽。[v69 工作记录](work-2.md#2026-12-11--v69-原生静态泛型与统一返回值) · [v69 完整门禁](../target/self-host/work-2-v69-generics-acceptance.json)

## v71 M:N 调度原型

以 v70 为基线，新增固定数量的 pthread 工作线程、共享 FIFO 和单调定时器堆。一次作用域运行接受一批调用方持有的帧。回调返回后，调度器处理完成、让出或休眠，帧恢复时可换线程。两个调度作用域争用同一帧时拒绝第二次提交。部分线程启动失败时回收已建线程，用户回调尚未开始执行。[运行时](../src/runtime/task_scheduler.c) · [异步 ADR](../docs/adr/0006-native-async-runtime.md#mn-调度原型)

XTS 示例每批运行 24 个任务，各任务的数值计算由 XTS 导出函数提供，C 适配器保存三段任务状态和统计实际 pthread 身份。1 线程和 4 线程的校验和都为 `773341`。专项强制占住原工作线程，验证定时器到期后从另一条线程继续。ASan/UBSan、ThreadSanitizer 和部分线程创建故障注入通过。语言级任务句柄、编译器生成的跨线程帧、I/O 完成及取消是下一段的集成范围。[示例](../examples/task-scheduler/README.md) · [专项](../bootstrap/verify_task_scheduler.py)

Clang 22.1.6 `-O2` 的七次交错采样中，64 个任务各执行 8 个计算阶段，共 67,108,864 次迭代。1、2、4 个工作线程的中位耗时分别为 130.81、66.94、36.04 ms，四线程为 3.63 倍。另测 4 线程同时挂起 10,000 个 500 ms 定时器，峰值 RSS 为 2.625 MiB，p99 超期 1.770 ms。这两项测量使用手写 C 帧，XTS 示例单独验证跨 ABI 执行和校验和。[原始报告](../target/task-scheduler-prototype.json) · [Sanitizer 报告](../target/task-scheduler-prototype-sanitized.json)

双路径以 v70 和固定 seed 引导同一份 108 文件输入。源码树 SHA-256 为 `c7810397789ffd01de693c54bda6d4a136a4606f9128832a180ca6faaa46a009`，四份 stage2/stage3 为 `aa1726a3f33dc9fc16d032c8d8eeb10fb9acf0e25afe7e6ba89251afc1bdab2a`，编译器机器码沿用 v70。用冻结候选的 stage2 与恢复包的 stage3 重跑 XTS 样例，分别观察到 24 和 23 个任务切换线程，两次均核对校验和。测试源码和运行库摘要与原型测量报告匹配。[候选](../target/self-host/work-18-v71-mn-prototype-candidate/report.json) · [恢复](../target/self-host/work-18-v71-mn-prototype-recovery/report.json)

2026-12-11 全局安装 `work-18-v71-mn-prototype-candidate-c7810397789f`。51 项完整门禁耗时 237.879 秒，67 项编辑器测试通过。已逐文件核对 108 个安装资源，并从仓库外运行安装资源上的 XTS 示例。1 个工作线程时 0 个任务迁移，4 个工作线程的一次运行中 24 个任务迁移，两次校验和均为 `773341`。[门禁](../target/self-host/work-18-v71-mn-prototype-acceptance.json) · [装机](../target/self-host/work-18-v71-mn-prototype-installed.json)

## v73 语言级并行计算

`task.spawn(worker, ...args)` 在异步函数中把按值求值的标量参数提交到 pthread 池。编译器推导局部 `Task<T>` 并生成执行同步函数的任务帧。`await` 通过原事件循环读取结果，重复等待读取同一份结果。入口收尾会等待已提交任务。首版回调运行到返回，任务帧随异步入口一起释放。待继续处理长驻入口的任务帧回收及工作线程上的可挂起帧。[规格](../docs/spec.md#提交并行计算任务) · [示例](../examples/task-spawn.xts)

v73 从 v72 冻结源码叠加 13 个任务相关文件，保留 `if const` 和 `Result` 的布尔 `.ok` 收窄，通过 v71 和固定 `seed-v3-switch` 分别引导。113 个源文件的源码树 SHA-256 为 `d58598764d3325b14065cedd9477884d604a169ca931e2cd785dd26066f7c7cb`，四份 stage2/stage3 SHA-256 均为 `babc9eaf713221b3f5cdebf545049eb2b712246f9463ef8769da9bd9e085bcb7`。[候选](../target/self-host/work-18-v73-task-spawn-candidate/report.json) · [恢复](../target/self-host/work-18-v73-task-spawn-recovery/report.json)

独立复核覆盖完成状态的 release/acquire、通知和帧的存活、线程启动失败以及循环关闭顺序。整程序和分模块的 C 运行时通过 ASan/UBSan 与 ThreadSanitizer。候选两代均通过任务专项，覆盖跨模块普通与增量构建、推导提示、两条真实 pthread 同时工作、两条线程都被占用时的定时器进度和未等待任务收尾。[专项](../bootstrap/verify_task_spawn.py)

在 macOS arm64 的开发版实验中，同一个 Release 可执行文件运行 32 个计算任务，共 67,108,864 次整数迭代。七次交错采样均校对同一个校验和。1、2、4 条线程的端到端中位耗时分别为 240.93、126.81、74.63 ms，四线程为单线程的 3.23 倍。此结果对应计算密集负载。[原始数据](../target/work-18-task-dev/task-spawn-cpu-benchmark.json)

完整门禁 53 项通过，6 路并行耗时 253.895 秒。编辑器 71 项全过，真实隔离 VS Code 1.150.0 宿主验证 `task.` 别名补全、`Task<i32>` 推导、格式化保存、参数诊断及保留的 `if const` 片段。已从 v72 切换到全局 v73 与 VS Code 0.1.52，逐项核对 113 个安装源码和 10 个扩展文件。仓库外示例输出 `500000500000`，增量构建冷编译 4 个模块，热命中 4 个。v72 代表例继续输出 `42` 与 `parse error 2`。[完整门禁](../target/self-host/work-18-v73-task-spawn-acceptance.json) · [编辑器验收](../target/self-host/work-18-v73-task-spawn-editor.json) · [装机验收](../target/self-host/work-18-v73-task-spawn-installed.json) · [VSIX](../dist/static-ts-vscode-0.1.52.vsix)

## v75 任务帧随作用域回收

从 v74 HTTP 请求候选冻结的 113 个文件出发，只叠加 `compiler/codegen.xts` 与任务运行时、调度器的四个 C 文件。编译器在正常离开作用域、提前返回和循环跳转时释放任务句柄，独立提交后立即释放句柄。调度器在用完帧并发布完成通知后释放自己的所有权，最后一方释放时回收帧。异步入口仍会等待未显式等待的任务完成，失败时也会收回尚存的句柄。保留作用域内重复 `await` 的语义。[规格](../docs/spec.md#提交并行计算任务) · [运行时](../src/runtime/parallel_task.c)

从 v74 和固定 `seed-v3-switch` 分别引导，源码树 SHA-256 为 `e13739daa3d0e80ee2285180c3c23a6cb9bc1e0b58be839a68527bc8fd353405`，四份 stage2/stage3 SHA-256 均为 `8dee89b73be6a971258894fb487bc80d534f21579de3f05d2d7363ee6d87879c`。[候选](../target/self-host/work-18-v75-task-lifetime-candidate/report.json) · [恢复](../target/self-host/work-18-v75-task-lifetime-recovery/report.json)

同一份固定四路并发的负载中，v73 提交 10 万次保留 10 万个帧，峰值 RSS 约 11.0 MiB，提交 100 万次保留 100 万个帧，峰值 RSS 为 94.05 MiB。v75 的 10 万次提交峰值为 5 个帧和 1.77–1.80 MiB，100 万次提交峰值为 5–6 个帧和 1.80–1.81 MiB。两代编译器均校对结果和退出时零存活帧。专项另验提前返回、循环跳转、句柄遮蔽、分模块和分配失败。作用域、负载及真正的多线程收尾用例共通过 18 轮 ASan/UBSan 或 TSan 检查。独立复核覆盖调度失败、循环收尾顺序及保留重复等待。[v73 对照](../target/work-18-task-dev/task-frame-retained.json) · [v75 数据](../target/self-host/work-18-v75-task-lifetime-memory.json) · [Sanitizer](../target/work-18-task-dev/task-frame-sanitizers.json)

v75 已全局安装。54 项完整门禁在 6 路并行下耗时 192.781 秒，VS Code 0.1.52 的 71 项回归零跳过。安装后核对 113 个资源，仓库外运行任务示例得到 `500000500000`，冷编译四个模块，热构建全部命中。安装包两代的普通和增量 HTTP 构建均通过首部、查询、守卫及类型化正文回环。[完整门禁](../target/self-host/work-18-v75-task-lifetime-acceptance.json) · [装机](../target/self-host/work-18-v75-task-lifetime-installed.json)

## v76 可挂起的定时工作任务

`task.spawn` 接受具名 `async fn`。标量参数按值传递，帧保存挂起位置和跨挂起的标量局部。当前支持 `await os.sleep(...)`，定时截止由持久工作池的单调时钟堆处理。工作线程在等待期间可以执行其他任务，截止后任一空闲线程都可恢复。普通 `await worker(...)` 继续走事件循环。调度器登记定时器失败时收尾已接受任务，入口可在关闭工作池后报告独立提交的失败。[规格](../docs/spec.md#提交并行计算任务) · [示例](../examples/task-async.xts) · [ADR](../docs/adr/0006-native-async-runtime.md#可挂起的工作任务)

v75 和固定 `seed-v3-switch` 分别引导同一 114 文件快照。源码树 SHA-256 为 `4918bfe76e2b6a887a9fe55bc3b098575c0d129b710b33819e55b353537cfdce`，四份 stage2/stage3 SHA-256 均为 `97a04744ca3f2b255267257f6cafd242779200162cfa2d31d484224be37cb68d`。独立冻结的源与测试覆盖本轮任务变更。[候选](../target/self-host/work-18-v76-task-async-candidate/report.json) · [恢复](../target/self-host/work-18-v76-task-async-recovery/report.json)

专项用三个任务和两个工作线程握手，强制原 pthread 在目标挂起后执行阻塞探针，验证另一条线程在截止时间后继续同一 XTS 任务。两代编译器均通过整程序、冷热分模块、重复等待、同函数直接等待和未等待任务失败返回 70 的回归。旧同步四路百万任务仍只出现 5–6 个峰值存活帧。本轮独立复核还覆盖队列及计时堆故障回收、生成 C 的 ASan/UBSan 和 TSan。VS Code 1.150.0 隔离宿主使用冻结输入打包的 0.1.53，通过补全、提示、格式化保存和诊断。[任务专项](../bootstrap/verify_task_spawn.py) · [帧数据](../target/self-host/work-18-v76-task-async-memory.json) · [编辑器验收](../target/self-host/work-18-v76-task-async-editor.json)

单个工作线程使用 v76 stage2 的 Release 程序，三次各提交 10,000 个等待 500 ms 的异步任务。每次都记录到 10,000 个同时在途的定时任务，分别用时 506.092、506.007、509.772 ms，峰值 RSS 2.94–2.97 MiB。测量从首次提交前到入口完成收尾，C 探针逐次校对完成总数。[负载与原始数据](../target/work-18-task-async-codegen/soak/task-timer-soak.json)

首轮完整门禁的编辑器断言收进了依赖模块的类型提示。按当前文件筛选后，使用相同候选和匹配 VSIX 的冻结输入复验，54 项完整门禁在 6 路并行下耗时 225.281 秒，72 项编辑器回归全部通过。已全局安装 v76 与 VS Code 0.1.53，核对 114 个源码资源与 10 个扩展文件。仓库外用一个工作线程运行示例输出 `42`，冷编译与热命中各四个模块对象，补全包含异步定时任务说明。[最终门禁](../target/self-host/work-18-v76-task-async-acceptance-r2.json) · [装机](../target/self-host/work-18-v76-task-async-installed.json) · [VSIX](../dist/static-ts-vscode-0.1.53.vsix)

## devbox-k3s Linux x86_64 原生验证

以 macOS v95-r1 冻结源码和 stage2 为引导，将宿主绑定适配到 glibc。在 devbox-k3s 用户目录解包 Clang 19.1.7，用生成的 C 构建 Linux stage1，再由 Linux 依次自编 stage2 和 stage3。两代二进制及生成头逐字节一致，编译器 SHA-256 为 `4fad928283d7ef5b96d87f56e875b3ed852faa04756fe772b99f2cacb6f04990`。[构建与复现](../bootstrap/linux/README.md)

两代均通过常驻检查、格式化、无动态分配样例、ELF 共享库调用、TCP 等待和 HTTP 回环。TCP 探针在单工作线程下验证读取超时返回 7，且对端在同步任务输出后才发送数据，读取随后恢复并读到 42。远端 `~/.local/bin/xtsc` 指向 `~/static_ts/current/stage2/xtsc`，项目外通过安装入口跑 TCP 示例输出 `pong`。[专项](../bootstrap/linux/verify.py)
