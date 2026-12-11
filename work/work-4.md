# work-4 标准库数学函数

**状态** v10 本机完整 22 项门禁通过，独立审计进行中 · 2026-11-30

**目标** 为显式导入的 `std` 模块补齐常用数学函数，保持现有原生 ABI 和链接模型。API 使用 C 数学库的实际行为，包括非有限值与定义域结果。

## 范围

| 文件 | 改动 |
| --- | --- |
| [`stdlib/std.xts`](../stdlib/std.xts) | 增加 double 数学函数和整数 `abs` 重载。原生声明保持模块私有，导出函数在 `unsafe` 边界内调用。 |
| [`examples/math.xts`](../examples/math.xts) | 展示命名空间调用和常用组合。 |
| [`bootstrap/verify_std.py`](../bootstrap/verify_std.py) | 编译并运行标准库用例，可对构建包的两个 stage 执行。 |
| [`README.md`](../README.md) | 列出数学 API 和行为边界。 |
| [`bootstrap/verify_typecheck.py`](../bootstrap/verify_typecheck.py) · [`editors/vscode/test/self-host-completion.test.js`](../editors/vscode/test/self-host-completion.test.js) | 让入口调用计数排除标准库内部调用，并让固定 Rust seed 的补全域保持为当前标准库 API 的兼容子集。 |

## 验收

1. 用构建包的 `stage2/xtsc` 和 `stage3/xtsc` 编译并运行数学示例，核对每项输出：

   ```sh
   python3 bootstrap/verify_std.py --bundle target/self-host/std-math
   ```
2. 用 `bootstrap/verify_std.py --bundle` 对构建包的 stage2、stage3 分别编译运行。
3. 核对命名空间导入和具名导入都能解析 `std` 导出函数。
4. 更新协作索引，并在确认无冲突后同步项目状态。

## 验收结果

- 从上一版构建包和固定 `seed-v2-selfhost` 分别完成两条新自举链。`target/self-host/std-math` 与 `target/self-host/std-math-recovery` 的源码树摘要均为 `9fb7d0fe3fd8885aeb952c8bb79b59a0486b75cca9c6d1c36867e18c289372af`，stage2、stage3 可执行文件 SHA-256 均为 `3d4be7811925ca076ab3ba6c03426bb3762cc319b87dbf0d332346642d4cbc38`。
- `python3 bootstrap/verify_std.py --bundle target/self-host/std-math` 通过，stage2 和 stage3 均编译并运行全部数学函数。
- `python3 bootstrap/verify_driver.py --bundle target/self-host/std-math`、`python3 bootstrap/verify_abi.py --bundle target/self-host/std-math` 通过。
- `XTSC_TEST_BUNDLE=target/self-host/std-math node --test editors/vscode/test/*.test.js` 的 13 项测试通过，`std.` 补全包含全部数学函数。
- 带 ASan/UBSan 的词法、类型检查、代码生成、驱动和固定 seed 驱动验收通过。类型检查为 105 个用例，代码生成覆盖 81 个用例和 stage2/stage3 C 输出比较。
- `work-5` 独立复核补充了领域错误、非有限值、`fmin/fmax` NaN 传播和 `i32` 最小值用例。`abs` 的 `i32` 最小值 `-2147483648` 在 `work-4` 范围内改为语言级整数溢出 trap，未保留 libc `abs` 的未定义行为。
- 修正后的 `target/self-host/std-math-fixed` 与 `target/self-host/std-math-fixed-recovery` 使用包内标准库和运行库，源码树摘要均为 `0624ebb8f8428538d4f03289e1b453c4334998580c942f42e251a84dea5896f2`，两代可执行文件 SHA-256 仍为 `3d4be7811925ca076ab3ba6c03426bb3762cc319b87dbf0d332346642d4cbc38`。`verify_std.py --bundle`、`verify_driver.py --bundle`、`verify_abi.py --bundle` 和 13 项编辑器测试均通过。

## work-1 驱动并发独立复核

结论：`concurrent-discovery` 的工具链查询并发、管道关闭和错误清理通过复核。

