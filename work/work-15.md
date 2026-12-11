# work-15：编辑器检查延迟

## 目标

消除 VS Code 保存或打开 XTS 文件时不必要的全量进程启动、debug 构建误选和重复模块解析。验收以 `compiler/driver.xts` 和新进程 `examples/main.xts` 的 `--check --json` 中位数为准，同时保持诊断、推导提示和并发陈旧结果处理语义不变。

## 范围

- `editors/vscode/diagnostics.js`、`extension.js` 及测试。
- Rust seed 的常驻检查协议和模块前端复用。
- `docs/status.md`、编辑器 README、自举工程文档中的实际行为与测量。

## 验收

- release 与 debug 同时存在时编辑器选择 release。
- 成功 check 不在 Output channel 倾倒完整 JSON，仍显示耗时和计数。
- 常驻检查协议在连续请求间保持诊断一致，并在源文件内容或依赖拓扑变化时正确失效。
- Rust fmt、unit/CLI 测试、Node 扩展测试和 VSIX 打包通过。
- 报告同一输入的 p50/p95 前后对照，不把热缓存命中当作普通编辑延迟。

## 记录

### 2026-11-30 认领

已定位直接放大项：`target/debug/xtsc` 修改时间晚于 release 时，扩展按 mtime 选 debug，`compiler/driver.xts` 单次检查从约 100 ms 放大到约 1 秒。编辑器侧与编译器常驻协议并行推进。

### 2026-11-30 编辑器侧完成

- `resolveCompilerPath` 默认改为 release 优先，仅 release 不存在时使用 debug。显式配置的 `staticTs.compilerPath` 保持最高优先级。
- 成功 check 不再把完整 JSON 写入 `XTS` 输出通道。检查结束后只记录实测耗时、诊断数、提示数和编译器来源，例如 `[check:save] 12 ms; 0 diagnostic(s), 34 hint(s); compiler: workspace-release`。
- JSON 解析失败、协议失败和含诊断的失败检查仍保留完整 stdout/stderr，便于定位。
- 生命周期测试新增成功检查断言，确认输出通道包含耗时摘要且不含 `"diagnostics"` JSON；编译器选择测试覆盖 release/debug 同时存在时固定选 release，以及仅 debug 存在时回退 debug。
- `XTSC_TEST_BUNDLE=target/self-host/work-3-v15-candidate node --test editors/vscode/test/*.test.js`：25/25 通过，0 跳过。`node --check` 对 `extension.js` 和 `diagnostics.js` 通过。
- 扩展版本升至 `0.1.14`，VSIX 为 `dist/static-ts-vscode-0.1.14.vsix`，SHA-256 为 `25ae35480d67aba4eafcb88af192bc71ac81730f4f6a2570d701abf19e293ea0`。压缩包完整性测试通过，隔离安装后显示 `static-ts.static-ts-vscode@0.1.14`；VS Code CLI 的应用日志目录 `EPERM` 警告不影响安装。
- 本机 release 检查基线：`examples/main.xts` p50 14.1 ms，`compiler/driver.xts` p50 84.5 ms。debug 误选的消除仍需在真实 Extension Development Host 中确认观感；常驻检查协议和 typecheck 复用由主任务继续。

### 2026-11-30 最终验收

- 新增 Rust seed 的 `xtsc check-server`，同一进程处理 check 和 lint，缓存已解析模块，并在接口摘要、函数源码和函数声明范围均未变化时复用函数检查。检查失败不会写入成功摘要。
- 扩展默认启用 `staticTs.checkServer`，通过带长度的标准输入输出帧复用服务；编译器不支持协议或配置了非空 `extraArgs` 时回退单次进程，不支持结果按编译器身份缓存。
- 成功检查不再把完整 JSON 写入 `XTS` 输出通道，只记录耗时、诊断数、提示数、编译器来源和 `server`/`one-shot` 传输方式。协议或 JSON 解析失败仍保留完整输出。
- 最终 release 的 51 次编辑样本 p50/p95：`examples/main.xts` check 由 15.0/36.8 ms 降至 1.5/1.8 ms；`compiler/driver.xts` check 由 88.7/142.0 ms 降至 25.6/29.6 ms；同一文件 lint 由 21.0/43.7 ms 降至 2.0/2.8 ms；同一保存的 check+lint 由 89.3/133.6 ms 降至 27.8/29.7 ms。
- 204 个样本步骤逐字节比较常驻服务与单次 `--check --json` / `lint --json` 输出，差异为 0。`examples/main.xts` 中以前基准遗留的 `cache probe`/`lint probe` 注释已清理，仓库示例恢复为最小可运行内容。
- 原始基准结果保存在 `target/self-host/work-15-check-server-benchmark.json`，SHA-256 为 `9a089f1192ce86a8d7f3619d6c4a48cf38f58870a85a6a9b680f99b0cd2fd625`。
- `cargo fmt --check`、133 项 Rust 测试、`cargo clippy --all-targets -- -D warnings`、Node 语法检查和 36 项 VS Code 扩展测试全部通过，无跳过。CLI help 已列出 `xtsc check-server`。扩展测试新增请求超时、不完整响应、编译器重建期间的进行中请求、静止服务退出、并发冷启动、旧请求清理和 PATH 编译器身份变化。
- 最终扩展版本为 `0.1.18`，VSIX 为 `dist/static-ts-vscode-0.1.18.vsix`，SHA-256 为 `87a9f11b0099a8f4be7fa1488ca938720856662d5b3569b77ae922e3545b8461`。压缩包包含 `check-client.js`，隔离安装和本机 VS Code 安装均显示 `static-ts.static-ts-vscode@0.1.18`。
- 真实 VS Code 1.148.0 窗口已重新加载 `0.1.18` 并在 `math.xts` 上触发打开检查和命令检查。`XTS` 输出显示 `compiler: workspace-release`、`transport: server`、0 条诊断和 131 条提示；重新加载后的首次冷检查为 1,661 ms，随后命令检查为 3 ms，证明 UI 路径正在使用常驻服务。首次窗口冷检查仍包含扩展宿主和服务启动等待，不能把热检查数字当成首次打开成本。未通过 Extension Development Host 调试宿主重做该验收。
- 当前限制不变：首次请求仍是冷检查，进程内缓存不跨窗口或扩展重启；XTS 自举 stage2/stage3 尚未实现 `check-server`，配置自举编译器时会回退单次进程；尚未发布 Marketplace。

