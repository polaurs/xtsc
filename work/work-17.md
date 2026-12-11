# work-17：collect 命名与 net 首版

**状态** 已交付 · 2026-12-08

## 目标

1. 将标准库模块名 `collections` 正式改为 `collect`，不保留旧名兼容。
2. 为 `net` 建立首个可运行竖切，限定 macOS arm64 的同步阻塞 IPv4 TCP。
3. 同步 VS Code 命名空间补全、示例和文档，完成自举候选与全局安装。

## 模块划分

`net` 负责地址、稳定错误码和 TCP/UDP 套接字原语。`dns`、`tls`、`http`、`kcp`、`quic`
分别作为独立标准模块，按依赖逐层实现。首个竖切不引入 DNS、TLS、HTTP、UDP、IPv6 或
异步调度。

## 验收边界

- `collect` 文件、模块身份、缓存键、补全、示例、诊断文案和当前文档一致。
- `import ... from "collections"` 明确返回 `unknown_package`。
- `net` 通过本机 IPv4 loopback 完成监听、连接、接受、读写、EOF 和关闭。
- Rust seed、XTS stage2/stage3、VS Code 扩展和自举候选按本轮范围验收。

## 交付记录

`collect` 命名在 v30 已安装和验收。v38 在 macOS arm64 完成 `net` 首版，并用 v37 r2 和固定 Rust seed 双路径引导。30 项本机门禁通过。全局 `xtsc` 和 VS Code 0.1.32 已安装，仓库外回环和真实扩展宿主补全通过。[collect 装机](../target/self-host/work-1-v30-set32-installed.json) · [TCP 门禁](../target/self-host/work-1-v38-net-verified.json) · [TCP 装机](../target/self-host/work-1-v38-net-installed.json)