- 工作区的 `compiler/driver.xts` 与 `compiler/driver_posix.xts` 和候选包 `sources/` 逐字节一致，SHA-256 分别为 `4e05ab6cf1c7e78c4004693e30054fe3207fb8e9a1b56b634c86a1ee3f217e6c` 和 `05fc9a1b44b824f1ba512fa3f0f542013e710862c182a8d10ee2b52ace653a4a`。候选包和固定 seed 恢复包的源码树摘要均为 `633b5e9f3564c264116f84aad874dfac5a5db77655c55fc5fca444284fe9004c`。
- `spawnPipedStdout` 在子进程关闭自己的管道两端；环境查询还会关闭前一个查询的读端。父进程先排空路径与环境的 stdout，再回收两个子进程，因此 128 KiB 环境变量不会填满 Darwin 管道后与 `waitpid` 互锁。失败路径会关闭描述符、删除查询日志并回收暂存目录。
- `python3 bootstrap/verify_driver.py --bundle target/self-host/concurrent-discovery` 通过。该验收覆盖两个 stage 的完整 CLI、发布、整程序与模块缓存、系统 Clang、大环境变量下提前类型错误、头文件修改、无效 UTF-8 环境回退和暂存目录清理。`python3 bootstrap/verify_abi.py --bundle target/self-host/concurrent-discovery` 同时通过。
- `XTSC_TEST_BUNDLE=target/self-host/concurrent-discovery` 与 `XTSC_TEST_BUNDLE=target/self-host/std-math` 的 13 项 VS Code 协议测试均通过。首次对旧快照运行时有 1 项失败，原因是测试写死了数学 API 列表；已改为从被测包的 `sources/stdlib/std.xts` 读取导出函数，失败证据保留在 `work/talk.md`。
- `python3 -m unittest test_self_host -v` 的 3 项测试通过，覆盖 `--source-root` 源码复制、报告摘要和既有输出目录保护。复制 `std-math-fixed` 后向包内全部 C 运行库追加 `#error` 并重算包清单，`verify_driver.py --bundle` 与 `verify_abi.py --bundle` 都在 Clang 输入中命中包内 `sources/src/runtime` 并拒绝构建，证明两者没有回退到工作区运行库。

## work-5 数学验收独立复核

结论：通过。

- 代码路径确认 `verify_std.py --bundle` 从 `bundle/sources/stdlib/std.xts` 和 `bundle/sources/src` 读取资源，不再使用工作区的标准库或运行库。
- 两个固定包的报告摘要与 work-5 记录一致：`sourceTreeSha256` 为 `0624ebb8f8428538d4f03289e1b453c4334998580c942f42e251a84dea5896f2`，`runtimeSha256` 为 `0e3d5bbad0bf0d3f438609bd57c525b9880462d5d1bf07dfa75f75814b83a850`，stage2/stage3 均为 `3d4be7811925ca076ab3ba6c03426bb3762cc319b87dbf0d332346642d4cbc38`。`report.json` 摘要分别为 `8b53eaae70e4ea6b8450395b192f315e5c92b86078b783fac63de2221573c5e2` 和 `a0bcbf050574742d9a6756a4929792628419e2eb90d30c08a11ff4b5c9b10c6b`。
- 使用 `XTSC_CC=/opt/homebrew/Cellar/llvm/22.1.6/bin/clang` 分别对两个固定包运行 `verify_std.py --bundle`，stage2/stage3 全部通过。用例包含正常 `abs`、`INT_MIN` 溢出、负零、NaN、无穷、定义域错误、`fmod` 零除及 `fmin/fmax` NaN 行为。
- 对照旧 `std-math` 包运行同一验收会在 `INT_MIN` 用例失败，构建包内仍绑定原生 `abs`，证明新增断言能识别未修正源码。

## work-6 UTC 时间独立复核

结论：通过。源码与两个联合验收包中的 `DateTime.year` 均为 `usize`，没有年份截断；[`stdlib/std.xts`](../stdlib/std.xts) 的 SHA-256 为 `a5ec85e36ad0f2bbb092fa9ef88756c8dca42a5f5f7bfdcb7f3266b9586d8461`。此前“工作区可能仍为 `u32`”的交接疑点不成立。