### 2026-11-30 编译器侧独立复核

- 发现并修复：函数级复用原先没有校验函数声明位置。源码在函数前插入注释、导致函数整体下移时，接口摘要和函数正文均不变，服务会复用旧 `Span` 并返回旧提示行号。复现结果为服务第 3 行、one-shot 第 4 行。
- 修复在 `EditorSummary` 中保存每个函数的完整 `Span`，复用必须同时满足接口摘要、函数正文和声明范围完全相同。`tests/check_server.rs` 新增函数位移回归，要求服务结果与 one-shot 逐字节相同。
- 复核模块 AST 缓存：命中同时要求规范路径、源码文本和 `source_id` 一致；导入拓扑变化会重解析相关模块并重新绑定 target，当前图外的缓存会被清理。
- 复核函数复用失效：接口摘要覆盖模块与 std 身份、导入绑定、类型声明与布局、函数/重载签名、接收者、构造器、外部符号和模块符号表。失败请求不发布成功摘要；后续恢复仍重新读取源码并校验接口、正文和位置。
- 复核并发和异常：服务串行处理请求，避免共享会话并发修改；无效十六进制路径返回本请求错误并继续。畸形协议行会退出服务，客户端销毁连接并回退 one-shot，不会沿用旧结果。
- 门禁：`cargo fmt --check` 通过；`cargo test` 133/133 通过（40 lib、1 main、2 check-server、68 CLI、16 records、6 unsafe）；`cargo clippy --all-targets -- -D warnings` 通过，无 warning。
- release 对照：`target/release/xtsc` 对 `compiler/driver.xts` 的 one-shot、服务冷请求、服务热请求均为 264,213 字节，SHA-256 均为 `37fc050e5c0a4013450e2bcb2e29cacea92fac0400d61a9391cef130c8119ae5`，零差异。
- 复核结论：修复后通过。首轮冷检查、进程内缓存生命周期和自举驱动缺少常驻协议仍作为已记录限制。

### 2026-11-30 · work-15 · VS Code 常驻检查独立复核（0.1.15 基线，0.1.18 修复）

<!-- vscode-review-2-2026-11-30 -->

结论：**PASS（完成本轮缺陷修复后）**。默认编译器选择、release 到 debug 的 fallback、check/lint 常驻传输、单次进程回退、陈旧结果保护、编译器身份变化和 dispose 主路径均符合预期；独立复核发现并修复了下列客户端竞态、协议、进程清理与编译器身份缺陷。

#### 主路径复核

- 未显式配置 `staticTs.compilerPath` 时，扩展依次探测工作区 `target/release/xtsc`、`target/debug/xtsc`，再使用 `PATH`。定向测试同时放置新旧 debug/release 并固定使用 release；只有 release 不存在时才选择 debug。
- `staticTs.checkServer` 默认为 `true`。扩展的 check 和 lint 路径均调用同一个 `CheckClient`，生命周期测试分别命中 `[check:save] transport: server` 与 `[lint:save] transport: server`。
- check 使用非空 `extraArgs` 时走单次进程；lint 当前不传 `extraArgs`，继续走常驻服务。编译器不支持握手或协议响应无效时会销毁服务、按编译器身份记录不可用，并对当前请求回退 one-shot。
- 编辑版本和每次 check/lint 的请求序号均在发布诊断前复核。编辑后的旧结果、同一保存产生的并发 check/lint 以及编译器热替换后的旧请求不会覆盖新状态。
- 成功或已解析的 check/lint 只写耗时、诊断数、提示数、编译器来源和传输方式；协议错误与 JSON 错误保留 stdout/stderr 供排查。