v42 在同一宿主增加同步 IPv4 UDP。通过独立系统对端、空报文、零容量、截断和入口清理验收，已全局安装并从仓库外复验 TCP 和 UDP。[UDP 规格](../docs/spec.md#210-原生-udp-数据报) · [装机](../target/self-host/work-1-v42-udp-installed.json)

v43 r2 增加同步 IPv6 TCP。`net.ipv6` 端点复用 TCP 的监听、连接和流接口。`::1` 回环、独立 IPv6 对端与 IPv4 TCP、UDP 回归均通过，已全局安装。[IPv6 示例](../examples/net-ipv6-loopback.xts) · [装机](../target/self-host/work-1-v43-ipv6-r2-installed.json)

v45 增加同步 IPv6 UDP。`Udp6Socket` 独立校验地址族，接收返回可直接回包的按值地址。`::1`、独立系统对端和原 IPv4/IPv6 网络回归均通过，已全局安装。[IPv6 UDP 示例](../examples/net-udp-ipv6-loopback.xts) · [装机](../target/self-host/work-1-v45-udp6-installed.json)

v47 r2 增加已建立 TCP 流的异步读写。IPv4/IPv6 回环验证读取等待时定时器触发，发送缓冲区饱和专项同样验证定时器可恢复写入。已全局安装。[异步 TCP 示例](../examples/net-async-loopback.xts) · [装机](../target/self-host/work-1-v47-async-tcp-r2-installed.json)

v48 r2 交付循环内异步接入、固定连接容量和读超时。IPv4/IPv6 实机验证繁忙连接不被空闲连接占住，满载的第三条连接随后被接受。[装机](../target/self-host/work-1-v48-async-server-r2-installed.json)

在 v48 r2 验收之后，v49 交付最小 HTTP/1.1 健康端点，并验证了请求首部分段和响应短写续传。[HTTP 示例](../examples/http-health-server.xts) · [装机](../target/self-host/work-1-v49-http-health-installed.json)

v51 完成 HTTP 路由、中文响应体及短写和慢首部验收。装机完成后继续 v52 固定长度二进制回显。v52 的首部和正文共享两秒读取预算，一个慢客户端等待正文时另一个连接仍能得到回复。已经双路径引导、全局安装并从仓库外复验三条路由。[HTTP 规格](../docs/spec.md#214-http11-路由和正文) · [装机](../target/self-host/work-1-v52-http-echo-installed.json)

v53 支持 HTTP 持久连接及按顺序处理同批到达的请求。每连接最多 16 个请求。全局装机后验证真实 curl 连接复用及二进制回显与后续 GET 的消费边界。[装机](../target/self-host/work-1-v53-http-keepalive-installed.json)

v55 为原生异步写入增加单次截止时间。HTTP 的响应头和正文共用两秒写预算。真实回环填满发送窗口后，超时会关闭慢读连接并释放 worker。已全局安装并验证 HTTP、异步 TCP 和编辑器重载。[装机](../target/self-host/work-1-v55-write-deadline-installed.json)

v57 交付 `http.createServer` 和 `http.fetch`，分别复用现有异步服务端和系统 libcurl 同步 GET。HTTP 路由、真实写背压、客户端截止与中文正文通过。两个函数的 VS Code 补全及跳转由实际全局装机验收。[装机](../target/self-host/work-1-v57-http-api-installed.json)

v58 将客户端改为 `await http.fetch`，libcurl multi 使用原生事件循环的网络就绪和定时器。回环验证慢响应挂起时，另一请求和定时器均继续执行。全局安装和真实 VS Code 复验通过。[门禁](../target/self-host/work-1-v58-async-fetch-acceptance.json) · [装机](../target/self-host/work-1-v58-async-fetch-installed.json)

## 2026-12-10 · 全量复盘与下一步建议

**状态** 复盘完成 · 待确认排期

### 已核对的事实

- 全局 `xtsc` 为 `work-1-v58-async-fetch-r2-candidate`，stage2 SHA-256 为 `2da45590…29ad`，VS Code 扩展为 0.1.44。工作区的编译器、标准库、运行库和示例与 v58 r2 包内源码逐文件一致。
- v58 候选门禁 39/39 通过，总耗时 797 秒。最慢三项为 `driver` 80.4 秒、`stage2_codegen` 79.7 秒和 `stage3_codegen` 62.9 秒。
- 规模：XTS 编译器 18,707 行，标准库 2,177 行，C 运行库 2,930 行，Rust seed 与参考实现 13,778 行，42 个示例，35 个验收脚本，58 项编辑器测试。
- 自举：每代编译器自建约 7 秒，stage2 与 stage3 的产物一致。使用全局编译器检查整个 `compiler/driver.xts` 单次约 0.1 秒。最小 CLI strip 后 33,608 字节，无缓存构建 0.20 至 0.32 秒。

### 发现的缺口

1. **长驻入口的内存只增不减。** 对象和字符串分配区由最外层原生入口持有，到入口返回时才释放。同一入口内循环 200 万次创建约 45 个字符的字符串并跨函数返回，峰值 RSS 为 228.69 MiB；字符串只在函数内使用时为 1.69 MiB。HTTP 服务和未来的 FaaS 入口不会返回，按请求产生的文本会一直累积。
2. **缺少通用文本和动态容器。** 标准库没有 `split`、`indexOf`、`startsWith`、`trim`、数值解析等字符串接口，HTTP 首部解析在模块内手写字节循环。用户代码只有定长 `Array<T, N>`，没有可增长数组。Map 和 Set 尚不能遍历，用户泛型未实现。
3. **仓库没有版本历史。** 工作目录不是 Git 仓库，v29 至 v58 的三十次交付没有提交记录或回退点。
4. **每轮验证成本随特性线性增长。** 每新增一个模块就新增一个串行套件，完整门禁已到 13 分钟。`target/` 占 4.7 GiB，含 772 个条目，其中包括 12 月 3 日中断后遗留的 `work-17-collect-*` 四个包。
5. **发布闭环尚未完成。** 规格第 6 节的原生互操作和 npm 兼容两个闭环未关闭，仍只验收 macOS arm64，没有包清单和语言内测试命令。自举编译器没有常驻检查服务，编辑器保存时走单次进程。

### 建议顺序

1. 为长驻入口增加回收点，让每次回调或协程任务结束时释放其请求期分配。用上述对照程序和 HTTP 服务的长时间运行验证 RSS 保持平稳。这是服务端和 FaaS 的前提。
2. 用一个真实的小型服务带动标准库，例如带 JSON 持久化的键值 HTTP 服务或静态文件服务。由它确定 `strings`、可增长数组和集合遍历的接口，并与 Node、Bun、Go 对照吞吐、p99、RSS 和体积。
3. 在真实用例暴露出重复代码后实现用户泛型。
4. 把门禁分成内环快速检查和冻结时完整检查，互相独立的套件使用各自端口并行执行，并把项目状态页的历史版本记录移入变更日志。
5. 补第二平台、隔离 CI、包清单和 `xtsc test`，关闭原生互操作与 npm 兼容闭环后切换正式发布。