- 扩展 [`verify_time.py`](../bootstrap/verify_time.py) 后，联合包和固定 seed 恢复包的四代 stage2/stage3 全部通过。最大 `usize` 秒 `18446744073709551615` 换算为 `584554051223-11-09 07:00:15 UTC weekday=4`，与独立整数参考换算一致。
- 链接的 C 测试时钟把 `clock_gettime` 的墙钟秒置为 `-1`。实际 `std.unixMillis()` 以 `integer overflow` 退出，覆盖了文档承诺的纪元前边界。
- 链接的 C 测试程序每 10 ms 发送 `SIGALRM`，且 `sigaction` 不启用重启。`std.sleepMillis(100)` 观察到至少一次中断，仍满足 100 ms 下界并正常返回，覆盖 `EINTR` 剩余时间重试。
- `XTSC_CC=/opt/homebrew/Cellar/llvm/22.1.6/bin/clang python3 bootstrap/verify_time.py --bundle target/self-host/work-1-std-math-utc` 与 `...work-1-std-math-utc-recovery` 均通过。四个编译器产物的 SHA-256 都是 `3d4be7811925ca076ab3ba6c03426bb3762cc319b87dbf0d332346642d4cbc38`。
- 联合包的 `verify_std.py --bundle` 通过，13 项 VS Code 协议测试通过；从 `bootstrap/` 执行的 9 项 Python 单测通过。

## 代码生成可达函数裁剪复核

work-1 已认领内置 `std` 函数的按绑定调用闭包生成。work-4 不重复修改共享的 `compiler/codegen.xts`，在其候选交接后独立复核实现和验收。

**验收**

1. 只调用 `std.unixMillis` 的程序不再包含 `runtime/strings.c`、`xts_join_strings` 或分配器引用。
2. 调用 `std.utcIso` 或模板插值的程序仍包含所需运行库并输出正确结果。
3. 可执行文件、对象和动态库的导出入口保持可达，跨模块函数、重载、值类方法、原生声明和递归不丢失。
4. `verify_codegen.py --self-host` 的 stage2/stage3 C 输出一致，`template-evaluation-order` 恢复为只有 1 个 `xts_join_strings` 调用。
5. 时间、数学、驱动、ABI 和编辑器协议回归通过。

### 复核结论

结论：通过。候选快照为 `target/self-host/work-1-prune-std`，固定 seed 恢复链为 `target/self-host/work-1-prune-std-recovery`。两包的 `sourceTreeSha256` 均为 `8cbad316152a8061f0d25538e89c2bf61972beb0cf08a400c8676fdb4234d280`，`runtimeSha256` 均为 `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8`，四代 stage2/stage3 可执行文件 SHA-256 均为 `9923a2c4be61b266a22a9a8cf0474354e71c7150fd7bb0bd1b4448b1d436a47c`。

- 两条链的源码逐字节一致，stage2/stage3 生成的 C、检查 JSON 和编辑器协议结果一致。XTS `codegen.xts` 的 SHA-256 为 `55e0258aceb71df2c7ee0cdf1dcda9d0b75624d6df5d150198a773f743fb70e8`。
- 只调用 `std.unixMillis` 的程序由旧实现的 C `43,243` 字节、动态库 `50,320` 字节降为 C `9,011` 字节、动态库 `33,600` 字节。生成 C 中 `strings runtime` 和 `xts_join_strings` 引用均为 0，不再引用分配器。
- 调用 `std.utcIso`、模板插值或 `print`/`println` 时依赖关系仍按实际调用保留。`utcIso` 保留 `runtime/strings.c` 并输出正确，`print`/`println` 保持零分配。`clock → iso → print` 混合程序的增量缓存、跨模块示例和值类组合也通过。
- `verify_driver.py --bundle`、`verify_time.py --bundle`、`verify_std.py --bundle`、`verify_abi.py --bundle` 在候选和恢复包上全部通过；18 项编辑器协议测试、9 项 bootstrap 单测和 85 项 `verify_codegen.py --self-host` C 语料通过。stage2/stage3 C emitter 一致，生成 C 为 `1,389,520` 字节，生成器二进制为 `341,544` 字节。