#### 发现并修复

1. **旧请求误删新服务映射。** 编译器重建后，旧服务上的失败请求原先会无条件删除同一 key 的 `servers` 项，可能把新服务映射删掉并留下孤儿进程。现在只在 Map 中仍是该旧 entry 时删除；回归确认热替换后第三次请求复用新服务，启动总数为 2。
2. **握手中的 dispose 泄漏。** 子进程握手完成前尚未进入 `servers`，扩展停用时原先要等启动超时。现在单独跟踪启动中的服务，dispose 会立即终止它们。
3. **不完整 JSON 未触发 fallback。** 服务返回合法 JSON 但缺少 `diagnostics`/`hints` 时，旧客户端放行后由扩展报解析错误，没有回退 one-shot。`check-client.js` 现在复用完整 version 1 信封校验，协议不完整时销毁服务并进入单次回退。
4. **并发冷启动重复拉起服务。** 首次握手期间同时执行 check 和 lint 会启动两个子进程。现在同一 `command + cwd + 编译器指纹` 共享同一个启动 Promise，再进入同一串行请求队列；回归确认两个请求均为 `transport: server`、日志只有 1 次启动、dispose 后子进程退出。
5. **旧编译器启动晚完成覆盖新编译器。** 编译器 A 正在握手时切换到 B，A 晚完成原先可能写入已经变化的状态。客户端现在记录每个 key 的最新指纹，旧启动完成时若已不是最新请求，会销毁旧子进程并拒绝这次请求，不能替换新服务。
6. **PATH 编译器身份未跟随实际文件。** 直接对裸命令名 `xtsc` 执行 `stat` 会失败并把身份固定成常量，PATH 二进制重建后仍复用旧服务。现在按 `cwd` 和 `PATH` 解析实际可执行文件，并组合 dev、inode、size、mtime 和 ctime；定向回归修改 PATH 编译器内容后得到不同指纹。
7. **空闲服务退出后的写入边界。** 下一次写帧前先检查 stdout 已关闭及 stdin 错误，并监听子进程 stdin 的 `error`，避免向已退出服务写入时留下未处理流错误；回归要求空闲退出后的下一次请求安全拒绝并进入负缓存 fallback。
8. **配置文案。** `staticTs.checkServer` 和编辑器 README 明确写成 check/lint 都复用服务；check 的非空 `extraArgs` 走 one-shot，lint 不传额外参数。`docs/spec.md` 同步为相同的回退条件。

#### 命令结果

```text
XTSC_TEST_BUNDLE=target/self-host/work-3-v15-candidate \
  node --test editors/vscode/test/*.test.js
tests 36
pass 36
fail 0
skipped 0
```

`node --test editors/vscode/test/check-client.test.js` 单独运行为 10/10 通过。`node --check` 对 `extension.js`、`diagnostics.js`、`completions.js` 和 `check-client.js` 通过；manifest、language configuration、grammar 和 snippets 均可解析。

```text
cargo fmt --check
cargo test
cargo clippy --all-targets -- -D warnings
```

全部通过。Rust 测试合计 133 项通过：40 lib、1 main、2 check-server、68 CLI、16 records、6 unsafe，文档测试 0；无失败、无跳过、无 Clippy warning。

最终 VSIX 为 `dist/static-ts-vscode-0.1.18.vsix`，SHA-256：

```text
87a9f11b0099a8f4be7fa1488ca938720856662d5b3569b77ae922e3545b8461
```

压缩包共 14 个条目，`extension.vsixmanifest` 和 `extension/package.json` 的版本均为 `0.1.18`，包含 `check-client.js`；`package.json`、四个运行 JS、README、language configuration、grammar 和 snippets 与仓库源码逐字节一致，`source_mismatches []`。隔离安装退出码为 0，随后列出的版本为 `static-ts.static-ts-vscode@0.1.18`。VS Code CLI 仍输出 Darwin `task_name_for_pid` 和 Node `url.parse` 警告，两者不影响安装结果。

#### 文档与限制

- README、spec、status 和编辑器 README 对 release 优先、常驻 check/lint、协议回退、Rust seed 与 XTS 自举驱动的边界描述与实现一致；本轮只修正了 check 额外参数与 lint 的区分，没有发现需要删除的功能宣称。
- 首次请求仍是冷检查和冷握手，缓存只在当前 VS Code 窗口和扩展进程内有效，不跨窗口或扩展重启。
- XTS 自举 stage2/stage3 尚未实现 `check-server`，使用这类编译器会按设计回退 one-shot。
- 未发布 Marketplace。本轮没有重新运行真实 Extension Development Host UI 延迟验收；`0.1.18` 的 manifest、格式化生命周期和隔离安装已验证。