## 验收门禁修复

`bootstrap/verify_codegen.py` 的固定 seed 拒绝用例已从旧参数 `--check` 改为当前 `--check --json` 协议，85 项 C 语料恢复通过。`bootstrap/verify_typecheck.py` 已把 XTS 与 Rust 的 `std` 提示路径统一归一化为 `std:std.xts`，113 项类型检查用例通过。

独立自举类型检查仍有一个门禁设计缺陷。原 `--compiler` 同时用于构建 XTS 检查器和作为 Rust 诊断基线来源，因此传入 stage2 时，会把该自举实现与自身比较负例文案。该问题属于验收工具，不是已经确认的编译器语义缺陷。后续拆分为 `--bootstrap` 与 `--reference` 后，才把 stage2 类型检查列为正式通过。

## 2026-11-30 · v9 readonly 声明与接口 ABI 收口

**状态** 本机完整 21 项门禁与独立复核通过 · 2026-11-30

独立复核在 v8 之后确认了两项缺口，并已修复在共享源码中：

1. `compiler/c_abi.xts` 生成 `.d.xts` 记录声明时丢失字段级 `readonly`，消费者导入声明后能在安全代码中重新赋值。声明模式现在保留 `readonly`，C 布局不变。
2. `compiler/c_abi.xts` 的 `typeStatus` 遇到 union 直接返回，没有递归检查 payload 中的 interface。现在遍历 union 的各个变体，任一子类型为 interface 时返回 `unsupported_c_interface_export`。
3. `compiler/typecheck.xts` 对只读 union 判别字段的修改原来返回 `invalid_assignment`。现在统一为文档约定的 `readonly_field_assignment`，整体替换 union 仍允许。

`bootstrap/verify_interface.py` 新增了 `.xts → --emit=decl → .d.xts → 新消费者赋值失败` 的完整往返、生成文本含 `readonly id: u32` 的断言、union 内 interface 的 header/decl ABI 拒绝、只读 union 判别字段负例、缺失重载 witness 负例和钻石继承方法去重正例。

冻结源码：

```text
target/self-host/work-4-final-v9-sources
sourceFiles          40
sourceTreeSha256     38577001229565949bc9617f79d5eda8dab78bf7deef7aafdccaf22bf52a2bfb
runtimeSha256        34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8
c_abi.xts            60f1d4e335623ee1a4493786ca82ea90886bdfe5c4a3fdd58c1acaefa6c67d73
typecheck.xts        0c96a909da73b9de4cce859aacfac6ef032985b9b4c0f4443257066964a2b1ad
```

两条自举链：

```text
正向包               target/self-host/work-4-final-v9-candidate
固定 seed 恢复包      target/self-host/work-4-final-v9-recovery
正向 stage1          bda261617c105e7888653d270d9131bc29fb56fd2bb8d961670f25a8ac9767e6
恢复 stage1          fb84a13cdb5f99b55ee226f9e0a464a98bdc9fc9cbafa69fc11ac898e6a1006d
四份 stage2/stage3   bda261617c105e7888653d270d9131bc29fb56fd2bb8d961670f25a8ac9767e6
```

聚合门禁输出为 `target/self-host/work-4-final-v9-candidate.json`，`success=true`，21/21 通过，接口套件绑定摘要为 `f528a38f81d72e71d057c358958678568017d3d1d88c2af00d0739ebfb6cd315`。报告覆盖资源、ABI、确定性、驱动、格式、接口、标准库、时间、两代 binder/codegen/lexer/loader/parser/typecheck 和编辑器协议。

定向验收同时通过：

- 新源码重编的临时编译器通过更新后的接口套件、119 项类型检查和 Rust reference 差分；
- 87 项 parser、33 项 binder；
- 85 项 C emitter 和迁移路径 C 输出；
- 原生 ABI 的 executable/object/dylib、声明、隐藏符号、切片借用、回滚和 stage2/stage3 parity。

v9 已切换为项目当前本机集成快照。独立复核在四份 stage2/stage3 上通过 162 项 readonly 与接口矩阵、imported native 声明、多基钻石、跨模块增量构建和公开 ABI 拒绝；两个独立构建包与当前 40 文件源码逐字节一致。证据汇总见 [integration-v9](integration-v9.md)。

## 历史 v8 集成候选

v7 冻结后，readonly 独立审计发现构造器内 `this.field++/--` 可绕过只读字段检查。当前源码随之更新 `compiler/typecheck.xts`，同时 `compiler/codegen.xts` 把原生声明校验限制到顶层模块项。最终冻结包为 [`work-4-final-v8-candidate`](../target/self-host/work-4-final-v8-candidate/report.json) 与固定 seed 恢复包 [`work-4-final-v8-recovery`](../target/self-host/work-4-final-v8-recovery/report.json)。

- 两包各 40 个源码文件，`sourceFiles`、`sourceTreeSha256`、`runtimeSha256` 和阶段产物一致。`sourceTreeSha256` 为 `6557c65248f94b44054cf75cdcdb1478288fec7cc9d8a54e4f9e6b8bb6e5f383`，`runtimeSha256` 为 `34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8`，四份 stage2/stage3 均为 `93f71d50420b5c79cf1740fe05823db45d5d024e2a1cd184d50a5ba2abc4401f`。
- 报告摘要：正向包 `bcf82c5646af0e446f3a3acf65aa0e5273edd05f6d837ddf476bde16e6b75e31`，恢复包 `7c3fe2d1ca22a0bc4951e113da105ca12ca1280333b7acc85e9fb6d2758a23e2`。
- [`work-5-final-v8-validation.json`](../target/self-host/work-5-final-v8-validation.json) 的完整本机候选门禁为 21/21，报告 SHA-256 为 `87af41d8f638765f0734c459768a8d49817636fa6b12931090e33e12c6f36a34`。两代接口验收通过构造器 `++/--` 负例，v7 接受该输入，v8 报告 `readonly_field_assignment`。
- v7 的旧套件 21/21 报告仍保留为历史证据，但 v7 不能作为当前源码的基线。

## 2026-11-30 · v10 interface/ABI 修复与 switch 联合候选

v10 当前完整源码已冻结并通过本机 22 项聚合门禁。该版本在 v9 基础上修复 interface 嵌套可变字段误拒、深层 union interface 的 C ABI 漏检和共享 DAG 指数遍历，并纳入判别联合穷尽 `switch` 和 `seed-v3-switch` 恢复入口。

冻结输入：

```text
target/self-host/work-4-v10-switch-sources
sourceFiles          41
sourceTreeSha256     d1fca4aa49401d5f376ddfddd2d9325abb33f1424930141f386a58efd3bd2897
runtimeSha256        34cb3f658eae136720dab8c701c7b6ebf924716643d5d74bcf4725c4eb1cf4c8
parser.xts           ed04e2552bb74723315ae65bc240935d75c1c95ba6fbe80e16ec8948aa7a047f
typecheck.xts        496a17e2c7572604310e9ca07b6f86ed0a68432d0dd7ad1c7a775138a69869b6
construction.xts     9a215436a7ff27ab39159a81248445140a7244284e02105b0ea47fae5a555163
c_abi.xts            567d46654fba012b8e7a97101d76e2656be8e0f1c54c4835a42da3e691e450c4
```

两条自举链：

```text
桥接包               target/self-host/work-4-v10-switch-bridge
正向包               target/self-host/work-4-v10-switch-final-candidate
固定 seed 恢复包      target/self-host/work-4-v10-switch-recovery
固定 seed             seed-v3-switch
seed SHA-256          f82bfdccbbd5b0cf3a7d0d5abe7243cb8e76986cc3e8d82bbf26ec8e7f7c07ae
桥接 stage2          11ec1c7af51c5435e11a2386406dcd8e1431de947b923542076182df4ac372e9
四份 stage2/stage3   0a69bac1e1255c823488bf13ef0ce99f3d8d8dc46c863fafda7144514fbb20cb
```

桥接包从 `seed-v3-switch` 构建，除 `compiler/construction.xts` 保持旧的无 `switch` 实现外，其余 40 个文件与最终源码相同。它的 stage2 已能正确解析当前 `switch`，用于构建当前 41 文件的最终正向包；恢复包独立从固定 seed 构建同一最终源码。最终正向包与恢复包的源码逐字节一致，四份 stage2/stage3 一致。v9 stage2 和早先 `work-3-v10-final` stage2 均无法正确编译当前 switch 使用，因此没有用同代自引用的恢复包 stage2 充当 previous。

聚合报告为 [`work-4-v10-switch-final-candidate.json`](../target/self-host/work-4-v10-switch-final-candidate.json)，`success=true`，22/22 通过，报告 SHA-256 为 `ccd443a0a9ae8382278b3d16877d406a350279e40fcd94ddba273c15b91d2c4e`。报告覆盖包资源、ABI、确定性、驱动、格式、接口、标准库、switch、时间、两代 binder/codegen/lexer/loader/parser/typecheck 和编辑器协议。

定向验收同时通过：

- `verify_switch.py` 的 8 个正例和 10 个负例，包括跨模块、Unicode、嵌套、自动退出、payload 收窄及诊断 79–84。
- 完整 interface 套件，包括嵌套 interface 可变字段、127 层 union interface ABI 拒绝和 28 层共享 DAG。
- parser 88 项、binder 33 项、typecheck 119 项和 Rust reference 差分。
- 85 项 C emitter；C 为 1,668,037 字节，单份生成器二进制为 396,024 字节。
- Rust 37 项单元、68 项 CLI、15 项记录和 6 项 unsafe，共 126 项；`cargo fmt --check` 与 Clippy 通过。

`bootstrap/verify_typecheck.py` 现在允许旧、新 Rust reference 的诊断携带可选非空 `code` 字符串；公共必需字段和位置校验未放宽。该调整只修复新 reference 的协议校验，不改变编译器行为。

当前尚未完成的证据是独立审计和正式发布门禁；本次只宣称 macOS arm64 本机自举与集成通过。

## 2026-11-30 · v14 switch selector 与 I/O 联合基线

独立 switch 审计发现的诊断顺序问题已经修复并进入 v14。`compiler/typecheck.xts` 的 `validateSwitchSelector()` 在普通成员访问和联合收窄前要求 selector 的基表达式是标识符，因此 `switch (value.inner.kind)` 和 `switch (value.missing.kind)` 统一报告 `invalid_switch_selector`，范围覆盖完整 selector。`bootstrap/verify_switch.py` 新增两个负例，现为 8 个正例、12 个负例，两代共 40 项。

最终联合包为 `work-3-v14-candidate` 与固定 `seed-v3-switch` 恢复包 `work-3-v14-recovery`。两包各有 42 个相同源码文件，`sourceTreeSha256` 为 `8dc57edbd1b69f6cd6bfb144766fae0db04a2949cef6afe765741e7b8fbc74b6`，`runtimeSha256` 为 `3d645e469a437d976275a8826a24e6bbe96594593975fe93d590c25a77f4ca61`，四份 stage2/stage3 均为 `2f8bb5c9cfd60bc8103dd697a01c6bab62b8a3ffbe90c10f615db66ba01f9255`。完整门禁 [`work-3-v14-final.json`](../target/self-host/work-3-v14-final.json) 为 23/23，报告 SHA-256 为 `d6c5fc0c2e6d4d0f206efc28f821267e46b9d905d2e6e8efa4fbbc0d0ff0e0b3`。

聚合入口现把 `io` 专项和 switch 一样绑定到同一 Rust reference。用当前源码重建 release 后，stage2/stage3 与 reference 通过 119 项类型检查；`cargo test` 为 37 单元、68 CLI、15 records 和 6 unsafe，共 126 项通过。I/O 与深记录链 ABI 的独立对抗审计仍在运行，完成前 v14 只记为当前本机候选。
