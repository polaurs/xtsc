# XTS 自举工程

首个验收宿主为 macOS arm64。`seed.lock` 固定 Rust seed 的源码归档、逐文件摘要、二进制摘要、Rust/Cargo/Clang 身份、目标和构建选项。源码归档保留在 `seeds/`，可以离线重建。

`seed-v0` 保存新增记录语法之前的 Rust 实现。`seed-v1-lexer` 和 `seed-v1-lexer-r2` 归档了早期词法器及其编译器。`seed-v2-selfhost` 保留前一版完整源码引导入口。`seed-v3-switch` 增加判别联合穷尽 `switch`，是 macOS arm64 的固定 Rust seed，SHA-256 为 `f82bfdccbbd5b0cf3a7d0d5abe7243cb8e76986cc3e8d82bbf26ec8e7f7c07ae`。完整的语言和发布验收见 ADR。

## Windows x64

Windows 10/11 x64 使用 LLVM-MinGW 的 x86_64 UCRT 工具链。Windows x64 默认使用[固定 Rust seed](#windows-离线恢复)，首次引导只需 Python 3.9+ 和工具链压缩包。使用 [LLVM-MinGW 20261202 压缩包](https://github.com/mstorsjo/llvm-mingw/releases/download/20261202/llvm-mingw-20261202-ucrt-x86_64.zip) 可以制作便携目录。脚本会在解压前核对 SHA-256，保留工具链中的许可证。每次构建使用新的输出目录。

```powershell
$archive = "$HOME\Downloads\llvm-mingw-20261202-ucrt-x86_64.zip"
py -3 bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64
py -3 bootstrap/verify_windows.py --bundle dist/xtsc-windows-x64
py -3 bootstrap/verify_windows.py --bundle dist/xtsc-windows-x64 --incremental
py -3 bootstrap/verify_json.py --bundle dist/xtsc-windows-x64
py -3 bootstrap/verify_windows_cache.py --bundle dist/xtsc-windows-x64
py -3 bootstrap/verify_collection_order.py --sanitize --bundle dist/xtsc-windows-x64
py -3 bootstrap/verify_http_kv_snapshot.py --bundle dist/xtsc-windows-x64
$xtsc = (Resolve-Path .\dist\xtsc-windows-x64\stage2\xtsc.exe).Path
& $xtsc run examples/main.xts
& $xtsc run examples/http-fetch-async.xts
& $xtsc examples/api.xts --emit=dll -o .\dist\api.dll
```

复制便携版时保留整个目录。`stage2\xtsc.exe` 从相邻的 `sources` 和 `toolchain` 加载标准库、运行库及 Clang。只需运行编译器时无需 Rust 或 Python。也可以省略 `--llvm-mingw`，将 `XTSC_CC` 设为已解压的 LLVM-MinGW `bin\clang.exe` 绝对路径。此时固定 seed 路径会先比对完整的工具链文件树，包括 SDK、库、配置文件和文件名。此时生成的目录不含工具链，后续编译也需要可用的 LLVM-MinGW。

使用 `--seed workspace-rust` 可以显式执行原有的 `cargo build --locked --offline` 开发路径。它需要本机 Rust 和 MSVC，并将实际使用的工作区源码与二进制摘要写入 `report.json`。固定 seed 校验失败会立即中止。已有验证过的 Windows 包时，可复用它的 stage2 和工具链进行下一次构建。

```powershell
py -3 bootstrap/self_host.py --from-stage dist/xtsc-windows-x64 --output target/self-host/windows-next
```

`self_host.py` 将 [Windows 宿主模块](windows/) 放入源码快照的 `compiler` 和 `stdlib`，编译器的解析、类型检查、C 生成和产物发布流程由两个平台共用。自举会比较 stage2 和 stage3 的可执行文件、C 源码、头文件以及正反例诊断。Windows 验收脚本另在仓库外测试中文和空格路径、参数转发、格式化、失败时保留已有产物、动态库导出和运行示例。

Windows 默认整程序构建。生成 `.exe` 或 `.dll` 时可加入 `--incremental` 按模块编译，配合 `--cache-dir` 复用目标文件。[分模块演示与测量](#windows-分模块构建)

运行库通过 Win32 处理进程和文件，通过 Winsock 处理 TCP、UDP，通过 WinHTTP 工作线程处理异步 HTTP 客户端请求。文件覆盖写使用同目录临时文件和按句柄重命名，权限遵循 Windows 文件系统规则。当前覆盖本机回环网络，未覆盖外网 HTTPS、Windows ARM64、MSVC 原生 C 后端或 `.lib` 导入库发布。[更新全局 xtsc](#windows-全局安装)

在仓库中使用 VS Code 扩展时，可将 `staticTs.compilerPath` 设为 `${workspaceFolder}/dist/xtsc-windows-x64/stage2/xtsc.exe`。运行 Rust 和编辑器回归时，请在当前 PowerShell 会话中按顺序执行以下命令，避免两者同时使用 `target/debug/xtsc.exe`。编辑器测试还需要 Node.js 和 npm。Windows 目录联接测试需要在临时目录创建联接的权限。

```powershell
$bundle = (Resolve-Path .\dist\xtsc-windows-x64).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
cargo test --locked --offline
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = (Resolve-Path .\target\debug\xtsc.exe).Path
npm test --prefix editors/vscode
```

### Windows v121

[验收记录](results/2027-01-02-windows-x64-v121.json) · [原生字符串返回](../docs/spec.md#原生字符串返回) · [XMediaBar 与性能](../docs/reviews/xmediabar-language/README.md#v121-开发观察)

使用两个未占用的输出目录。固定种子与 v120 的 stage2 分别从 234 项输入自举。比对两份 `report.json` 中的源码、运行库和工具链摘要，以及两路 stage2、stage3 的编译器、C、头文件和正反例诊断。

```powershell
$archive = (Resolve-Path target/llvm-mingw-20261202-ucrt-x86_64.zip).Path
$previous = (Resolve-Path dist/xtsc-windows-x64-v120).Path
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v121
py -3 -B bootstrap/self_host.py --from-stage $previous --output target/self-host/windows-v121-prev
$bundle = (Resolve-Path dist/xtsc-windows-x64-v121).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
py -3 -B -X utf8 bootstrap/verify_native_return.py --bundle $bundle --sanitize
py -3 -B -X utf8 bootstrap/verify_native_borrow.py --bundle $bundle --sanitize
py -3 -B -X utf8 bootstrap/verify_mutable_text.py --bundle $bundle --sanitize
py -3 -B -X utf8 bootstrap/verify_windows.py --bundle $bundle
py -3 -B -X utf8 bootstrap/verify_windows.py --bundle $bundle --compare-cache
node docs/reviews/xmediabar-language/check.mjs "$bundle\stage2\xtsc.exe" ffi-header ffi-check ffi-borrow ffi-string-copy
py -3 -B -X utf8 bench/native_return.py --baseline $previous --bundle $bundle --runs 20 --output target/native-return.json
```

如果旁边有已构建的 XMediaBar 0.1.16-beta 和 XFrame 0.2.2-dev，还可复测[应用编译开销](../docs/reviews/xmediabar-language/README.md#应用编译开销)。

```powershell
$app = (Resolve-Path ../xmediabar).Path
py -3 -B -X utf8 bench/xmediabar_build.py --baseline $previous --bundle $bundle --app $app --runs 12 --imports --per-compiler --output target/app-perf.json
```

[返回值专项](verify_native_return.py)从生成头分别构建 C11 和 C++20 宿主，执行整程序、分模块和 ASan/UBSan 验收。宿主每次复用文本地址。测试覆盖求值顺序、参数别名、无效视图、丢弃值、局部快照、跨模块缓存变更、长期保存及跨挂起回收。应用层复验在隔离的 XMediaBar 和 XFrame 副本内完成。其余专项见验收记录的 `nativeSuites` 和 `sanitizeFlag`。

### Windows v120

[验收记录](results/2027-01-02-windows-x64-v120.json) · [像素示例](../examples/readonly-pointer.xts) · [指针规则](../docs/spec.md#只读原生指针) · [下游迁移](../docs/reviews/xmediabar-language/README.md#v120-开发观察)

使用两个未占用的输出目录。固定 seed 与 v119 stage2 独立编译相同的 232 项构建输入。比对两份 `report.json` 中的源码清单、运行库和工具链。两路的 stage2 和 stage3 应生成相同的 `xtsc.exe`、`driver.c`、`driver.h`、`xtsc.h`、`check.json` 和 `invalid.check.json`。

```powershell
$archive = (Resolve-Path target/llvm-mingw-20261202-ucrt-x86_64.zip).Path
$previous = (Resolve-Path dist/xtsc-windows-x64-v119).Path
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v120
py -3 -B bootstrap/self_host.py --from-stage $previous --output target/self-host/windows-v120-prev
$bundle = (Resolve-Path dist/xtsc-windows-x64-v120).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
py -3 -B -X utf8 bootstrap/verify_readonly_pointer.py --bundle $bundle --sanitize
py -3 -B -X utf8 bootstrap/verify_binder.py --bundle $bundle --sanitize
py -3 -B -X utf8 bootstrap/verify_native_imports.py --bundle $bundle
py -3 -B -X utf8 bootstrap/verify_import_header.py --bundle $bundle --sanitize
py -3 -B -X utf8 bootstrap/verify_windows.py --bundle $bundle
py -3 -B -X utf8 bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 -B -X utf8 bootstrap/verify_windows_cache.py --bundle $bundle
cargo build --release --locked --offline
py -3 -B -X utf8 bootstrap/verify_typecheck.py --bootstrap "$bundle\stage2\xtsc.exe" --reference target/release/xtsc.exe --sanitize
node docs/reviews/xmediabar-language/check.mjs "$bundle\stage2\xtsc.exe" ffi-header ffi-check ffi-borrow pointer-control readonly-pointer ffi-readonly
```

[指针专项](verify_readonly_pointer.py)分别调用两代编译器，测试 C11 与 C++20 宿主、C++ 反向调用 DLL、嵌套指针、易失读写、偏移溢出、常驻检查和限定符变更。像素循环的 1,024 次扫描各读取 16,384 个 alpha 值，每次替换一个像素，校验和应为 `2089785552`。在同一构建模式下只改参数限定，两个 EXE 应逐字节相同。整程序和分模块均通过 `--no-alloc`，累计 XTS 堆分配为 0 B。

Windows 平台的类型检查器从带宿主替换的源码构建。原始 49 个编译器模块使用原依赖，另行检查 Windows 的 5 个替换模块和驱动入口。对照使用 Rust 发布版。Rust 调试版单独检查 70 分支联合的深层表达式时在此机栈溢出，v120 stage2、stage3 和 Rust 发布版通过了该用例。

从已构建的 XMediaBar 0.1.15-beta 副本及其相邻 XFrame 0.2.1-dev 目录取样。每轮检查两版生成的 PE 相同，41 个模块的缓存命中数量符合预期。下列命令中的应用路径指向**未迁移**的副本，这样 v119 也能处理。

```powershell
py -3 -B bench/xmediabar_build.py --baseline $previous --bundle $bundle --app ../xmediabar --runs 12 --imports
```

| XMediaBar，41 个模块 | v119 总体中位数 | v120 总体中位数 |
| --- | ---: | ---: |
| 无改动，命中 EXE 缓存 | 581.1 ms | 583.8 ms |
| 修改单函数，重编 1 个模块 | 1,013.5 ms | 1,027.1 ms |
| 仅类型检查 | 254.8 ms | 252.6 ms |

两组各 12 轮，无改动构建逐轮耗时变化中位数分别为 +1.40% 和 −1.00%，修改单函数为 +1.58% 和 −2.43%。宿主 C++ 构建及窗口运行分开验证。与 [v119](#windows-v119) 的应用快照不同，不能直接拿两份记录的绝对耗时相减。

### Windows v119

[验收记录](results/2027-01-02-windows-x64-v119.json) · [可变文本示例](../examples/mutable-text.xts) · [存储规则](../docs/spec.md#可变局部字符串) · [开发观察与最小用例](../docs/reviews/xmediabar-language/README.md#v119-开发观察)

固定 seed 和 v118 stage2 从同一份源码独立构建。使用未占用的输出目录。核对两份 `report.json` 的 231 个源文件、运行库和工具链。四份 stage2、stage3 的 `xtsc.exe`、`driver.c`、`driver.h`、`xtsc.h`、`check.json` 和 `invalid.check.json` 应分别逐字节相同。

```powershell
$archive = (Resolve-Path target/llvm-mingw-20261202-ucrt-x86_64.zip).Path
$previous = (Resolve-Path dist/xtsc-windows-x64-v118).Path
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v119
py -3 -B bootstrap/self_host.py --from-stage $previous --output target/self-host/windows-v119-prev
$bundle = (Resolve-Path dist/xtsc-windows-x64-v119).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
py -3 -B -X utf8 bootstrap/verify_mutable_text.py --bundle $bundle --sanitize
py -3 -B -X utf8 bootstrap/verify_gc.py --bundle $bundle
py -3 -B -X utf8 bootstrap/verify_no_alloc.py --bundle $bundle --sanitize
py -3 -B -X utf8 bootstrap/verify_native_borrow.py --bundle $bundle --sanitize
py -3 -B -X utf8 bootstrap/verify_windows.py --bundle $bundle
py -3 -B -X utf8 bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 -B -X utf8 bootstrap/verify_windows_cache.py --bundle $bundle
node docs/reviews/xmediabar-language/check.mjs "$bundle\stage2\xtsc.exe" ffi-header ffi-check ffi-borrow mutable-text mutable-alias
```

[局部存储专项](verify_mutable_text.py)验证旧值、复合赋值、交叉引用、别名、捕获、异步诊断、跨模块修改与容量边界。包括 128 步按内容核对的混合写入和最长 8,193 个 UTF-16 码元的替换。另在本机回环连接中，连续 8 个请求各自填满 2,048 码元的请求区，再写入堆、引用旧值、缩回短文本。[GC 专项](verify_gc.py)在 Windows 读取进程峰值工作集，保留跨模块调用和挂起期间的存活量检查。

#### 可变文本计时

在其余回归结束后，单独执行[同负载对照](../bench/mutable_text.py)。两版编译相同的 XTS 和 C 输入。同步原生函数逐个检查 UTF-16 码元，避免只读取长度时优化器省略数据写入。每组预热 4 次，轮换启动次序计时 21 轮。表中是未插桩进程内循环耗时的中位数，单位为毫秒。内存计数由单独的 `--metrics` 构建提供。

```powershell
py -3 -B bench/mutable_text.py --baseline $previous --bundle $bundle --runs 21
py -3 -B bench/mutable_text.py --baseline $previous --bundle $bundle --runs 21 --incremental
```

| 负载 | 迭代次数 | 整程序 v118 → v119 | 分模块 v118 → v119 |
| --- | ---: | ---: | ---: |
| 不可变局部对照 | 1,000,000 | 12.615 → 11.184 | 12.691 → 12.420 |
| `s = s + i` | 1,000,000 | 15.896 → 11.800 | 16.295 → 12.933 |
| `s += i` | 1,000,000 | 16.084 → 12.806 | 16.250 → 12.797 |
| 循环外声明，每轮重置后追加 | 1,000,000 | 14.958 → 12.089 | 16.192 → 12.635 |
| 64 码元前缀拼接数字后替换 | 100,000 | 7.131 → 3.347 | 6.823 → 3.027 |

三种短文本写法的累计分配均从 13,777,780 B 降到 0 B。未插桩进程的峰值工作集中位数从 20.22 降至 6.77 MiB。长文本的累计申请量仍为 13,777,780 B，退出时存活量从 13,777,780 B 降至 0 B，峰值工作集从 20.99 降至 6.77 MiB。复用已有块时计数器仍累加有效载荷。不可变对照两版均为 0 B。

#### XMediaBar 编译耗时

使用已构建的 XMediaBar 0.1.14-beta 和相邻的 XFrame 0.2.1-dev。[对照脚本](../bench/xmediabar_build.py)默认要求跨版本 PE 完全一致。v119 的 C 输出有 5 个局部字符串改变了存储方式，分模块 PE 增加 2,560 字节。这里显式使用 `--per-compiler`，分别验证每版初始构建的无缓存和冷缓存产物，再对照每次热缓存命中。计时完成后逐一重放全部修改，每一份增量 PE 都要与对应版本的无缓存重建一致。入口检查统一标准库路径，仍要求两版 JSON 逐字节相同。

```powershell
py -3 -B bench/xmediabar_build.py --baseline $previous --bundle $bundle --app ../xmediabar --runs 12 --imports --per-compiler --output target/v119-paired.json
```

| Release 步骤 | 第一组 12 轮中位数，毫秒，v118 → v119 | 第二组 12 轮中位数，毫秒，v118 → v119 |
| --- | ---: | ---: |
| 入口检查和 JSON 输出 | 167 → 166 | 143 → 143 |
| 无改动增量构建 | 450 → 456 | 379 → 372 |
| 修改单函数的增量构建 | 798 → 829 | 686 → 683 |

两组中，v119 无改动时快 12 轮，修改单函数时快 11 轮。没有观察到稳定的编译提速或回退。这里计时的是 xtsc 进程，宿主 C++ 编译、打包和窗口运行独立验证。安装和 PATH 复验见 [Windows 全局安装](#windows-全局安装)。

### Windows v118

[验收记录](results/2027-01-01-windows-x64-v118.json) · [导入头与 ABI](../docs/spec.md#原生导入头文件) · [宿主适配](../docs/reviews/xmediabar-language/README.md#v118-开发观察)

固定 seed 和 v117 的 stage2 分别生成 v118。两个输出目录都应使用新路径。对照两份 `report.json` 的 230 项源码、源码树和运行库摘要。再核对两个目录里 stage2 与 stage3 的 `xtsc.exe`、`driver.c`、`driver.h`、`xtsc.h`、`check.json` 和 `invalid.check.json`。

```powershell
$archive = (Resolve-Path target/llvm-mingw-20261202-ucrt-x86_64.zip).Path
$previous = (Resolve-Path dist/xtsc-windows-x64-v117).Path
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v118
py -3 -B bootstrap/self_host.py --from-stage $previous --output target/self-host/windows-v118-prev
$bundle = (Resolve-Path dist/xtsc-windows-x64-v118).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
py -3 -B -X utf8 bootstrap/verify_import_header.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_native_borrow.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_windows.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 -B bootstrap/verify_windows_cache.py --bundle $bundle
node --test editors/vscode/test/*.test.js
```

[导入头专项](verify_import_header.py)用 C11 和 C++20 编译并交叉调用宿主，覆盖记录布局、借用、UTF-16、指针回写、重复包含、前缀选择、条件分支和失败保护。跨模块冲突经过普通检查、常驻检查、头文件、C、目标文件、整程序与分模块构建验证。Windows DLL 用例还将导出的 `.d.xts` 重新导入，核对原始链接名。

已有 XMediaBar 构建产物时，可以额外测量[检查、生成宿主头和增量构建](../bench/xmediabar_build.py)。脚本复制编译输入，验证检查 JSON、头文件与构建产物的一致性。入口检查统一指定候选包的标准库路径，避免诊断中的绝对路径随版本改变。宿主头单独计时，增量构建只测 xtsc 的可执行文件步骤。

```powershell
py -3 -B bench/xmediabar_build.py --baseline $previous --bundle $bundle --app ../xmediabar --runs 24 --imports --output target/v118-paired.json
```

XMediaBar 0.1.14-beta 和 XFrame 0.2.1-dev 的 37 模块版本，在本机 24 轮交替测试中取得以下中位数。每个步骤都包含进程启动。

| Release 步骤 | v117 | v118 |
| --- | ---: | ---: |
| 入口检查及 JSON 输出 | 188 ms | 181 ms |
| 生成 20 个宿主声明，不使用缓存 | — | 55 ms |
| 生成相同声明，缓存命中 | — | 60 ms |
| 无改动增量构建 | 418 ms | 395 ms |
| 修改一个函数后的增量构建 | 687 ms | 690 ms |

24 轮共 48 对可执行文件摘要一致。单函数修改时两版各快 12 轮。另一组 12 轮的无改动构建中位数分别为 375 和 396 毫秒，方向相反。两组数据不足以说明稳定的编译提速或回退。小头文件命中缓存仍需启动进程、加载模块并校验输入。需要减少宿主构建开销时，先按声明依赖决定是否调用生成步骤，再用头文件内容决定是否重新编译宿主对象。

### Windows v117

[验收记录](results/2027-01-01-windows-x64-v117.json) · [表达式示例](../examples/expressions.xts) · [语言规则](../docs/spec.md#复合赋值条件表达式和整数进制) · [XMediaBar 开发观察](../docs/reviews/xmediabar-language/README.md#v117-开发观察)

本轮 Windows 自举编译器支持 10 种复合赋值、条件表达式、十六进制和二进制整数、无插值的反引号常量。下面使用固定 Rust 种子和上一版 stage2 独立构建。输出目录必须是新目录。固定种子只用来引导和对照旧语法，新示例请用 v117 的自举驱动运行。

```powershell
$archive = (Resolve-Path target/llvm-mingw-20261202-ucrt-x86_64.zip).Path
$previous = (Resolve-Path dist/xtsc-windows-x64-v116-2-r1).Path
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v117
py -3 -B bootstrap/self_host.py --from-stage $previous --output target/self-host/windows-v117-prev
$bundle = (Resolve-Path dist/xtsc-windows-x64-v117).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
py -3 -B -X utf8 bootstrap/verify_lexer.py --bundle $bundle --reference bootstrap/seeds/seed-windows-x64-v1-r2/xtsc.exe --sanitize --output target/lexer-v117.json
py -3 -B bootstrap/verify_parser.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_expressions.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_format.py --bundle $bundle
py -3 -B bootstrap/verify_record_return.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_callback_return.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_windows.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 -B bootstrap/verify_windows_cache.py --bundle $bundle
& "$bundle\stage2\xtsc.exe" run examples/expressions.xts --release --incremental --no-alloc
```

两个来源的 stage2 和 stage3 均使用 230 项相同的源码，六项产物逐字节相同。无缓存、冷缓存、热缓存构建的 95 个分模块 PE 一致，两种编译模式各检查 51 个运行输出。反引号静态文本可直接指向只读数据。临时文本寿命用动态插值测试，选中的 64 个 UTF-16 码元留在局部槽内，65 个码元按需分配并在作用域结束时释放。1,000 轮共 1,500 个长结果的累计分配为 195,000 B，结束时存活量为 0 B。

XMediaBar 0.1.13-beta 未改源码的编译测试使用同一份宿主导入库和资源对象。12 轮配对按次序交替运行，每对 EXE 一致。布局测试在临时目录自动改写 0.1.13-beta 的 `bar_layout.xts`。也可通过 `--after` 提供自己改写的文件，两份文件都必须导出相同的 `arrange` 和 8 个字段。原应用和 XFrame 均使用临时副本。以下命令假设原应用已生成 `build/xmb_resource.obj` 和 `build/xmbhost.lib`。

```powershell
py -3 -B bench/xmediabar_build.py --baseline $previous --bundle $bundle --app ../xmediabar --runs 12 --output target/compile-v117.json
py -3 -B bench/layout_expressions.py --bundle $bundle --before ../xmediabar/src/bar_layout.xts --runs 31
```

| 增量构建 | v116.2-r1 中位数 | v117 中位数 | v117 较快轮数 | 配对变化中位数 |
| --- | ---: | ---: | ---: | ---: |
| 无改动 | 606 ms | 592 ms | 6 / 12 | +3.14% |
| 单函数修改 | 980 ms | 971 ms | 7 / 12 | −0.65% |

两列耗时分别取中位数，最后一列先按每一对样本计算变化百分比再取中位数。两项的 p95 均略有上升，当前样本未体现稳定的构建提速。布局的 1,048,576 组输入逐字段相等。改写前后整程序耗时中位数为 13.56 和 13.27 ms，分模块为 13.28 和 13.31 ms。四组 XTS 累计堆分配均为 0 B。渲染核对另用 WARP 和下游离屏测试。

### Windows v116.2

[验收记录和配对时间](results/2027-01-01-windows-x64-v116-2.json) · [缓存规则](../docs/spec.md#3-编译器和构建) · [应用编译基准](../bench/xmediabar_build.py)

v116.2 增加分模块 EXE 缓存，v116.2-r1 减少无变化的文件替换。两个版本都逐次运行 Clang 预处理。驱动让第一个外部 C 文件、XTS 生成代码的预处理和工具链内容校验并行。直接链接只适用于已校验的 LLVM-MinGW 20261202 x64 静态链接命令。额外的原生对象、库和包清单中的系统库必须保持声明顺序。

每个编译器和入口最多缓存一份最终 EXE。命中需要核对全部链接参数、模块归档、启动文件和实际库内容。外部文件在校验和链接期间保持只读共享。薄归档、位码和无法排除隐式依赖的对象会跳过 EXE 缓存。设置 `LIB` 或 `LIBRARY_PATH`、使用 DLL、整程序或不匹配的工具链时仍由 Clang 链接。

- `xtsc: executable cache hit` 表示复用校验过的映像。r1 在持有输出目录锁时逐字节比较已有 EXE，内容一致就保留原文件，否则从私有暂存目录原子发布。生成的头文件始终参与发布事务。`xtsc run` 在私有目录运行程序。
- `miss` 表示实际链接，成功后更新缓存。失败保留之前的成功条目。`unavailable` 表示无法确认全部输入，执行本次链接。
- `XTSC_BUILD_TIMINGS=1` 配合 `--verbose` 输出阶段耗时。`linker=lld-archive` 表示选用了直接链接路径。判断本轮是否运行 LLD 要看 EXE 缓存状态。计时中的 `link` 包含原生任务收尾、链接输入校验及必要的链接操作，最终发布在这一计时范围之外。

以下命令使用页首的 `$archive`，复用已有完整包时从 `$bundle` 开始。两次构建使用同一入口和缓存，首次应包含 `miss`，第二次应包含 `hit`，两次运行都输出 `48890`。

```powershell
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v116-2-r1
py -3 -B bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-v116-2 --output target/self-host/windows-v116-2-r1-prev
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v116-2-r1).Path
$cache = Join-Path $env:TEMP ("xtsc-image-" + [guid]::NewGuid())
$exe = "$cache\demo.exe"
New-Item -ItemType Directory -Path $cache | Out-Null
foreach ($stage in 'stage2','stage3') {
    & "$bundle\$stage\xtsc.exe" examples/native-borrow/main.xts --link examples/native-borrow/reader.c --release --incremental --cache-dir $cache --verbose -o $exe
    if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
    & $exe
}
py -3 -B bootstrap/verify_windows_cache.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 -B bootstrap/verify_packages.py --bundle $bundle
py -3 -B bootstrap/verify_check_server.py --bundle $bundle
py -3 -B bootstrap/benchmark.py --bundle $bundle --workload compiler --samples 1 --output target/compiler-v116-2-r1.json
py -3 -B bootstrap/benchmark.py --bundle $bundle --incremental --compare-bundle dist/xtsc-windows-x64-v116-1 --profile release --samples 15 --output target/module-v116-2-r1.json
```

对照 XMediaBar 时，先在相邻应用仓库完成一次 `./build.ps1 build`，准备宿主导入库和资源对象。回到 xtsc 仓库执行以下命令。脚本只修改临时副本，每轮等长改写一个函数，再以上一轮修改结果测无改动构建。两版交替先后顺序并使用独立缓存，逐对核对 EXE、模块命中数和缓存状态，首尾对照无缓存分模块构建。

```powershell
py -3 -B bench/xmediabar_build.py --baseline dist/xtsc-windows-x64-v116-1 --bundle $bundle --app ../xmediabar --runs 12 --output target/xmediabar-v116-2-r1.json
```

在同一台 Windows x64 主机上按轮交替执行两个版本。表内时间为各组的中位数，单位为毫秒。末列先计算每对样本的变化比例，再取中位数。不同组的机器负载和测量范围不同，只在同一行内比较。

| Release 增量构建 | v116.1 | v116.2-r1 | r1 更快的轮数 | 配对变化 |
| --- | ---: | ---: | ---: | ---: |
| XMediaBar 无改动 | 951 | 524 | 12/12 | −46.1% |
| XMediaBar 修改单个函数 | 1,115 | 891 | 12/12 | −19.9% |
| 52 模块无改动 | 387 | 279 | 15/15 | −28.5% |
| 52 模块修改私有函数体 | 555 | 546 | 8/15 | −0.3% |
| 52 模块修改公开布局 | 552 | 586 | 5/15 | +3.6% |
| XMediaBar 完整脚本无改动 | 2,947 | 2,326 | 8/8 | −15.9% |
| XMediaBar 完整脚本修改单个函数 | 3,083 | 2,937 | 4/8 | +0.8% |

XMediaBar 计时固定为 0.1.12-dev 和 XFrame 0.2.1-dev。前两行包含启动、编译和发布，命中 37/37 或 36/37 个模块，24 对 EXE 逐字节一致。无改动时，预处理和工具链校验合计中位数为 334 毫秒，链接阶段为 29 毫秒。52 模块的公开布局修改会重编两个单元，这组观察到回退。三个场景都核对了运行结果，私有函数和公开布局的最终产物也与干净构建一致。

最后两行还计入 PowerShell 启动、原生宿主检查和 GUI 发布。原脚本配 v116.1，新脚本在调用 r1 时恢复启动 PowerShell 时的 `LIB` 和 `INCLUDE`。16 对 CLI 和 GUI 的内容相同，48 个宿主相关文件的摘要和时间戳未变。无改动时 r1 保留 CLI 时间戳。单函数修改时两边各快 4 次，p95 从 4.30 秒升至 5.68 秒，完整脚本尚未体现稳定收益。

另测 v116.2 初版与 r1。在系统临时目录中各 8 轮，无改动中位数为 570 和 572 毫秒，修改函数为 840 和 887 毫秒。再用同一份源码交替切换目录和编译器，每个目录各 8 轮。无改动时工作区从 1,018 降至 796 毫秒，系统临时目录从 960 降至 778 毫秒。修改函数时工作区为 1,267 和 1,264 毫秒，系统临时目录为 1,375 和 1,355 毫秒。两组负载不同，发布和退出也有波动。r1 可验证的行为是命中后不重写相同的普通文件，具体节省的时间随环境变化。

两版 XMediaBar 分别通过离线测试、整程序和分模块的 299 步隐藏交互。0.1.12-dev 的 158 张 PNG 和 0.1.13-beta 的 162 张 PNG 各自在两种模式间逐字节一致。渲染使用 WARP。交互和渲染期间 XTS 堆累计分配均为 0 B，不含宿主和驱动。

曾单独尝试按依赖清单缓存预处理结果。新文件会改变 `__has_include` 的判断，旧清单中没有这个文件。即便头文件内容相同，`__MINGW64_PASTE2(__TIME,__)` 也能拼出随时间变化的宏。两种情况都已加入回归，交付版继续使用本轮预处理结果。

### Windows v116.1

[验证记录与原始计时](results/2027-01-01-windows-x64-v116-1.json) · [原生依赖](../docs/packages.md#xframe-和原生链接) · [缓存回归](verify_windows_cache.py)

整程序和分模块构建都能复用包清单与 `--link` 引入的外部 C 对象。第一次运行以下命令填充空缓存，第二次会报告 `native C object cache hit`。两次都应打印 `48890`。运行前先按页首说明准备固定的 LLVM-MinGW 归档，已有完整包时可从设置 `$bundle` 开始。

```powershell
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v116-1
py -3 -B bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-v116 --output target/self-host/windows-v116-1-prev
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v116-1).Path
$xtsc = "$bundle\stage2\xtsc.exe"
$cache = Join-Path $env:TEMP ("xtsc-native-" + [guid]::NewGuid())
1..2 | ForEach-Object {
    & $xtsc run examples/native-borrow/main.xts --link examples/native-borrow/reader.c --release --incremental --cache-dir $cache --verbose
}
py -3 -B bootstrap/verify_windows_cache.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 -B bootstrap/verify_packages.py --bundle $bundle
py -3 -B bootstrap/benchmark.py --bundle $bundle --workload compiler --samples 1 --output target/self-host/windows-v116-1-compiler.json
```

在同一份 XMediaBar 快照上交替调用 v116 和 v116.1，固定宿主导入库和资源对象。两版均使用 `--locked --release --incremental` 和独立缓存。每轮等长修改一个函数内的字符串。下表是含进程启动和最终链接的耗时中位数。每对 EXE 逐字节一致。

| 应用快照 | 配对轮数 | 无改动 | 单函数改动 | 改动后命中的 XTS 模块 |
| --- | ---: | ---: | ---: | ---: |
| XFrame 0.2.0-dev | 10 | 1.30 → 0.81 秒 | 1.44 → 0.91 秒 | 37/38 |
| 迁移后，XFrame 0.2.1-dev | 6 | 1.60 → 1.04 秒 | 1.91 → 1.35 秒 | 36/37 |

两份快照的测量时段和源码不同，按行比较。无缓存整程序构建没有观察到稳定提速。原快照的完整脚本另测 6 轮，采用增量编译并复用宿主库、辅助程序和资源后，单函数改动从 5.38 秒降至 1.91 秒。迁移后仅对新脚本计时，无改动为 2.34 秒，单函数改动为 2.77 秒。整程序和分模块构建分别通过 294 步隐藏界面测试，155 张离线渲染图一致。

有同级 XMediaBar 和 XFrame 项目时，可用[应用编译基准](../bench/xmediabar_build.py)复测。先在 XMediaBar 下运行一次 `./build.ps1 build`，准备 `build/xmb_resource.obj` 和 `build/xmbhost.lib`。然后在 xtsc 仓库运行以下命令。脚本只改临时副本中的 `src/ui.xts`，每次修改后直接测量下一轮无改动构建。它逐对核对 EXE 和模块命中数，检查候选版的原生缓存命中，并在首尾对照禁用缓存的分模块构建。计时不含 PowerShell 构建脚本或应用运行时间。

```powershell
py -3 -B bench/xmediabar_build.py --baseline dist/xtsc-windows-x64-v116 --bundle $bundle --app ../xmediabar --runs 10 --output target/xmediabar-build.json
```

用这份脚本单独复测迁移后的项目，10 轮无改动中位数从 986 降至 640 毫秒，单函数修改从 1,140 降至 764 毫秒。20 对 EXE 一致。脚本使用自举测试的精简环境，测量时段与前表不同。各组原始时间分别保存在验收记录的 `xmediabar.migrated.compiler` 和 `xmediabar.migrated.repeat`。

另在迁移后的固定快照上，将 XFrame 的 `graphics.c` 与预先编译的同源 `.obj` 交替链接。10 对无改动构建均命中 37 个 XTS 模块，EXE 一致。传入 `.obj` 后，每对总耗时差的中位数为 99 毫秒，链接相关步骤为 86 毫秒。该实验不含预编译对象的准备时间，只用于估算重新预处理与缓存恢复的开销。开发构建仍从 C 源码开始，确保头文件变化生效。

### Windows v116

[验证记录](results/2027-01-01-windows-x64-v116.json) · [示例](../examples/value-switch.xts) · [整数和字符串分派规则](../docs/spec.md#整数和字符串-switch)

从仓库根目录使用固定种子与完整 v115 包各构建一次。两条引导路径使用上面的 LLVM-MinGW 归档或已打包工具链。已有本轮完整目录时从设置 `$bundle` 开始。

```powershell
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v116
py -3 -B bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-v115 --output target/self-host/windows-v116-verify
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v116).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
py -3 -B bootstrap/verify_parser.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_binder.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_value_switch.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_switch.py --bundle $bundle
py -3 -B bootstrap/verify_string_equality.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_async_lifetime.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_windows.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 -B bootstrap/verify_windows_cache.py --bundle $bundle
py -3 -B bootstrap/verify_check_server.py --bundle $bundle
py -3 -B bootstrap/verify_format.py --bundle $bundle
node --test editors/vscode/test/*.test.js
node docs/reviews/xmediabar-language/check.mjs "$bundle\stage2\xtsc.exe" switch-i32 switch-string switch-expression switch-union
py -3 -B bench/value_switch.py --bundle $bundle --runs 31
```

有同级 XMediaBar 源码时，可运行以下两项对照。第一项在临时目录替换宿主，比较名称、绘制函数选择和动作调用序列。第二项仅读取场景名和动作键，生成独立计时程序。省略 `--src` 的基准使用合成数据。两项都不会修改或启动应用。

```powershell
py -3 -B bootstrap/verify_value_routes.py --bundle $bundle --src ..\xmediabar\src
py -3 -B bench/value_switch.py --bundle $bundle --src ..\xmediabar\src --runs 31
```

便携包的 `stage2` 和 `stage3` 均在带中文和空格的路径、仅含 System32 的 PATH 中验证。全局更新和安装后复验见 [Windows 全局安装](#windows-全局安装)。

### Windows v115

[验证记录](results/2027-01-01-windows-x64-v115.json) · [同步原生读取示例](../examples/native-borrow/main.xts) · [参数寿命规则](../docs/spec.md#原生字符串参数借用)

从仓库根目录运行。使用上面的 LLVM-MinGW 归档和完整 v114 包分别自举，两个输出目录须尚不存在。已有便携包时从设置 `$bundle` 开始。

```powershell
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v115
py -3 -B bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-v114 --output target/self-host/windows-v115-verify
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v116).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
py -3 -B bootstrap/verify_native_borrow.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_native_imports.py --bundle $bundle
py -3 -B bootstrap/verify_string_borrow.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_string_return.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_record_return.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_no_alloc.py --bundle $bundle
py -3 -B bootstrap/verify_no_gc.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 -B bootstrap/verify_windows_cache.py --bundle $bundle
py -3 -B bootstrap/verify_format.py --bundle $bundle
py -3 -B bootstrap/verify_check_server.py --bundle $bundle
node --test editors/vscode/test/*.test.js
py -3 -B bench/native_borrow.py --bundle $bundle --runs 41 --count 10000
py -3 -B bench/native_borrow.py --bundle $bundle --runs 41 --count 1000000
```

[借用验收](verify_native_borrow.py)用同一份 C 代码对比普通和借用声明，检查 64 与 65 个 UTF-16 码元的内容、连续实参、别名逃逸、异步限制、声明回链和等长编辑后的缓存。计时脚本另行编译不带 `--metrics` 的 Release 程序，轮换启动顺序，排除进程启动和结果输出。

有 XFrame 代码和 Windows 桌面时，运行 `py -3 -B bootstrap/verify_window_text.py --bundle $bundle --xframe ../xframe`。[隐藏窗口测试](verify_window_text.py)针对 XFrame `09e71db`，只在临时副本中给 `fontFamily`、`measure`、`label` 增加标注。对比 128 个动态标签、64 个缓存项、画布像素校验值和 XTS 堆计数。原生布局和字体缓存的开销由 XFrame 管理。

### Windows v114

[验证记录](results/2027-01-01-windows-x64-v114.json) · [记录数组示例](../examples/record-arrays.xts) · [静态表和切片规则](../docs/spec.md#模块常量与定长数组)

以下命令从仓库根目录执行。分别使用上方的 LLVM-MinGW 归档和 v113 完整目录，两个输出目录须尚不存在。使用便携包时从设置 `$bundle` 开始。比较两个 `report.json` 的源码清单、运行库、工具链、stage2 和 stage3 产物摘要。

```powershell
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v114
py -3 -B bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-v113 --output target/self-host/windows-v114-verify
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v114).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
py -3 -B bootstrap/verify_arrays.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_constants.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_nullable.py --bundle $bundle
py -3 -B bootstrap/verify_borrowed_records.py --bundle $bundle
py -3 -B bootstrap/verify_callable_records.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 -B bootstrap/verify_windows_cache.py --bundle $bundle
py -3 -B bootstrap/verify_format.py --bundle $bundle
py -3 -B bootstrap/verify_check_server.py --bundle $bundle
node --test editors/vscode/test/*.test.js
py -3 -B bench/record_arrays.py --bundle $bundle --runs 48
```

[数组验收](verify_arrays.py)核对整项复制、字段写入、索引求值次数、可空提升与收窄、边界陷阱、静态字符串、非法存储、单份表数据、补全和跨模块跳转。运行时模拟每个位置的资源创建失败。依赖表改值、增行、恢复时比较检查服务与独立诊断，并逐字节比较缓存与全新构建的 PE。

如果本机有两个相邻项目，还可以在 Windows 桌面运行以下独立检查。第一项复制 XFrame 到临时目录，创建隐藏窗口、释放并重建画布，然后逆序关闭。第二项读取 XMediaBar 原有的 41 条搜索配置，按编号 19 补齐兜底项。两个项目的源码保持不变。

```powershell
py -3 -B bootstrap/verify_window_slots.py --bundle $bundle --xframe ..\xframe
py -3 -B bench/record_arrays.py --bundle $bundle --runs 48 --search ..\xmediabar\src\prefs\search.xts
```

[基准](../bench/record_arrays.py)每组先预热 4 次，再轮换顺序，每次启动独立 Release 进程，只计程序内部循环。164 万次查找分别核对元数据总和和 4 万次精确标题命中。180 万次槽位更新用同一校验和比较并行整数数组、双字段记录、可空双字段记录、带窗口和可空画布的可空记录。分配计数单独采样，结果不包含绘图、输入或原生搜索。

### Windows v113

[验证记录](results/2027-01-01-windows-x64-v113.json) · [模块常量示例](../examples/module-constants.xts) · [语义和边界](../docs/spec.md#模块常量与定长数组)

在仓库根目录使用上方的 LLVM-MinGW 归档和已有的 v112 目录。两条自举命令分别写入尚不存在的目录。使用便携包时可以从设置 `$bundle` 开始。两个 `report.json` 中的源码清单、运行库以及 stage2、stage3 的产物摘要应逐项相同。

```powershell
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v113
py -3 -B bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-v112 --output target/self-host/windows-v113-verify
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v113).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
py -3 -B bootstrap/verify_constants.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_windows.py --bundle $bundle
py -3 -B bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 -B bootstrap/verify_windows_cache.py --bundle $bundle
py -3 -B bootstrap/verify_format.py --bundle $bundle
py -3 -B bootstrap/verify_check_server.py --bundle $bundle
node --test editors/vscode/test/*.test.js
py -3 -B bench/module_constants.py --bundle $bundle --runs 40
```

[常量检查](verify_constants.py)覆盖跨文件别名、前向引用、作用域、UTF-16 长度、`f32` 舍入和长度溢出。把依赖中的计数从 2 改为 3、单独改同宽字符串、最后恢复原值，核对常驻检查服务与单次诊断，比较分模块有无缓存时的 PE。另在两代编译器上使用 ASan 和 UBSan 运行生成的 C。其他语言与图形回归复用 [v112](#windows-v112) 和 [Windows 通用测试](#windows-v108) 的命令，保持 `$bundle` 指向 v113。

[常量基准](../bench/module_constants.py)让同一个消费模块从四种单码元字符串中循环取值，与另一个模块的函数返回值或导出常量比较。每轮 200 万次比较，必须恰好命中 50 万次。另对 1,000 个函数做 CLI 类型检查，三个文件仅数组长度位置的 `3`、`N`、`n` 不同。预热 4 次后轮换顺序，报告中位数和 p95。分配统计独立采样，不计入运行耗时。

在本机 Windows x64 上，40 轮测量的中位耗时如下。每种读取方式的独立 `--metrics` 检查都记录了 0 B 堆分配。三个 1,000 函数文件的检查中位数为 32.77、33.06 和 32.00 毫秒，包含进程启动与 JSON 输出。结果仅覆盖该比较循环和命令行检查。

| Release 构建 | 跨模块函数返回字符串 | 导出字符串常量 |
| --- | ---: | ---: |
| 整程序 | 0.829 ms | 0.757 ms |
| 分模块 | 4.706 ms | 0.839 ms |

### Windows v112

[验证记录](results/2027-01-01-windows-x64-v112.json) · [字符串比较示例](../examples/string-equality.xts) · [语言规则](../docs/spec.md#22-数值和字符串)

使用上方的 LLVM-MinGW 归档和上一版便携目录，分别从固定 seed 和 v111.1 stage2 构建。两个输出目录必须尚不存在。直接使用便携包时从设置 `$bundle` 开始。对照两个 `report.json`，源码清单、运行库、两代编译器和诊断摘要均应相同。

```powershell
py -3 -B bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v112
py -3 -B bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-v111-1 --output target/self-host/windows-v112-verify
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v112).Path
$env:Path = "$bundle\toolchain\bin;$env:Path"
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
py -3 -B bootstrap/verify_native_imports.py --bundle $bundle
py -3 -B bootstrap/verify_string_equality.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_string_borrow.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_string_return.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_record_return.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_async_lifetime.py --bundle $bundle --sanitize
py -3 -B bootstrap/verify_no_alloc.py --bundle $bundle
py -3 -B bootstrap/verify_no_gc.py --bundle $bundle
py -3 -B bench/string_equality.py --bundle $bundle --runs 40
```

其余回归复用 [Windows 通用测试](#windows-v108)和 [v111.1 的本地包及构造测试](#windows-v1111)，保持 `$bundle` 指向 v112。[原生导入检查](verify_native_imports.py)比较单次检查、常驻编辑、条件编译和构建诊断。[字符串回归](verify_string_equality.py)覆盖 UTF-16、内嵌 NUL、别名、判别联合、空值收窄、求值顺序、跨模块与异步作用域。两个操作数分别生成长 65 码元的字符串时，1,000 次比较累计分配 260,000 B，循环结束后 `heapUsed` 为 0。长度为 64 时累计分配为 0。

[动态标签对照](../bench/string_equality.py)在同一个 v112 stage2 下生成 `0%` 到 `9999%`，匹配 `9999%` 并验证唯一命中位置。旧写法为长度相同且 `strings.startsWith`。Release 每种写法预热 4 个进程，轮换测量 40 个进程，只计 1 万次格式化和比较的循环。分配量另开 `--metrics` 构建测量。

| 构建 | 写法 | 中位数 µs | P95 µs | XTS 累计堆分配 B |
| --- | --- | ---: | ---: | ---: |
| 整程序 | `same` | 122.45 | 147.30 | 97,780 |
| 整程序 | `==` | 60.25 | 69.80 | 0 |
| 分模块 | `same` | 143.15 | 169.50 | 97,780 |
| 分模块 | `==` | 64.15 | 75.90 | 0 |

本组测量包含临时文本存储策略的差异。普通 C 调用仍可能保留传入文本。独立的原生读取实验中，1 万和 100 万次动态文本入参分别累计分配 97,780 B 和 13,777,780 B。实际应用的内存占用需要单独测量。

### Windows 全局安装

验收通过后，在新的 PowerShell 会话中从仓库根目录更新当前用户的全局命令。使用本轮验收目录，确保 `$HOME\.local\bin` 已在 PATH 中。安装器在替换链接前用新编译器检查随包提供的本地包示例及锁文件。本地包示例应输出 `42`，字符串示例应依次输出 `true`、`true`、`false`，模块常量示例应依次输出 `Views`、`9`、`42`，记录数组示例应依次输出 `3`、`true`，原生字符串借用示例应输出 `48890`，原生字符串返回示例应输出 `Tab 1` 和 `Tab 2`。

```powershell
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v121).Path
py -3 -B bootstrap/install.py --bundle $bundle
if ($LASTEXITCODE -ne 0) { throw "xtsc installation failed" }
$command = (Get-Command xtsc -ErrorAction Stop).Source
if ((Get-FileHash $command).Hash -ne (Get-FileHash "$bundle\stage2\xtsc.exe").Hash) {
    throw "PATH resolves to a different compiler: $command"
}
xtsc run examples/packages/demo/main.xts --locked --release --incremental --no-alloc
xtsc run examples/string-equality.xts --release --incremental --no-alloc
xtsc run examples/module-constants.xts --release --incremental --no-alloc
xtsc run examples/record-arrays.xts --release --incremental --no-alloc
xtsc run examples/native-borrow/main.xts --release --incremental --link examples/native-borrow/reader.c
xtsc run examples/native-return/main.xts --release --incremental --link examples/native-return/host.c
xtsc run examples/mutable-text.xts --release --incremental --no-alloc --metrics
xtsc run examples/readonly-pointer.xts --release --incremental --no-alloc --metrics
```

只读指针示例应依次输出 `128` 和 `255`。可变文本示例应依次输出 `Track 1`、`Track 2`、`Track 3`、`Volume 80%`，标准错误中 `allocatedBytes` 和 `heapUsed` 均为 0。全局更新后用 PATH 命令复验受影响的下游项目。

### Windows v111.1

[本地包用法](../docs/packages.md) · [矩阵填充对照](../docs/graphics.md#跨模块构造成本) · [验证与性能记录](results/2027-01-01-windows-x64-v111-1.json)

本版从固定种子和 v108-r1 的 stage2 分别引导。两条路径共用同一份 LLVM-MinGW。输出目录必须尚不存在。使用已解压的便携包时，从设置 `$bundle` 开始。

```powershell
py -3 bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v111-1
py -3 bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-v108-r1 --output target/self-host/windows-v111-1-verify
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v111-1).Path
$xtsc = "$bundle\stage2\xtsc.exe"
$env:Path = "$bundle\toolchain\bin;$env:Path"
& $xtsc run "$bundle\sources\examples\packages\demo\main.xts" --locked --release --incremental --no-alloc
py -3 bootstrap/verify_packages.py --bundle $bundle
py -3 bootstrap/verify_constructors.py --bundle $bundle
py -3 bootstrap/verify_init.py --bundle $bundle
py -3 bench/constructors.py --bundle $bundle --baseline dist/xtsc-windows-x64-v108-r1 --runs 8
py -3 bench/packages.py --bundle $bundle --runs 45
```

窗口、图形数学、条件编译、缓存及其余回归沿用[通用命令](#windows-v108)，保持 `$bundle` 指向 v111.1。外部 XFrame 项目与 xtsc 平级时，可在 Windows 桌面执行 `py -3 ../xframe/tests/verify_package.py --bundle $bundle`。该项使用独立的消费项目，无需把 XFrame 加入编译器源码或标准模块列表。

**分模块构造。** [构造分析](../compiler/constructors.xts)只接受普通同步函数的单条返回语句，以及可证明安全的标量、字段读取、纯数值或布尔记录、同模块构造调用。每次分析最多检查 64 个表达式和参数，限制为 4 层、8 个函数。无法证明时沿用普通调用。Release 的分模块调用方可获得 `static inline` 实现，Debug、函数值和原有 ABI 保留原符号。内联内容进入调用方的预处理缓存键。更改构造用到的私有函数会重编调用方，只拿函数地址的模块可继续命中缓存。

[专项](verify_constructors.py)读取实际 COFF 重定位表，验证参数顺序、回调、递归回退、负零、`--no-alloc` 和编辑后的 PE 一致性。[独立基准](../bench/constructors.py)使用同一份标准库、运行库和 Clang，轮换构建和计时顺序。每轮交替填充两个预先写入不同字节的 1 MiB 缓冲区，比较 16,384 个矩阵的全部字节。8 个进程各预热 12 对、记录 120 对。该负载只含矩阵构造，实际应用见 [XFrame 对照](../docs/graphics.md#跨模块构造成本)。

| 分模块 Release | 构造中位数 µs | 直接写字段 µs | 冷构建中位数 ms | 热构建中位数 ms | EXE 字节 |
| --- | ---: | ---: | ---: | ---: | ---: |
| v108-r1 | 250.5 | 22.9 | 330.35 | 209.82 | 303,616 |
| v111.1 | 20.4 | 21.5 | 336.34 | 217.79 | 303,104 |

这个小项目的冷、热构建中位数各增加约 6 和 8 毫秒。整程序 EXE 在两版中逐字节一致，运行中位数分别为 20.4 和 21.1 微秒。独立测试省去了设备、批次检查和回调，不能用其加速倍数估计整帧收益。

**本地包。** [专项](verify_packages.py)在两代编译器上核对随包分发的示例、导入边界、精确版本、传递依赖、清单编辑、锁文件、常驻检查和原生重新链接。清单与锁文件随示例一起计入源码快照。[开销对照](../bench/packages.py)为每个规模构建等价程序，核对输出和分模块 Release 的 PE 摘要，再按轮换顺序运行 `--check --json`。下表含进程启动和 JSON 输出，每组预热 3 次、测量 45 次。

| 直接依赖数 | 相对导入中位数 ms | 包导入中位数 ms | 包导入加 `--locked` 中位数 ms |
| ---: | ---: | ---: | ---: |
| 1 | 29.58 | 28.74 | 29.60 |
| 16 | 34.61 | 39.89 | 39.30 |
| 64 | 54.77 | 69.08 | 71.54 |

三组各自的三份 EXE 完全一致。当前每次检查重新解析项目清单，保证修改即时生效。后续如需缩短大型项目的重复检查时间，可先测量常驻检查会话的清单读取和目录查询。

另用生成的 `.d.xts` 分别链接 LLVM-MinGW 的 `.obj`、`.lib` 和 `.a`，在两个编译阶段、整程序与分模块模式下核对返回值。这里的 `.lib` 是静态归档。符号链接边界测试需要创建临时文件链接的权限，缺少权限时脚本会明确报告跳过。

### Windows v108

[验证记录](results/2027-01-01-windows-x64-v108.json) · [条件编译](../docs/spec.md#when-条件编译) · [数学与窗口示例](../docs/graphics.md)

原版 v108 用 v104 stage2 和固定种子交叉验证。以下构建命令针对 [v108-r1 窗口修复](#windows-v108-r1) 的历史快照。当前源码请使用 [v116](#windows-v116) 的构建命令。输出目录必须尚不存在。两条路径应得到相同的 `sourceFiles`、`sourceTreeSha256` 和 `runtimeSha256`，两份 `report.json` 的 `artifacts.stage2` 与 `artifacts.stage3` 四组摘要逐项相同。复用便携包时可直接设置对应版本的 `$bundle`。

```powershell
py -3 bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v108-r1
py -3 bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-v108 --output target/self-host/windows-v108-r1-prev
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v108-r1).Path
$env:XTSC_TEST_BUNDLE = $bundle
$env:XTSC_TEST_CHECK_SERVER = "$bundle\stage2\xtsc.exe"
$env:Path = "$bundle\toolchain\bin;$env:Path"
py -3 bootstrap/verify_when.py --bundle $bundle
py -3 bootstrap/verify_graphics_math.py --bundle $bundle --sanitize
py -3 bootstrap/verify_window.py --bundle $bundle --sanitize
py -3 bootstrap/verify_windows.py --bundle $bundle
py -3 bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 bootstrap/verify_windows_cache.py --bundle $bundle
py -3 bootstrap/verify_standard_registry.py --bundle $bundle
py -3 bootstrap/verify_check_server.py --bundle $bundle
py -3 -B -m unittest discover -s bootstrap -p "test_*.py"
node --test editors/vscode/test/*.test.js
```

- `verify_when.py` 在两代编译器上切换特性和构建模式，核对未选中分支、导入、作用域、跨模块返回类型变化、缓存命中和编辑器协议。
- `verify_graphics_math.py` 用独立 C 调用方核对 `float` 和记录布局，再由 XTS 调用生成的声明，检查单精度舍入、转换错误和矩阵运算。
- `verify_window.py` 需要 Windows 桌面会话。默认只创建隐藏窗口，向自己的窗口投递测试消息。额外设置 `$env:XTSC_TEST_VISIBLE = "1"` 可以验证短暂显示与隐藏。测试还覆盖跨线程访问、队列溢出、退出消息和重复关闭。手工交互请运行 `xtsc run examples/window.xts`。
- 通用 Windows 回归会编译交互示例，自动退出的运行检查在窗口专项中执行。分模块用 `--compare-cache` 同时核对无缓存、冷缓存及热缓存的 PE。

安装到当前用户需要符号链接权限。脚本会核对 stage2 摘要，复制完整目录，并创建或替换 `$HOME\.local\bin\xtsc.exe` 链接，遇到同名普通文件时拒绝覆盖。它不会修改 PATH。可以通过 `--prefix` 与 `--bin-dir` 指定其他位置。安装 VSIX 后，可按[扩展说明](../editors/vscode/README.md#compile-time-selection-and-graphics)设置 feature。

```powershell
py -3 -B bootstrap/install.py --bundle $bundle
& "$HOME\.local\bin\xtsc.exe" run examples/when.xts --feature trace
code --install-extension .\dist\static-ts-vscode-0.1.94.vsix
code --list-extensions --show-versions | Select-String static-ts
```

### Windows v108-r1

分模块构建先预处理整个项目，再切成独立的 C 单元。原版 v108 中，入口单元的 `--metrics`、`fs` 或网络运行库可先展开 Win32 头文件，使后续窗口单元缺少 `HWND` 等声明。修复后窗口原生实现和其他 Windows 服务共用宿主单元，窗口模块通过普通 C ABI 调用。其他单元无需重复解析 Windows SDK。未导入窗口的程序保持原有依赖。

用上面的新包运行以下命令。第一条同时覆盖分模块、性能指标和隐藏窗口。第二条在两代编译器上检查文件系统组合、冷热缓存、指标 JSON、网络组合的 DLL 导出及原先的窗口生命周期。可设置 `$env:XTSC_TEST_VISIBLE = "1"` 验证短暂显示和隐藏。[本机验收记录](results/2027-01-01-windows-x64-v108-r1.json)

```powershell
& "$bundle\stage2\xtsc.exe" run examples/window.xts --feature smoke --release --incremental --metrics
py -3 -B bootstrap/verify_window.py --bundle $bundle --sanitize
```

### Windows v108.1 游戏 CPU 基准

[四组实现与测量方法](../docs/performance-v108-1.md) · [原始记录](results/2027-01-01-windows-x64-v108-1-game-cpu.json) · [驱动脚本](../bench/game_cpu.py)

v108.1 沿用 v108 自举包，编译器和标准库无须升级。原生检查只需要 64 位 Python 3.11 和包内工具链。

```powershell
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v108).Path
py -3 -B bench/test_game_cpu.py
py -3 bench/game_cpu.py --bundle $bundle --native-only --smoke --sanitize
py -3 bench/game_cpu.py --bundle $bundle --native-only --output target/game-native.json
```

四组对照还需要 .NET 10 SDK、[Godot 4.7.2 .NET 编辑器和 .NET 导出模板](https://godotengine.org/download/archive/4.7.2-stable/)。首次发布可能需要从 NuGet 还原 Windows x64 运行时包。设置实际文件路径，使用主程序和同目录的 `GodotSharp`。模板可传原始 `.tpz` 或取出的 `windows_release_x86_64.exe`。脚本在临时目录复制编辑器、导出项目，校验模板与发布程序的摘要，无须将模板安装到用户目录。

```powershell
$godot = 'C:\Program Files\Godot\Godot_v4.7.2-stable_mono_win64\Godot_v4.7.2-stable_mono_win64.exe'
$templates = "$HOME\Downloads\Godot_v4.7.2-stable_mono_export_templates.tpz"
py -3 bench/game_cpu.py --bundle $bundle --godot $godot --templates $templates --smoke
py -3 bench/game_cpu.py --bundle $bundle --godot $godot --templates $templates --output target/game-cpu.json
```

`--smoke` 覆盖五种负载，每种 10,000 项，并故意改错期望结果的最后一个字节，要求每个程序退出并报告校验失败。该模式不写性能数据。`--sanitize` 仅用于检查，覆盖 XTS 生成的 C 和 C++ 参照程序。正式运行时保持机器供电与负载稳定，避免并行构建。未指定 `--native-only` 时，缺少任一 Godot 实现都会导致任务失败。

### Windows v109 D3D11

使用 [v108 自举包](#windows-v108)和仓库内的[图形示例](../docs/graphics.md#d3d11-首帧)，在 Windows x64 桌面会话中执行。无需重建编译器或另装图形 SDK。

```powershell
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v108).Path
py -3 bootstrap/verify_d3d11.py --bundle $bundle
py -3 bootstrap/verify_d3d11.py --bundle $bundle --hardware --visible --sanitize --capture-dir target/d3d11 --output target/d3d11.json
```

默认在隐藏窗口中运行 WARP。stage2 整程序和 stage3 分模块构建都要通过。加 `--hardware` 后还要求硬件设备，通过适配器标记核对路径。`--visible` 会短暂显示示例窗口，用真实最小化和恢复替代单纯投递尺寸消息，另用 WARP 验证空格暂停、继续和 Esc 退出。`--sanitize` 在两代 WARP 路径上增加 ASan 和 UBSan 检查。

[测试桥](windows/d3d11_probe.c) 在 Present 前把实际后缓冲区复制到可读纹理，按行距读回 RGBA。[验收脚本](verify_d3d11.py) 对六帧依次核对清屏、居中三角形、旋转和平移、竖屏缩放、恢复、同一 HWND 销毁并重新创建设备后的画面。检查尺寸、覆盖面积和根据顶点位置推导出的多点插值颜色。设备间允许颜色舍入差异，同一设备恢复与重建后的图像要求一致。可选的 `--capture-dir` 存放 PNG。回读只用于验收，不衡量渲染性能。[本机记录](results/2027-01-01-windows-x64-v109-d3d11.json)

### Windows 标准库入口和命名

`std` 根入口、组合导入、兼容拼写和大小写反例见[标准库规格](../docs/spec.md#标准库入口与大小写)。单独运行 `bootstrap/test_standard_library.py` 会检查两平台的标准库命名。设置 `XTSC_TEST_BUNDLE` 后还会对 stage2 和 stage3 复验 `res.Result`、`std.collect.Map`、类型定义位置、局部同名变量、旧 `result` 路径、常驻诊断、异步任务及分模块数量。

```powershell
# 以下命令使用上文的 LLVM-MinGW 压缩包。已有 v104 便携包时直接从设置环境变量开始。
py -3 bootstrap/self_host.py --llvm-mingw $archive --output dist/xtsc-windows-x64-v104
$env:XTSC_TEST_BUNDLE = (Resolve-Path .\dist\xtsc-windows-x64-v104).Path
$env:XTSC_CC = "$env:XTSC_TEST_BUNDLE\toolchain\bin\clang.exe"
$env:Path = "$env:XTSC_TEST_BUNDLE\toolchain\bin;$env:Path"
$env:PYTHONUTF8 = "1"
py -3 bootstrap/test_standard_library.py -v
py -3 bootstrap/verify_path.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_os_context.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_standard_registry.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_bytes.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_fs_text.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_fs_bytes.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_fs_paths.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_fs_directory.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_fs_stat.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_fs_stream.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_file_lifetime.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_prof.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_string_return.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_scoped_storage.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_scoped_storage.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_byte_set.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_buffer_return.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_record_return.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_local_closure.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_callback_borrow.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_callback_return.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_task_io.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_task_io.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_strings.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_async_connect.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_async_server.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_http_fields.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_http_stream.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_no_gc.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_no_alloc.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_nogc_contract.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_nogc_inference.py --bundle $env:XTSC_TEST_BUNDLE --sanitize
py -3 bootstrap/verify_check_server.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_windows_cache.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_windows.py --bundle $env:XTSC_TEST_BUNDLE
py -3 bootstrap/verify_windows.py --bundle $env:XTSC_TEST_BUNDLE --incremental --compare-cache
& "$env:XTSC_TEST_BUNDLE\stage2\xtsc.exe" run examples/standard-library.xts
& "$env:XTSC_TEST_BUNDLE\stage2\xtsc.exe" run examples/bytes.xts
& "$env:XTSC_TEST_BUNDLE\stage2\xtsc.exe" run examples/windows/list-directory.xts -- examples/windows
& "$env:XTSC_TEST_BUNDLE\stage2\xtsc.exe" run examples/fs-stat.xts -- examples/windows
& "$env:XTSC_TEST_BUNDLE\stage2\xtsc.exe" run examples/windows/config-path.xts -- --check editors/vscode/package.json
& "$env:XTSC_TEST_BUNDLE\stage2\xtsc.exe" run examples/windows/config-path.xts -- "项目 文件/配置.json"
```

[Windows v104 验收记录](results/2026-12-31-windows-x64-v104.json)列出两条引导路径、包摘要和专项范围。复验上一版引导时，另用 `--from-stage dist/xtsc-windows-x64-fs-directory` 和空输出目录构建，对比两份 `report.json` 的 `sourceFiles` 以及各自 `artifacts` 中的 stage2、stage3。`--compare-cache` 逐个对比分模块的禁用缓存、冷缓存和热缓存 PE。Windows 缓存按内容保留条目，修改后恢复原文时应重新命中。

Windows 上的任务 I/O、作用域存储和消毒器 C 探针与驱动统一使用 `-D_WIN32_WINNT=0x0A00`。HTTP 测试服务器通过管道输出监听端口和回调事件，关闭缓冲的辅助代码仅链接进测试程序。工具链的 `bin` 目录提供 ASan 运行库。目录联接测试需要在临时目录创建联接的权限。

[字节测试](verify_bytes.py)覆盖复制、切片、拼接、非法内容和回收压力。[文本文件测试](verify_fs_text.py)用带中文与空格的临时目录，验证拒绝超限和非法编码、保留原文件及兼容字节接口。[二进制文件测试](verify_fs_bytes.py)检查读取上限、奇数长度、源文件被覆盖后的缓冲区和写入失败时的目标文件。[文件路径测试](verify_fs_paths.py)在同一程序中混用字符串和字节路径，覆盖重命名、目录非空、枚举截断和路径校验。[安全目录枚举](verify_fs_directory.py)用两代编译器、两种构建模式验证限额、文件和目录混排、Unicode 名称、集合扩容和文件更改后的名称寿命。加 `--sanitize` 后还会在 ASan 和 UBSan 下检查 300 轮枚举前后的进程句柄数。[字符串测试](verify_strings.py)同时在 Windows 复验独立查找、UTF-8 编码、OBJ 及 DLL 的实际链接和调用。

[元数据专项](verify_fs_stat.py)检查只读字段、类型收窄、普通文件大小和修改时间、文件移走、带尾部分隔符的条目、非法路径和目录遍历。Windows 用目录联接验证重解析点，macOS 另测断链、FIFO、4 GiB 以上稀疏文件、负时间戳和非特权用户的访问拒绝。macOS v79 完整门禁还固定两份 Windows 覆盖模块并用 `test_standard_library.py` 比较两端的导出类型和重载。Windows 原生验证需使用包含 `fs.stat` 的新包。

v89 的[回调返回专项](verify_callback_return.py)覆盖具名函数、捕获箭头、括号嵌套、静态泛型、字段顺序、多个并存结果、重复引用、缓存保留和仅改函数体后的失效。macOS 在空闲机器上用 `python3 -B bench/callback_http.py --previous target/self-host/work-2-v88-r2-candidate --candidate target/self-host/work-2-v89-r2-candidate --output target/self-host/next-http.json` 复测动态正文及跨请求保存路径。

v90 的[异步生命周期专项](verify_async_lifetime.py)核对重复等待、分支、循环、缓冲区初始化、实际存活帧数和文件传输。在空闲的 macOS 机器运行 `python3 -B bench/async_lifetime.py --previous target/self-host/work-2-v89-r2-candidate --candidate target/self-host/work-2-v90-r1-candidate --output target/self-host/next-async.json`。默认单工作线程、96 个任务，每个句柄等待两次。计时进程与帧计数进程分开运行。

v91 的[静态分配专项](verify_explain_alloc.py)核对文本与 JSON、导入和泛型实例的源码范围、拒绝组合、C 返回目标、异步帧复用和实际分配量。对照 128 与 129 字节的局部 Buffer，确认内联和补齐边界。使用 `xtsc examples/explain-alloc.xts --explain-alloc --json` 获取报告。真实宿主的 `allocationCommand` 应为 `string-result -> local`。

v92 的[字符串借用专项](verify_string_borrow.py)核对参数独立性、不可变别名、重载、泛型转发、UTF-16 边界、逃逸和仅改函数体时的缓存失效。在真实宿主输出中核对 `stringBorrow` 为 `string-borrow -> borrowed`。在空闲 macOS 主机执行 `python3 -B bench/string_borrow.py --previous target/self-host/work-2-v91-r3-candidate --candidate target/self-host/work-2-v92-r1-candidate --output target/string-borrow.json`，比较相同输入的直接读取和跨函数调用。运行指标在计时进程外采集。

v93 的[无追踪 GC 专项](verify_no_gc.py)核对入口可达性、递归、未验证调用、确定性分配、受检与普通缓存隔离，以及失败时原有产物保持不变。通过 `--sanitize` 对生成的 C 执行 ASan 和 UBSan。用真实宿主执行 **XTS: Check No GC**，核对 `noGc` 为 `no_gc_violation`、相关调用点可定位，普通检查清除该诊断。

v94 的[无动态分配专项](verify_no_alloc.py)核对严格入口检查、允许的无分配原生调用、字符串拼接/集合/任务/定时器/未知调用的拒绝、调用链、三种构建缓存隔离，以及失败时原有产物保持不变。通过 `--sanitize` 对正例生成的 C 执行 ASan 和 UBSan。真实宿主执行 **XTS: Check No Alloc**，核对 `noAlloc` 为 `no_alloc_violation` 并清除普通检查后的旧诊断。

v104 的[字节集合验收](verify_byte_set.py)覆盖全键域、别名、逃逸、有序回退、遍历中修改和跨模块缓存切换。另用 `verify_scoped_storage.py` 检查每个局部集合的清理归属。[基准与复现](#v104-字节集合位图基准)

v103 的[流式请求体验收](verify_http_stream.py)使用两代编译器分别验证整程序、增量和 ASan/UBSan 构建。覆盖跨读分帧、尾部字段、连接复用、超限、提前响应、暂停、断连和切片逃逸。[测量脚本](../bench/http_stream.py)为每个大小和传输方式启动独立进程，记录接收阶段分配量和进程峰值 RSS。该脚本和回环专项需允许本机 TCP 连接。真实宿主结果中核对 `serveStream`、`bodyNext`、`bodyPause` 和 `bodyRespond`。

v102 的 [HTTP 字段专项](verify_http_fields.py)使用两代编译器，在普通和 `--no-gc` 构建中验证同步视图、整数边界、无效范围、重复字段、实测分配和借用逃逸。真实路由通过同一条回环连接发送多次请求。推导专项另测同一函数的安全与不安全实参、显式擦除、可变别名和多层同步转发。

v101 的 [nogc 推导专项](verify_nogc_inference.py)覆盖跨模块函数、不可变别名、箭头、递归、泛型、重载、擦除和缓存失效。可设置 `XTSC_EFFECT_DEBUG=1` 观察常驻检查器重放的标量函数摘要。宿主测试的 `nogcInference` 包含原始函数签名、别名类型提示、依赖改坏时的诊断和显式普通类型的拒绝结果。

可用 [check-server 基准](../bench/effect_check.py)在两版中交替修改一个依赖函数，采样包含协议收发的检查耗时。每组使用 8 个或 500 个标量辅助函数，显式标注根函数，让两版都能检查相同输入。脚本要求每一对响应完全一致。测试时避开其他构建负载。

```sh
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bench/effect_check.py \
  --previous target/self-host/work-2-v100-r1-candidate \
  --candidate target/self-host/work-2-v101-r1-candidate \
  --rounds 41 --output target/v101-effect-check.json
```

v100 的 [nogc 声明专项](verify_nogc_contract.py)验证普通模式与严格模式、回调类型、泛型实例、重载、库入口、增量失效、检查服务和构建失败后的旧产物。宿主检查结果包含 `nogcDefinition` 与 `nogcContract`。

v99 的 [HTTP 请求专项](verify_http_request_pipeline.py)验证借用字段的原始字节、重复判定、空值、越界、闭包捕获和真实长连接。测试填满 4 KiB 请求区后，确认额外 512 字节在作用域退出时释放。用以下命令对照性能，计时运行与插桩运行分开。

```sh
python3 bench/callback_http.py --previous target/self-host/work-2-v98-r1-candidate \
  --candidate target/self-host/work-2-v99-r1-candidate --rounds 3 --output target/v99-http.json
```

v98 的[无追踪 GC 专项](verify_no_gc.py)还覆盖动态文本的调用方目标、深层返回、解码与超出作用域的反例。使用 `--sanitize` 验证长文本的分配总量、释放和普通模式回退。

v97 的[严格检查专项](verify_no_alloc.py)还验证有界裁剪、解码和标准库替换。两代编译器均执行整程序和分模块构建，检查空串、边界、代理对、非法 UTF-8、逃逸与未知长度。使用 `--sanitize` 额外运行 ASan、UBSan。

v95 为 `--no-alloc` 增加有界内联证明：不超过 64 个 UTF-16 码元的局部不可变字符串拼接/模板、不超过 128 字节的固定数组和 `bytes.fromUtf8`/`slice`/`concat`，以及有界直接函数返回可通过检查并运行时零分配；超长、未知参数和逃逸仍拒绝。

v88 的[借用与最后使用点专项](verify_callback_borrow.py)验证逐参数借用、静态泛型、间接调用、跨模块缓存失效、嵌套分支和循环、别名、跨挂起读取与异步写入完成后的释放。[基准复现](../docs/performance-v88.md)

v87 的[局部闭包专项](verify_local_closure.py)用两代编译器分别检查普通和分模块构建。验证局部调用、共享写入、泛型实例、循环、跨作用域保存、记录简写字段、取地址、32 和 33 个捕获的边界，以及更改函数体后的缓存失效。使用 `--sanitize` 时还会检测作用域退出和函数返回后的非法访问。

v86 的[返回字段专项](verify_record_return.py)验证普通记录、泛型联合、同一记录中的字符串和 Buffer、部分字段逃逸、64 与 65 个 UTF-16 码元、8 至 12 个字段的回退、间接调用和仅修改函数体时的缓存失效。GC 压力测试在循环间保留记录，避免局部字段优化消除测试负载。

v85 的[Buffer 跨函数专项](verify_buffer_return.py)验证逐参数借用、括号与别名、返回转移、函数值和捕获、内联边界、跨模块增量失效、原生导出拒绝与标准库替换。加 `--sanitize` 后同时验证协程写入尚未完成时的失败清理与回滚。

v84 的[局部存储专项](verify_scoped_storage.py)覆盖多个读取结果、跨挂起别名、放弃结果、覆盖标准库后缓存失效、异步写入未完成时的退出和回滚，以及局部 Map 与整数 Set 的自动清理。

v83 的[返回字符串专项](verify_string_return.py)分别编译同步和异步入口，用 `--metrics` 核对 50 万轮的输出、累计分配和 GC 次数。另测跨模块冷暖缓存及编辑失效、C 导出拒绝、64 与 65 个 UTF-16 码元、长结果释放、函数值、集合、闭包跨挂起与求值顺序。GC 和 prof 压力用例继续通过记录携带字符串，确保仍然发生真实回收。

v82 新增[统计专项](verify_prof.py)。在整程序和增量构建中交替开启和关闭 `--metrics`，验证两种模式独立缓存、返回码、参数及输出流。对照只读采样、跨模块分配、局部集合释放、事件循环收集、文件和回环监听的实际状态。工作池专项另在文件传输阻塞期间验证 `pendingFileTransfers` 从 1 回到 0。ASan 假栈可能禁用保守收集，GC 回收断言在正常 Release 构建运行。

v81 新增[文件生命周期专项](verify_file_lifetime.py)，覆盖 256 次循环、临时和别名清理、返回时的责任转移、原地更新、跨挂起读取、借用任务与静态拒绝。v80 增加[流式文件专项](verify_fs_stream.py)和[工作池 I/O 专项](verify_task_io.py)。使用两代编译器对照空文件、短读、整块、超出 16 MiB、旧文件保留和跨线程等待。后者需要本机回环权限。macOS 还通过进程文件大小限制模拟部分写入后失败，并可用以下命令复验 ASan 与 UBSan。Windows 本机回归需用包含这两项功能的新包。

```sh
export XTSC_CC=/opt/homebrew/opt/llvm/bin/clang
python3 bootstrap/verify_http_request_pipeline.py --bundle target/self-host/work-2-v104-r1-candidate
python3 bootstrap/verify_http_fields.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_http_stream.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bench/http_stream.py --bundle target/self-host/work-2-v104-r1-candidate --stage stage2
python3 bench/http_stream.py --bundle target/self-host/work-2-v104-r1-candidate --stage stage3
python3 bench/http_fields.py --bundle target/self-host/work-2-v104-r1-candidate --rounds 9
python3 bootstrap/verify_fs_stream.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_file_lifetime.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_prof.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_string_return.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_scoped_storage.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_byte_set.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_buffer_return.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_record_return.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_local_closure.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_callback_borrow.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_callback_return.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_task_io.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_async_lifetime.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_explain_alloc.py --bundle target/self-host/work-2-v104-r1-candidate
python3 bootstrap/verify_string_borrow.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_nogc_contract.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_nogc_inference.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_no_gc.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
python3 bootstrap/verify_no_alloc.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
```

路径和进程信息专项使用两代编译器覆盖整程序与分模块构建。注册表测试在临时目录复制编译器源码并追加 28 个模块，检查别名先于隐式 `std`、组合与直接导入、补全、实际编译对象数和缓存命中。切换 `--std` 后，即使源码路径与依赖边不变，C/ABI 缓存也应区分普通模块与标准模块。临时模块不会写入便携包。

下文的 VS Code 隔离宿主步骤也可用于这个版本。扩展版本使用 `0.1.88`，测试入口改为 `editors/vscode/test/standard-host.js`，在 `workspace/xts-std-*/result.json` 检查子模块补全、导入编辑、类型拼写和真实定义路径。宿主会验证 `headerView`、`queryView`、`paramView` 及 `headerInt`、`queryInt`、`paramInt` 的签名与定义跳转、回调返回记录的字段补全、同步回调的调用跳转、模块函数返回的 Buffer 成员补全、局部闭包的 `: () => usize` 推导提示、普通记录返回函数跳转、`text: string` 字段补全、Buffer 返回值的 `length` 字段提示和函数跳转、集合别名的 `get` 签名、`render(i).length` 到原声明的跳转、`prof` 三个采样函数的补全与定义跳转、文件流 `read` 方法提示、`bytes`、`fs` 的组合导入，以及 `fromUtf8`、`readText`、`writeText`、两个 `readBytes` 重载、`writeBytes`、`fileSize` 的两种路径重载、`listDirectory` 的两个安全重载以及 `stat`、`FileStream`、`createReadableStream`、`readAsync` 和带长度的 `writeAsync` 的声明跳转位置。无 GC 和无动态分配命令的结果分别记录为 `noGc` 和 `noAlloc`。

### Windows 离线恢复

Windows 引导默认使用 [`seed-windows-x64-v1-r2`](seeds/seed-windows-x64-v1-r2)。[锁文件](seed.lock)记录 Release 二进制、Rust 源码归档、逐文件清单、Cargo.lock、Rust 和 MSVC 标识、LLVM-MinGW 归档与解压文件树摘要，以及诊断和 C 输出基准。归档中的 Rust 编译器源码与引导目标的 XTS 源码分别校验。最初的 `seed-windows-x64-v1` 依赖 `VCRUNTIME140.dll`，保留用于审计。默认的 r2 使用 `+crt-static` 静态链接 C 运行库，恢复验收同时检查实际导入表。

使用已打包的恢复资料时，解压整个 `xtsc-windows-x64-recovery-kit.zip`，进入含 `README.md` 的目录，执行以下命令。工具链 ZIP 保留原样放在恢复资料根目录内。请保留上一级 ZIP 旁的 SHA-256 文件，复制到另一台机器后可以用 `Get-FileHash` 复核。

```powershell
py -3 bootstrap/bootstrap.py verify seed-windows-x64-v1-r2
py -3 bootstrap/self_host.py --llvm-mingw llvm-mingw-20261202-ucrt-x86_64.zip --output recovered
& .\recovered\stage2\xtsc.exe run .\examples\main.xts
```

`verify` 检查固定材料并重新执行四份 Windows 语料，核对四份检查 JSON 和两份 C 输出。构建时再次检查准备执行的 seed 副本。恢复过程使用已冻结的 Rust 可执行文件生成 stage1 C，随包 Clang 链接 Windows 宿主。stage1 编译 stage2，stage2 再编译 stage3。各阶段禁用缓存，核对两代的可执行文件、生成 C、诊断及示例行为，再发布到新目录。构建记录见 `recovered/report.json`。[包内操作说明](windows/RECOVERY.md)

#### 审计和更新 Windows seed

只有重建或更新 Rust seed 本身需要已安装的 Rust 1.91.1、Cargo、MSVC x64 和 Windows SDK。重建从归档解出源码，使用独立的 Cargo 主目录、全新的目标目录、`--locked --offline` 和链接参数 `/Brepro`。核对完整 EXE 的 SHA-256 和六份基准后才写出结果。原有 EXE 缺失时也能执行。

```powershell
py -3 bootstrap/bootstrap.py rebuild seed-windows-x64-v1-r2 --output target/rebuilt-xtsc.exe
```

需要更新信任根时使用新的名称，例如 `py -3 bootstrap/bootstrap.py freeze seed-windows-x64-v2 --llvm-mingw $archive`。该命令会从本地源码创建新的归档、编译 seed、冻结语料并追加锁记录，拒绝覆盖旧身份。先独立重建并复核材料，再更改 [Windows 默认 seed](windows_seed.py)。

#### 在仓库复测恢复链

```powershell
py -3 bootstrap/verify_windows_recovery.py --previous-bundle dist/xtsc-windows-x64-incremental-r3 --llvm-mingw $archive --rebuild-seed --output dist/xtsc-windows-x64-recovery-v1-r2
```

[验收脚本](verify_windows_recovery.py)要求新的输出目录。使用 `--rebuild-seed` 时，先在没有预编译 EXE 的独立目录从归档重建 Rust seed。省略这个选项可以在没有 Rust 的环境中走完整的三条 XTS 引导路径。脚本从实际恢复 ZIP 解出资料，在仅含 Windows 系统目录的 PATH 下，依次从固定 seed、上一版便携包的 stage2 和刚恢复的 stage2 引导，比较同一源码清单、运行库摘要、阶段产物和标准化诊断。Rust 与 XTS 的诊断格式有差异，跨实现核对退出码、成功标志、错误范围和类型提示。两代 XTS 之间再比较包含错误码和调用目标的完整标准化 JSON。

输出目录中的 `bundle/` 是可直接使用的便携包，`xtsc-windows-x64-recovery-kit.zip` 是独立恢复材料，`recovery.json` 保存本次对照记录。独立宿主、隔离 CI 和连续发布仍需分别验收。

本机 2026-12-12 的[三路径对照](results/2026-12-12-windows-x64-recovery.json)使用 136 份 XTS 引导源码和运行库文件。六份 stage2、stage3 编译器 SHA-256 均为 `e8ac0f584d69e18bcd1dfef50021d334d477182a349d562f82bac5c80c1c0c55`。恢复包位于 `dist/xtsc-windows-x64-recovery-v1-r2/xtsc-windows-x64-recovery-kit.zip`，SHA-256 为 `834fd6d0739c78ce2e437119c6a17d51b0a9e12416efb764f8c0076d0aaa1433`。解压后只有固定 Rust seed 作为初始编译器，LLVM-MinGW 仍是原始 ZIP。

### Windows x64 构建基线

2026-12-12 在 Windows 11 x64 10.0.26300、Ryzen 9 9955HX、系统可用物理内存总量 31.2 GiB、NTFS、平衡电源计划下测量。便携包内为 LLVM-MinGW Clang 23.1.7 与 LLD 23.1.7。原始数据保留了[全部 168 个计时样本与摘要](results/2026-12-12-windows-x64-native.json)。

```powershell
py -3 bootstrap/benchmark.py --bundle dist/xtsc-windows-x64 --samples 21 --output target/self-host/windows-x64-native-benchmark.json
```

每项预热后启动 21 个独立的 stage2 进程。检查用 `--check --json`，完整构建用 `--release --no-cache`，计入 C 生成、Clang 编译、链接和输出发布。操作系统文件缓存未清空。内存列为 21 次中 `xtsc.exe` 的最大峰值工作集，不含 Clang 和链接器子进程。

| 工作负载 | p50（毫秒） | p95（毫秒） | 最大值（毫秒） | 峰值工作集（MiB） |
| --- | ---: | ---: | ---: | ---: |
| `--version` | 14.1 | 22.5 | 24.6 | 7.0 |
| 最小入口检查 | 17.8 | 25.3 | 30.6 | 7.4 |
| 10,104 行检查 | 51.3 | 67.1 | 68.9 | 26.8 |
| 10,104 行完整构建 | 804.8 | 916.1 | 922.8 | 27.3 |
| 100,104 行检查 | 219.5 | 236.9 | 266.2 | 183.9 |
| 100,104 行完整构建 | 5,143.0 | 5,790.3 | 6,178.1 | 184.2 |
| 编译器入口检查 | 159.9 | 181.8 | 182.9 | 56.2 |
| stage2 重建编译器 | 7,782.2 | 8,205.0 | 8,270.9 | 56.9 |

两个合成项目均含 50 个业务模块、入口和标准库。计数包含入口和业务模块，重复的整数加法可被优化器折叠，两个可执行文件均为 62,976 字节。基准校验重复构建的文件字节和运行输出。重建的编译器为 1,303,552 字节，SHA-256 与包内 stage2 和 stage3 一致。

本次新进程启动、最小检查、两种规模的检查和完整构建都达到 [ADR 0001 的初始目标](../docs/adr/0001-self-hosting.md#4-初始性能口径)。这是首版便携包的单机结果。完整发布验收还需固定 seed 恢复、各阶段自举分项、增量构建、独立环境和连续基准。

### Windows 整程序缓存

P0 的整程序基准使用 `dist/xtsc-windows-x64-p0`。以下命令记录了当时的源码和首版便携包配合使用的方式。当前工作区生成 P1 编译器，请使用新目录。

```powershell
py -3 bootstrap/self_host.py --from-stage dist/xtsc-windows-x64 --llvm-mingw $archive --output dist/xtsc-windows-x64-p0
$bundle = 'dist/xtsc-windows-x64-p0'
$xtsc = (Resolve-Path "$bundle/stage2/xtsc.exe").Path
1..2 | ForEach-Object { & $xtsc run examples/collection-order.xts --cache-dir "$env:LOCALAPPDATA/xtsc-cache" --verbose }
py -3 bootstrap/verify_windows_cache.py --bundle $bundle
py -3 bootstrap/verify_collection_order.py --bundle $bundle --sanitize
py -3 bootstrap/benchmark.py --bundle $bundle --samples 21 --workload project10000 --output target/self-host/windows-x64-cache.json
```

`--cache-dir` 或环境变量 `XTSC_CACHE_DIR` 启用缓存，`--no-cache` 优先。请选择仅自己可写的目录。首次构建会生成 C 和可选的 ABI 头文件，再预处理生成的 C。目标文件缓存适用于随包 LLVM-MinGW 23 x64 布局，键包括工具链、编译选项和预处理内容。命中后仍为可执行程序和 DLL 重新链接。缓存不可用时保留普通构建。详细键与回退条件见[规格](../docs/spec.md)。

同一候选编译器在 10,104 行、52 模块的 release 样本上预热后每种模式运行 21 次。表中为从启动到发布的毫秒数，含 Clang 子进程和链接时间。[原始样本及命中计数](results/2026-12-12-windows-x64-cache.json)

| 模式 | p50 | p95 | 最大值 | C/ABI 命中 | 目标文件命中 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 关闭 | 833.6 | 985.3 | 1,006.9 | — | — |
| 每次新缓存目录 | 1,002.8 | 1,162.3 | 1,181.2 | 0/21 | 0/21 |
| 复用已预热目录 | 469.1 | 528.0 | 554.0 | 21/21 | 21/21 |

基准逐次比对 `--verbose` 的两条记录及可执行文件字节，并核对最终运行输出。热构建 p95 降低约 46%，首次填充有额外开销。分模块基准拒绝只支持整程序构建的旧包。

### Windows 分模块构建

本节记录分模块构建提速时的 `dist/xtsc-windows-x64-incremental-r3`，最新候选包见 [Windows 标准库入口和命名](#windows-标准库入口和命名)。下面从 async-connect 版重建，`$archive` 指向上文的 LLVM-MinGW 压缩包。已有候选包时从设置 `$bundle` 开始。最后一行用同机保留的上一版做交替对照。

```powershell
py -3 bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-async-connect --llvm-mingw $archive --output dist/xtsc-windows-x64-incremental-r3
$bundle = 'dist/xtsc-windows-x64-incremental-r3'
$xtsc = (Resolve-Path "$bundle/stage2/xtsc.exe").Path
1..2 | ForEach-Object { & $xtsc run examples/map-json.xts --incremental --cache-dir .\target\map-cache --verbose }
py -3 bootstrap/verify_windows.py --bundle $bundle --compare-cache
py -3 bootstrap/verify_windows_cache.py --bundle $bundle
py -3 bootstrap/verify_json.py --bundle $bundle
py -3 bootstrap/verify_http_kv_snapshot.py --bundle $bundle --previous-bundle dist/xtsc-windows-x64-p0
py -3 bootstrap/benchmark.py --bundle $bundle --compare-bundle dist/xtsc-windows-x64-async-connect --incremental --samples 21
```

空缓存第一次运行 `map-json.xts` 编译 4 个模块，再次运行显示 `4 hit, 0 compiled`。`--no-cache --incremental` 仍按模块编译，所有模块都重新生成。分模块构建只面向可执行文件和动态库。驱动最多同时启动四个 Clang 编译进程。未能识别工具链或预处理段时，`--verbose` 会报告回退。专项还覆盖模块损坏后的单独重建、DLL 调用和头文件恢复，以及预处理、编译、重新链接失败后的清理。

#### 便携包链接路径

普通 x64 程序的入口只声明参数转换所需的四个 Windows 导入。已经加载 Windows SDK 的模块沿用 SDK 声明。专项将两组声明放在同一个 C 文件中编译，并核对 UTF-8 编码参数。每次构建仍执行 Clang 预处理，读取真实头文件。

以下为该轮历史数据对应的链接策略。当前规则见 [Windows v116.2](#windows-v1162)。

带缓存的分模块 EXE 构建会校验 `toolchain/bin` 中的包装程序、Clang 23、两份配置、两个编译器 DLL 和 `ld.lld.exe`。只有路径与内容符合固定版本且没有额外链接输入或库路径覆盖时，才直接启动实际编译器和 LLD。驱动按模块顺序将已校验的对象和新编译的对象写入一个私有临时归档，LLD 通过 `--whole-archive` 链接全部成员。每次构建都重新链接。DLL、`--link`、禁用缓存和不匹配的工具链仍通过 Clang 处理链接。

`--compare-cache` 为 54 个可执行示例分别比较禁用缓存、stage2 冷缓存和 stage3 热缓存的 PE 字节。`XTSC_BUILD_TIMINGS=1` 配合 `--verbose` 会在分项计时后报告 `linker=lld-archive` 或 `linker=clang`。基准拒绝在同一组计时中途切换链接方式。

#### Windows 增量构建实测

对照版是 async-connect（`01b88c993d6d`），候选版是 incremental-r3（`e8ac0f584d69`）。在同一台 Windows x64 主机上共用 LLVM-MinGW 23.1.7，缓存目录相互独立。每种模式和场景各 21 轮，两版交替先后顺序。下表为从启动到发布的毫秒数，包含预处理、编译、链接和清理。冷构建和切换布局时的预热另计。[逐次耗时和产物摘要](results/2026-12-12-windows-x64-incremental-r3.json)

| 模式 | 场景 | 命中 / 重编 | 对照 p50 | 对照 p95 | 候选 p50 | 候选 p95 | p95 降幅 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `-O0` | 无改动 | 52 / 0 | 464.0 | 513.4 | 230.9 | 251.8 | 51.0% |
| `-O0` | 私有函数体 | 51 / 1 | 516.4 | 562.6 | 306.3 | 348.2 | 38.1% |
| `-O0` | 公开布局 | 50 / 2 | 619.4 | 695.1 | 313.1 | 332.9 | 52.1% |
| `--release` | 无改动 | 52 / 0 | 449.2 | 505.1 | 221.0 | 239.6 | 52.6% |
| `--release` | 私有函数体 | 51 / 1 | 529.6 | 571.1 | 309.1 | 337.4 | 40.9% |
| `--release` | 公开布局 | 50 / 2 | 616.1 | 673.3 | 322.5 | 346.0 | 48.6% |

样本共 52 个模块，基础项目 10,105 行，公开布局项目 10,106 行。每轮核对命中数和运行输出。两类编辑结束后，两版分别与各自的 `--no-cache --incremental` 构建核对 PE 和头文件。同一优化模式下，两版最终 PE 摘要也一致。候选版两种模式的计时构建均使用 `lld-archive`。

Release 全命中时，预处理与工具链校验并行的总时长中位数从 172.9 降至 90.1 毫秒，按每轮的 `preprocess + toolchain` 计算。恢复模块和准备链接输入从 45.6 降至 8.3 毫秒，链接从 158.9 降至 63.3 毫秒。工具链内容校验本身仍需 85.9 毫秒，与预处理重叠。当前 p95 仍高于无改动 100 毫秒、私有编辑 300 毫秒的目标。私有编辑时，每轮墙钟时间减去已计时的五个阶段，剩余部分的中位数为 89.7 毫秒，包含启动、前端、清理和发布。

#### P1 的 52 模块对照

对照版 `dist/xtsc-windows-x64-p1` 的编译器摘要以 `0e1ad25f1156` 开头，工具链校验在预处理之后执行。候选版 `c624a87423df` 让两者并行，命中时省去对不存在的编译输入文件的删除操作。复测这组历史对照时使用 `--bundle dist/xtsc-windows-x64-p1-r2 --compare-bundle dist/xtsc-windows-x64-p1`。两版使用同一 Clang，交替先后顺序，独立缓存。全程核对 `--verbose`、运行结果、每种编辑结束后的禁用缓存分模块构建及 PE 字节。两版同一模式的最终 PE 也逐字节一致。[原始计时、摘要和命中数](results/2026-12-12-windows-x64-incremental.json)

每种模式和场景各测 21 次。基础样本 10,105 行，公开布局样本 10,106 行。时间单位为毫秒，包含进程启动、预处理、编译、链接、清理和发布。首次构建和切换布局的预热另计。

| 模式 | 场景 | 命中 / 重编 | 串行版 p95 | 候选版 p50 | 候选版 p95 |
| --- | --- | ---: | ---: | ---: | ---: |
| `-O0` | 无改动 | 52 / 0 | 593.2 | 456.2 | 506.4 |
| `-O0` | 私有函数体 | 51 / 1 | 671.1 | 533.5 | 576.6 |
| `-O0` | 公开布局 | 50 / 2 | 718.7 | 612.7 | 674.0 |
| `--release` | 无改动 | 52 / 0 | 611.1 | 462.2 | 521.4 |
| `--release` | 私有函数体 | 51 / 1 | 674.7 | 534.7 | 587.5 |
| `--release` | 公开布局 | 50 / 2 | 769.6 | 614.4 | 672.2 |

Windows 基准为计时样本打开 `XTSC_BUILD_TIMINGS=1` 和 `--verbose`。驱动将各阶段微秒数写到标准错误。候选版 Release 全命中时，工具链校验的中位数为 80.0 毫秒。`preprocess` 只计启动和校验结束后剩余的等待，中位数为 91.7 毫秒。读取并切分快照、恢复模块、重新链接的中位数为 4.8、46.0、171.2 毫秒。分项未覆盖启动、前端、清理和发布，分位数不可直接相加。无改动与私有编辑的 p95 尚未达到 100 和 300 毫秒目标。

### Windows 异步 TCP 主动连接

此项验收使用 `dist/xtsc-windows-x64-async-connect`，也可用[当前候选包](#windows-分模块构建)复测。保留整个目录，在 VS Code 将 `staticTs.compilerPath` 指向包内 `stage2/xtsc.exe`。从上一版重建时先设置本页开头的 `$archive`。已有候选包时从第二行开始。

```powershell
py -3 bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-check-server --llvm-mingw $archive --output dist/xtsc-windows-x64-async-connect
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-async-connect).Path
& "$bundle\stage2\xtsc.exe" run "$bundle\sources\examples\net-async-connect.xts"
py -3 bootstrap/verify_async_connect.py --bundle $bundle
py -3 bootstrap/verify_async_tcp.py --bundle $bundle
py -3 bootstrap/verify_async_server.py --bundle $bundle
py -3 bootstrap/verify_check_server.py --bundle $bundle
```

[回环示例](../examples/net-async-connect.xts)依次输出 `IPv4 connected` 与 `IPv6 connected`。在事件循环中等待 `net.connectAsync(endpoint, timeoutMs)`，省略超时参数时使用系统连接时限。成功后关闭 `result.stream`。扩展 0.1.57 增加 `net-connect-async` 片段，补全由编译器提供。[接口和错误码](../docs/spec.md#212-异步-tcp-收发)

2026-12-12 在 Windows x64 通过以下验证。

- [主动连接](verify_async_connect.py)检查两代编译器的四个重载、参数顺序、跨挂起点保存端点、分模块冷热缓存、EOF、关闭后复用和负例。同一事件循环内并发的 32 个客户端都收到预期回复。绑定临时回环端口但不监听，两个地址族均收到拒绝码 5。改用 0 和 20 毫秒时均收到超时码 7。其他系统可能在截止时间前已经拒绝连接。
- [时序探针](async_connect_probe.c)从已保留的内部槽位开始，控制截止时间与就绪顺序，验证超时、关闭、槽位重用以及登记失败后的清理。与真实连接示例一并通过 ASan 和 UBSan。
- [收发专项](verify_async_tcp.py)复验发送缓冲区饱和、写超时、读到 EOF 和关闭唤醒。[服务端专项](verify_async_server.py)复验双 worker 上限与空闲读超时。Windows 测试用独立的 C 文件关闭 stdout 缓冲，以管道接收进度，发布的服务端示例保持原样。

### Windows 常驻检查服务

常驻检查的原始计时使用 `dist/xtsc-windows-x64-check-server`。从 P1 r2 重建时，`$archive` 指向上文的 LLVM-MinGW 压缩包。已有候选包时从第二行开始，运行专项不需要启动 Clang。

```powershell
py -3 bootstrap/self_host.py --from-stage dist/xtsc-windows-x64-p1-r2 --llvm-mingw $archive --output dist/xtsc-windows-x64-check-server
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-check-server).Path
py -3 bootstrap/verify_check_server.py --bundle $bundle --samples 21 --output target/check-server.json
```

将 `staticTs.compilerPath` 设为包内 `stage2/xtsc.exe` 的绝对路径。打开 XTS 输出通道，确认 check 和 lint 都显示 `transport: server`。旧编译器不支持 v2 握手时会自动回退。设置 `XTSC_CHECK_DEBUG=1` 后，服务在 stderr 报告复用模块数、函数数和完整检查结果的命中情况。协议和缓存边界见[编辑器 ADR](../docs/adr/0003-incremental-editor-check.md)。

[验收脚本](verify_check_server.py)对 stage2 和 stage3 各执行 41 次逐字节对照。覆盖相同修改时间和长度的依赖编辑、入口与导入切换、行列变化、类型和签名变化、泛型与集合、失败恢复、大响应后的小响应。另测错误路径、畸形帧、请求 ID 边界、额外参数和 EOF。协议必须返回完整 JSON 的路径错误单独校验，单次 lint 在文件不存在时只写 stderr。

#### 编译器计时

2026-12-12 在 Windows x64 使用 stage2 `a52894002eb3`。每次编辑依次发送 check 和 lint，逐轮交替单次进程与常驻服务的先后顺序。每组排除首次预热，保留 21 组，逐字节核对全部响应。表中为两个请求合计的毫秒数。[分项和原始计时](results/2026-12-12-windows-x64-check-server.json)

| 编辑内容 | 单次进程 p50 | 单次进程 p95 | 常驻服务 p50 | 常驻服务 p95 |
| --- | ---: | ---: | ---: | ---: |
| `examples/main.xts` 末尾注释 | 31.68 | 36.68 | 3.89 | 5.44 |
| 500 个函数中第一个函数体内的数字 | 42.13 | 46.76 | 10.55 | 12.66 |
| `compiler/driver.xts` 末尾注释 | 226.64 | 263.71 | 153.45 | 176.85 |

#### VS Code 保存验收

[宿主探针](../editors/vscode/test/extension-host.js)在独立工作区打开中文路径，核对 `: number` 提示，交替移动类型错误和缩进警告的位置，最后修复两者，要求旧诊断清空、提示恢复。预热 6 次，计时 21 次。先测单次进程，再用独立配置测常驻服务。每个宿主的 XTS 日志都有 1 次打开检查、28 次保存检查和 28 次 lint，传输方式与配置一致。[原始计时和摘要](results/2026-12-12-windows-x64-vscode-save.json)

| VS Code 1.148.0 与扩展 0.1.56 | 单次进程 p50 / p95 毫秒 | 常驻服务 p50 / p95 毫秒 |
| --- | ---: | ---: |
| 扩展输出的 check 耗时 | 32 / 42 | 2 / 3 |
| 扩展输出的 lint 耗时 | 28 / 39 | 3 / 4 |
| 调用保存至收到两类诊断的事件 | 74.8 / 133.0 | 74.5 / 121.1 |

VS Code 保存时并发发起两个请求，服务内部顺序处理。两条日志的耗时不能相加。这个小文件上，扩展的检查耗时明显缩短，保存到收到诊断事件的中位数几乎相同。宿主计时包含保存流程与事件通知，未测量屏幕绘制。

在 PowerShell 中用两份临时配置复测已打包的扩展。每次运行在 `target` 下创建新目录。检查 `workspace/xts-host-*/result.json` 和 `user/logs` 下的 XTS 输出。

```powershell
$root = Join-Path $PWD ("target\vscode-" + [guid]::NewGuid())
$ext = "$root\extensions"
code.cmd --user-data-dir "$root\install" --extensions-dir $ext --install-extension "$PWD\dist\static-ts-vscode-0.1.56.vsix"
foreach ($enabled in @($false, $true)) {
  $test = "$root\$enabled"
  New-Item -ItemType Directory -Path "$test\user\User", "$test\workspace" -Force | Out-Null
  @{
    'staticTs.compilerPath' = "$bundle\stage2\xtsc.exe"
    'staticTs.checkServer' = $enabled
    'editor.formatOnSave' = $false
    'telemetry.telemetryLevel' = 'off'
    'update.mode' = 'none'
    'extensions.autoUpdate' = $false
  } | ConvertTo-Json | Set-Content -Encoding utf8 "$test\user\User\settings.json"
  code.cmd --new-window --wait --user-data-dir "$test\user" --extensions-dir "$test\empty" `
    --extensionDevelopmentPath="$ext\static-ts.static-ts-vscode-0.1.56" `
    --extensionTestsPath="$PWD\editors\vscode\test\extension-host.js" "$test\workspace"
  Get-Content "$test\workspace\xts-host-*\result.json"
}
```

### Windows KV 快照专项

[验收脚本](verify_http_kv_snapshot.py) 对 stage2、stage3 分别编译 release 版 HTTP 服务，启动回环端口并通过真实 HTTP 请求复验键顺序、空值、Unicode、容量边界、拒绝损坏文件和进程重启恢复。Windows 测试额外链接一段仅关闭 stdout 缓冲的 C 代码，便于通过管道读取端口。生产示例和运行库保持原样。

Windows 通过持有已提交文件的读句柄阻止替换，macOS 则限制暂存文件大小。两种失败路径都要求更新和新增返回 HTTP 500，已提交文件逐字节不变，内存不暴露未提交的值，解除限制后可重新提交。支持分模块的 Windows 和 macOS 自举包均检查整程序构建和模块缓存的冷、热命中。传入 `--previous-bundle` 后，再让旧版双表服务和新版单表服务分别保存、加载和重写对方的快照，逐字节核对键序和转义。文件上限 256 KiB 包括末尾换行。验收覆盖恰好装满、多一个字节、满容量连续覆写和重启。

## 离线自编与复用 stage2

在 macOS arm64 上，使用 Python 3.9+、锁定版本的 Clang 和系统 SDK。

```sh
python3 bootstrap/self_host.py --output target/self-host/first
python3 bootstrap/self_host.py --from-stage target/self-host/first --output target/self-host/next
python3 bootstrap/verify_driver.py --bundle target/self-host/next
python3 bootstrap/verify_abi.py --bundle target/self-host/next
XTSC_TEST_BUNDLE=target/self-host/next node --test editors/vscode/test/*.test.js
```

语法变更的扩展同步、打包及安装步骤见[协作计划](../work/plan.md#语法变更交付步骤)。

首次引导校验 seed 二进制和源码归档，直接运行已固定的 Rust seed 生成 stage1。复用时校验旧构建包中的二进制、C 和头文件、诊断、编译源码、运行库及工具链，再由旧 stage2 生成新源码的 stage1。两种路径均从新 stage1 执行两代自编，逐字节比较生成 C 和可执行文件，校验自身和错误语料的诊断，并运行切片、嵌套记录组合和标准输出样例。即使修改了代码生成规则，两份比较产物也都由新后端生成。构建全程禁用构建缓存，只在比较通过后发布到新的输出目录。两条路径均可在没有 `cargo` 和 `rustc` 的 PATH 中运行。

构建包包含 `stage1/xtsc`、`stage2/xtsc`、`stage3/xtsc`、配套产物和构建所用的 `sources/` 快照。`report.json` 记录输入 seed 或上一代编译器、源码与运行库摘要、Clang/链接器/SDK 身份、每次调用的退出码和耗时，以及各项产物摘要。两代诊断先直接比较，写入构建包时再将源路径转成以 `<sources>/` 开头的可移植路径。

从使用 `function` 的固定种子或旧 stage2 引导时，脚本为第一步准备一份临时的编译器与标准库源码，把其中的 `fn` 声明换成旧种子可读的写法。stage1 已使用新语言规则，stage2 和 stage3 都直接编译包内的 `fn` 源码。报告的 `functionKeyword` 让下一代直接选用正确的引导方式，也让构建基准能为不同版本生成等价的样例。

`--source-root <目录>` 可从独立的源码快照引导。并行开发时，两条引导链可读取同一快照，并比较报告中的 `sourceFiles`、`runtimeSha256` 和 `artifacts`。固定 seed 的锁与归档仍从引导脚本所在仓库读取。

带有 `sources/.xtsc-bundle-resources-v1` 的构建包可从其他工作目录使用。编译器按实际可执行文件的位置选择包内标准库和运行库，支持通过 PATH 或符号链接启动。`--std` 和 `--runtime-dir` 可分别覆盖默认路径。复制或归档时保留整个包和隐藏标记。

已验收的构建包可用 `install.py` 安装到当前用户目录。安装器校验资源标记和 `report.json` 中的 stage2 摘要，复制完整包到 `~/.local/share/xtsc/versions/`，切换 `current`，并建立 `~/.local/bin/xtsc`。随后用安装后的路径执行一次包资源检查。

```sh
python3 -B bootstrap/install.py --bundle target/self-host/work-2-v104-r1-candidate
xtsc --check --json examples/main.xts
```

`--prefix` 和 `--bin-dir` 可覆盖默认安装根目录与命令目录。命令目录必须在 `PATH` 中。

将 VS Code 的 `staticTs.compilerPath` 指向包内 `stage2/xtsc` 即可使用诊断、类型提示和命名空间补全。Rust 工作区构建、macOS v78 及以上自举包和[当前 Windows 自举包](#windows-常驻检查服务)提供常驻 `xtsc check-server`，旧版 stage2 不支持时自动回退到单次命令。可用以下命令验收资源的查找、覆盖和回退行为。

```sh
python3 bootstrap/verify_bundle_resources.py target/self-host/work-2-v104-r1-candidate
```

## v97 工具链迁移

macOS arm64 升级至 Clang 23.1.8 后，保留 `seed-v3-switch` 原始构建身份和二进制，在 `seed.lock` 登记额外的完整原生工具链指纹。新路径必须匹配 Clang 文件摘要、目标、SDK、链接器和版本等全部字段。旧报告不能直接跨工具链使用。用旧包中的冻结源码先重建 v96，再用同一工具链执行双路自举。

```sh
export XTSC_CC=/opt/homebrew/opt/llvm/bin/clang
python3 -B bootstrap/self_host.py --seed seed-v3-switch --source-root target/self-host/work-3-v96-init-r2-candidate/sources --output target/self-host/work-2-v96-clang23-replay
python3 -B bootstrap/self_host.py --from-stage target/self-host/work-2-v96-clang23-replay --output target/self-host/work-2-v97-r2-candidate
python3 -B bootstrap/self_host.py --seed seed-v3-switch --output target/self-host/work-2-v97-r2-recovery
```

## 发布候选本机验收

候选验收对照上一版包、由上一版重建的候选包以及由固定 seed 引导的恢复包。主脚本默认并行执行互相独立的套件，保留串行时的套件顺序、断言和报告结构。参考编译器用于词法、类型检查、C 生成、switch 和系统 API 差分。门禁在系统 PATH 中运行，显式选择 Clang 和 Node。[macOS 双路径基线](results/2026-12-29-macos-arm64-v104.json)

```sh
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_candidate.py \
  --previous target/self-host/work-2-v103-r1-candidate \
  --candidate target/self-host/work-2-v104-r1-candidate \
  --recovery target/self-host/work-2-v104-r1-recovery \
  --reference target/release/xtsc \
  --jobs 4 --output target/self-host/next-acceptance.json
```

门禁验证三份包的完整性、引导来源和两条链的 stage2/stage3 一致性。功能测试在候选的冻结源码上运行，覆盖词法、解析、加载、绑定、类型检查、C 生成、ABI、驱动与缓存、包资源、格式工具、静态接口、引用类、对象分配区、原生 Map、Set 与可空类型、标准库 JSON 编解码、系统文件 I/O、目录与文件系统变更 API、switch 和编辑器协议。确定性脚本对两代各执行 9 次无缓存构建，迁移示例项目及其标准库和运行库，并轮换临时目录和 locale。脚本比较 C、声明、原生可执行文件和规范化的正负诊断 JSON。

指定一个新的输出文件。JSON 记录三份引导报告的摘要、候选源码和产物、参考编译器和验收脚本的摘要、每项门禁的退出码、耗时和日志。功能失败时仍写出报告并返回 1。输入包校验失败时直接返回 1。

完整门禁根据包内资源加入 `strings`、`gc` 和 `http_soak`。文本专项覆盖跨产物静态链接、动态库导出和真实增量缓存。回收专项测量跨模块字符串、集合桶和丢弃 Map 的峰值 RSS，也验证挂起协程里的值在回收后仍可读取。HTTP 专项分别用普通和增量构建运行，逐字节检查响应正文并记录峰值 RSS。

带 `task-spawn.xts` 的候选运行 `verify_task_spawn.py`，覆盖两代编译器、跨模块与冷热分模块构建、参数求值顺序、句柄推导、重复等待及入口收尾。专项用两个占用工作线程的回调验证异步定时器仍能推进。独立运行时传入 `--bundle <候选目录>` 或 `--compiler <开发版 xtsc>`。

支持任务帧回收的候选会额外验证作用域退出、分配失败，以及固定四路并发的 10 万与 100 万次提交。分配计数器只加入临时运行库，`--output <报告路径>` 可保存存活帧和峰值 RSS。对 v73 保留帧基线加 `--compare-retained` 可运行同一负载作对照。

带 `task-async.xts` 的候选还验证工作任务的定时挂起。验收用两条 pthread 的握手占住挂起前的原线程，核对另一条线程在截止时间后恢复同一任务。覆盖跨模块整程序和冷、热增量构建，同一函数直接等待和并行提交，以及未等待的定时器故障由入口返回状态 70。

### 快速门禁与并行

`--quick` 只运行内环的 8 项：`bundle_resources`、stage2 的 `lexer`、`parser`、`binder`、`loader`、`typecheck`，以及 `std` 和 `editor`。它仍校验三份包的来源和两条引导链，只运行候选的 stage2，不重复 stage3 和完整功能矩阵。

`--jobs` 控制并行度，默认 4；`--jobs 1` 退回串行。报告的 `mode`、`jobs` 和 `wallSeconds` 记录本次选择与套件阶段的墙钟耗时。并行只改变执行调度，套件命令、断言、超时和结果顺序保持不变。

所有套件都只监听系统分配的回环端口（端口 0），或先申请自己的监听端口再验证冲突，没有固定端口。各套件使用独立的临时目录和构建缓存目录，并行时不会互相覆盖。沙箱若禁止绑定 `127.0.0.1`，网络套件会失败，需要在沙箱外运行完整门禁。

v59 r2 上的实测：完整门禁 39/39 通过，4 个并行 worker 的套件阶段墙钟为 253.4 秒，同一候选的串行报告套件耗时合计 1009.8 秒，逐套件的通过状态和退出码一致。快速门禁 8/8 通过，并行墙钟 44.0 秒，串行 72.9 秒。

本机结果用于发布前复核。独立宿主与 CI、两轮性能记录、固定 seed 的完整诊断 golden 对照和连续两次发布仍按 [ADR 发布门禁](../docs/adr/0001-self-hosting.md#发布门禁) 执行。

## 构造字段标记

v23 的构造初始化检查沿用模块 AST 节点索引，分配 `ceil(N/8)` 字节。macOS arm64 上分别比较 v22 的每节点一字节、每节点一位、按类字段连续编号的位集。三种编译器均由同一 v22 stage2 使用同一 Clang 的 `--release --no-cache` 选项构建。表中的数字是分配器收到的专用标记字节数，另用插桩核实。密集编号方案还在模块检查器中保存一个 `usize` 容量。

| 输入 | v22 | 按 AST 节点压位 | 按字段连续编号 |
| --- | ---: | ---: | ---: |
| 80,042 个节点，4 个字段 | 80,042 | 10,006 | 1 |
| 300 个类，每类 8 个字段 | 15,306 | 1,914 | 1 |
| 单类 1,024 个字段 | 6,153 | 770 | 128 |
| 256 个空类 | 262 | 33 | 0 |
| 无类的大模块 | 0 | 0 | 0 |
| 仓库中的 player-position 示例 | 107 | 14 | 1 |

度量整次 `xtsc --check --json`，输出重定向至空设备，包含启动、加载、前端和 JSON 生成。每组先比对完整 JSON、预热，再交错执行三种实现的六种排列。两轮使用不同种子，每种实现每项分别取 18 和 36 个独立进程样本，峰值 RSS 取各进程 `wait4` 读数的中位数。4 字段大模块的 p50 依次为 **24.34 / 25.87 / 23.83 ms** 和 **23.50 / 20.90 / 21.37 ms**。RSS 中位数在此样例为 26.62–26.67 MiB。密集编号需要保存字段序号、复用容量并逐类清零，两轮数据未显示额外的全进程收益。选择按节点压位。此处没有度量 C 编译或链接。[第一轮原始样本](../target/self-host/work-1-v23-experiment/comparison-1.json) · [第二轮原始样本](../target/self-host/work-1-v23-experiment/comparison-2.json) · [分配插桩](../target/self-host/work-1-v23-experiment/allocation-review/report.json)

在仓库根目录复现时使用新的临时目录。密集编号方案的差异基于 v22 的冻结源码。

```sh
bench_dir=$(mktemp -d)
base_bundle="$PWD/target/self-host/work-1-v22-inline-candidate"
ast_bundle="$PWD/target/self-host/work-1-v23-field-marks-candidate"
base_cc="$base_bundle/stage2/xtsc"
native_cc=/opt/homebrew/opt/llvm/bin/clang
cp -R "$base_bundle/sources" "$bench_dir/dense"
patch -s -d "$bench_dir/dense" -p1 < bootstrap/results/field-marks-dense.patch
"$base_cc" "$bench_dir/dense/compiler/driver.xts" --std "$bench_dir/dense/stdlib/std.xts" \
  --runtime-dir "$bench_dir/dense/src" --release --no-cache --cc "$native_cc" -o "$bench_dir/dense-xtsc"
"$base_cc" "$base_bundle/sources/compiler/parser.xts" --release --no-cache --cc "$native_cc" -o "$bench_dir/parser"
python3 -B bootstrap/benchmark_field_marks.py --base "$base_cc" --ast "$ast_bundle/stage2/xtsc" \
  --dense "$bench_dir/dense-xtsc" --parser "$bench_dir/parser" --sources "$base_bundle/sources" \
  --cycles 6 --seed 4321 --output "$bench_dir/comparison.json"
```

## 校验和恢复

```sh
python3 bootstrap/bootstrap.py verify seed-v0
python3 bootstrap/bootstrap.py verify seed-v1-lexer-r2
python3 bootstrap/bootstrap.py verify seed-v3-switch
python3 bootstrap/bootstrap.py verify seed-v2-selfhost
python3 bootstrap/bootstrap.py rebuild seed-v3-switch --output /tmp/xtsc-seed-v3
python3 bootstrap/bootstrap.py rebuild seed-v2-selfhost --output /tmp/xtsc-seed-v2
```

`verify` 检查归档、每个源文件、二进制和工具链，再重新生成并比较诊断与 C golden。任何摘要或工具链不一致都返回非零退出码。`rebuild` 校验源码归档、逐文件摘要和工具链，在隔离目录重新编译，只有重建二进制 SHA-256 相同才发布到指定输出路径。现有 seed 二进制缺失时也可从已锁定的源码恢复。

Rust seed 的 release 构建采用仓库现有 profile。默认链接的重复产物差异涉及 Mach-O UUID 和对应签名页哈希。`macho-uuid-adhoc-v1` 先固定 ad-hoc 签名身份和大小，将 UUID 与签名载荷置零后计算 SHA-256，取前 16 字节作为 UUID，再重新签名并校验。该操作修改 UUID 和签名元数据，恢复验收随后比较整个可执行文件并实际执行 `--version`。不同隔离源码目录的重建产物具有相同摘要。当前 macOS 的 dyld 要求保留 LC_UUID。

Golden 的 `.xts` 输入在 `corpus/`，覆盖类型推导、中文与 emoji、错误字符串、类型错误和导出切片。若种子的归档包含 `stdlib/std.xts`，同名的 `corpus/std/` 语料将用于新标准库。复测早期固定 seed 时使用基线记录的文件扩展名。比较时将临时语料根路径替换为 `<corpus>`。

## 词法器

```sh
cargo build --release
./target/release/xtsc compiler/lexer.xts --release --no-cache -o /tmp/xts-lexer
/tmp/xts-lexer examples/main.xts
python3 bootstrap/verify_lexer.py --output /tmp/xts-lexer-check.json
python3 bootstrap/verify_lexer.py --sanitize --output /tmp/xts-lexer-sanitized.json
```

`compiler/lexer.xts` 实现扫描、数字拼写规则、字符串转义、模板插值、UTF-8 位置、token 列表、诊断和 JSON 输出。`compiler/buffer.xts` 实现字节缓冲区的检查与扩容。`compiler/platform.xts` 声明 libc 的分配、文件、字节输出和 `strtod` 接口。词法器通过 `std.print` 输出 JSON 文本。差分默认使用当前 Rust 编译器的词法实现。历史种子使用各自的源码归档和 golden 验证。

记录使用值复制，原生缓冲区使用显式所有者。扩容成功后替换原来的数据指针。`realloc` 失败结束进程并返回 70。正常和词法错误路径由 `dispose` 释放每个字符串、token 存储和源文件。容量和元素大小乘法使用语言的溢出检查。源码读取后验证 UTF-8，再按 Unicode scalar 计算列号、按 UTF-8 字节计算起止偏移。

这些缓冲区是编译器内部的可信 `unsafe` 实现。语言的通用所有权、借用、泛型容器和可恢复 OOM 错误仍待实现。

成功时返回 0，词法错误返回 1，并输出一个 JSON 对象。文件或 UTF-8 输入错误返回 2。Rust seed 的 `--lex --json` 使用同一词法协议，独立于编辑器的 `--check --json` 协议。差分比较解析后的 JSON，核对所有 token 值、位置、错误与退出码，允许等值浮点数采用不同的十进制拼写。

## XTS parser 解析自举源码

```sh
cargo build --release
./target/release/xtsc compiler/parser.xts --release --no-cache -o /tmp/xts-parser
printf '%s\n' '!ready || index + 1 >= size && enabled' > /tmp/xts-expression.xts
/tmp/xts-parser /tmp/xts-expression.xts
/tmp/xts-parser --module compiler/parser.xts
python3 bootstrap/verify_parser.py
python3 bootstrap/verify_parser.py --sanitize
```

`compiler/parser.xts` 复用 XTS lexer 的 token 和源码位置。表达式模式读取一条表达式及可选分号，支持数值、布尔、字符串、数组和记录字面量，支持后缀链、一元 `-` 和 `!`、算术、比较、逻辑运算及 `as` 类型转换。运算符沿用 Rust parser 的优先级，字符串值由 lexer 解码。

`--module` 解析单文件，支持命名导入和命名空间导入，支持 `type` 和 `export type` 记录、判别联合、`interface` 字段、方法和单基/多基 `extends` 签名、嵌套类型实参与非负整数类型实参。函数可定义、导出或用 `declare function` 声明原生符号。函数体支持判别联合 `switch`、`while`、经典 `for`、循环内 `break` / `continue`、后置 `++` / `--` 语句、`unsafe` 块，以及原有的 `let` / `const`、`if` / `else`、`return` 和赋值。导入名称和路径保留在 AST 中，供项目 loader 使用。

验收脚本逐个解析 `compiler/` 下的 `.xts` 源码，并校验 AST 引用、源码范围和列表顺序。

成功时输出 JSON AST，`root` 和子节点引用是 `nodes` 的下标，省略的子节点用 `null` 表示。参数、语句和声明按源码顺序排列。位置沿用 lexer 的起止字节偏移与行列号。语法或词法错误返回 1，输入读取错误返回 2，分配失败返回 70。

## XTS loader 解析整个自举项目

```sh
./target/release/xtsc compiler/loader.xts --release --no-cache -o /tmp/xts-loader
/tmp/xts-loader compiler/loader.xts
python3 bootstrap/verify_loader.py
python3 bootstrap/verify_loader.py --sanitize
```

loader 在同一进程复用 XTS lexer 和 parser。相对路径从导入者所在目录解析。无扩展名时依次查找 `foo.xts` 和 `foo/index.xts`，显式扩展名必须是 `.xts`。普通文件检查使用 macOS 的文件属性接口。`std` 默认读取当前目录下的 `stdlib/std.xts`，从其他目录运行时可通过 `--std <std.xts>` 指定文件。

loader 按 import 的源码顺序做深度优先遍历，以规范化绝对路径查找模块。同一个共享依赖只解析一次。发现指回当前依赖链的导入时立即停止，并在关闭环的 import 路径处报告 `module_cycle` 和完整的环。依赖错误返回 1，入口读取或路径错误返回 2，分配失败返回 70。

成功时输出一个 JSON 对象，`root` 是入口在 `modules` 中的下标。每个模块包含 `path`、局部 AST 的 `root` 和 `nodes`。`edges` 中的 `importer` 与 `target` 是模块下标，`node` 是导入者 AST 中的 import 节点下标。以 `loader.xts` 为入口时会解析 6 个模块和 13 条依赖边。

## XTS 跨模块符号绑定

```sh
./target/release/xtsc compiler/binder.xts --release --no-cache -o /tmp/xts-binder
/tmp/xts-binder compiler/binder.xts
python3 bootstrap/verify_binder.py
python3 bootstrap/verify_binder.py --sanitize
```

`binder.xts` 复用 loader 的内存模块图。它先收集各模块的类型、函数和重载，再解析命名导入、命名空间导入、类型引用和可静态定位的函数调用。命名导入及命名空间调用仅能绑定到目标模块显式导出的声明。函数调用保留可见的重载候选。命名空间和函数名可被当前作用域的参数、局部变量遮蔽。

绑定器报告重复导入、名称冲突、重复类型、参数签名相同的重载、未知类型和无效的内建类型实参。失败时返回 1 并输出首条诊断，其范围使用 UTF-8 字节偏移和从 1 开始的行列号。

成功时在模块图上附加 `bindings`。每条绑定的 `module` 和 `node` 标识引用，`target` 标识源模块，`declarations` 列出该模块内的声明节点。命名空间绑定只指向模块，声明列表为空。

## XTS 局部推导与调用检查

```sh
./target/release/xtsc compiler/typecheck.xts --release --no-cache -o /tmp/xts-check
/tmp/xts-check examples/inference.xts
/tmp/xts-check compiler/typecheck.xts
python3 bootstrap/verify_typecheck.py
python3 bootstrap/verify_typecheck.py --sanitize
python3 bootstrap/verify_typecheck.py \
  --bootstrap target/self-host/work-1-v37-map-inline-key-r2-candidate/stage2/xtsc \
  --reference target/debug/xtsc
```

`typecheck.xts` 直接使用 XTS loader 和 binder 的内存结果。局部变量优先使用显式注解，省略注解时从初始化表达式推导。支持标量、固定数组、命名记录上下文和函数返回值，检查同作用域重复声明、参数、赋值和返回。类型标注以模块与声明标识区分同名记录。

`--bootstrap` 指定编译 `compiler/typecheck.xts` 的编译器，`--reference` 固定指向 Rust 参考编译器。参考编译器运行 `--check --json` 生成提示和诊断基线，并构建同源参考检查器生成调用关系基线。门禁比较两个检查器的完整 JSON 结构、状态、归一化后的 `std` 路径、提示和调用，负例还严格检查 `code`、UTF-8 字节范围、按源码独立计算的行列号和可选结构字段。自举诊断的详细英文文案不对参考文案直接比较，文案只对 Rust 参考诊断断言。废弃的 `--compiler` 仅作为 `--bootstrap` 的别名，不再同时选择参考编译器。脚本在构建前固定 `compiler/*.xts` 清单，避免并发增删入口改变验收数量。报告输出两个编译器的绝对路径、SHA-256 和固定清单中的模块数。

调用先过滤参数个数，再逐参数比较匹配。精确匹配优于整数 literal 的可表示转换和局部数组到只读 `Slice<T>` 的借用。记录和数组字面量按候选参数类型检查。候选必须在至少一个位置更优，并且在其他位置都没有劣势，才能胜过另一个候选。选定的原生函数和指针签名检查 `unsafe` 上下文。

检查器验证判别字段与标签，并用字面量标签选择构造的变体。`const` 和函数参数可通过标签比较在分支、短路表达式、循环体及提前退出后的路径收窄。只余一个变体时可以读取其载荷。收窄随词法作用域撤销，遮蔽产生独立的绑定。

接口检查按声明字段验证记录。字段按名称和完全相同的声明类型匹配，额外字段允许。进入接口类型时，检查结果记录规范字段投影以及具体源类型，供 C 生成器复制字段并丢弃额外成员。接口静态值上的字段只读，方法调用和构造分别报告稳定诊断。

检查器支持取地址、指针偏移、读写及 volatile 读写、空指针、宿主参数与 `sizeOf` 的类型规则。`addressOf` 需要可写存储，偏移与参数索引使用 `usize`，读写按指针的目标类型检查。`ptrIsNull`、`argumentCount` 和 `sizeOf` 可在安全上下文调用，其他指针与取参数操作要求 `unsafe`。

成功 JSON 包含与 Rust `--check --json` 同形的 `hints`，另有 `calls` 记录已绑定调用的声明文件、位置和返回类型。类型错误返回 1，输出首条诊断，带 `line`、`column`、`endLine`、`endColumn` 和空 `hints`。真实 stage2 和 stage3 输出已通过 VS Code 扩展的协议解析器。`xts-check` 通过以 `compiler/typecheck.xts` 为入口的完整源码自检。差分验收遍历 `compiler/` 下的每个源码入口，并逐条比较推导提示。完整诊断文案、布局与借用检查继续按 ADR 验收。

## 判别联合穷尽 switch

```sh
python3 bootstrap/verify_switch.py --bundle target/self-host/work-1-v37-map-inline-key-r2-candidate \
  --reference target/debug/xtsc
python3 bootstrap/verify_switch.py --compiler /path/to/xtsc
```

`verify_switch.py` 在两代自举编译器上覆盖无 default 的全变体分派、部分 case 加 default、payload 收窄、必然退出、自动退出、嵌套 switch、跨模块联合和 Unicode 标签。负例覆盖不支持的数值类型与可变联合 selector、非判别字段、非字符串和未知标签、重复标签、缺失变体、不可达或 misplaced default。提供 `--reference` 时，两代和 Rust reference 的 stdout、退出码、诊断码及坐标逐项比较。

判别联合的 switch selector 必须引用不可变联合局部或参数的判别字段。case 标签使用与判别字段同类型的字符串或布尔字面量，每个 case 或 default 的主体必须是独立块。分支执行完自身块后结束，没有 fallthrough，case 块也不能以 `break` 退出 switch。无 default 时必须覆盖全部变体。default 最多一个且必须最后，显式覆盖全部变体后出现的 default 不可达。每个 case 按自身标签收窄 payload，default 收窄到前面未列出的变体。所有分支均退出时，switch 本身也保证退出。

稳定诊断及其验收编号如下。

| 数字 | code |
| --- | --- |
| 28 | `unknown_union_tag` |
| 79 | `invalid_switch_selector` |
| 80 | `invalid_switch_case` |
| 81 | `duplicate_switch_case` |
| 82 | `non_exhaustive_switch` |
| 83 | `unreachable_switch_default` |
| 84 | `invalid_switch_default` |

interface 方法仍是静态见证，switch 不增加动态分派。编辑器侧对应语法着色、snippet 和诊断 code 透传测试见 [VS Code 扩展](../editors/vscode/README.md#discriminated-union-switch)。

## 源码格式与静态风格检查

```sh
./target/release/xtsc fmt examples/main.xts
./target/release/xtsc fmt --check examples/main.xts
./target/release/xtsc fmt --stdin < examples/main.xts
./target/release/xtsc lint --json examples/main.xts
python3 bootstrap/verify_format.py --compiler target/release/xtsc
```

格式化规则包括两空格花括号缩进、行内二元运算符和赋值号两侧各一个空格、逗号和冒号及花括号间距、至多一个连续空行、删除受保护文本外的尾随空白、LF 行尾和末尾换行。`<<`/`>>` 作为整体处理，泛型尖括号、一元运算符、字符串、模板和注释内容保持原样。改写通过同目录临时文件和原子替换发布，并保留原权限位。lint 为缩进、运算符间距、标点间距、尾随空白、空行、末尾换行和 CRLF 使用稳定 `lint/*` 代码。空文件无需改写且 lint 成功，行注释中的 `/*` 不扩大模板或块注释保护区。

Rust CLI 与 XTS 自举驱动均提供结构性格式和风格诊断。`fmt` 在 lexer 和 parser 校验源码后执行格式化。`lint --json` 沿用检查协议，并为诊断增加 `severity` 和稳定 `code`。成功时返回 0，存在风格警告或语法错误时返回 1。

以下命令使用集成包两代编译器验收文件改写、stdin、lint 诊断以及组合告警。VS Code 的 `staticTs.compilerPath` 可指向这个包的 `stage2/xtsc`。

```sh
python3 bootstrap/verify_format.py --bundle target/self-host/work-1-v37-map-inline-key-r2-candidate
```

行级 lint 诊断复用布局中的物理行号和行首偏移，不再为每条告警从文件起点重扫。8,000 行、每行两个告警的 3 次进程中位数从 `work-9` 的约 1.46–1.84 秒降至 `work-2-lint-index` 的约 71–77 ms。

## 项目模板初始化

```sh
xtsc init my-app
xtsc run my-app/main.xts
python3 bootstrap/verify_init.py --bundle target/self-host/work-3-v96-init-r2-candidate
```

`xtsc init` 创建 `main.xts`、`README.md` 和 `.gitignore`，只允许不存在的单层目录或已有空目录，不覆盖已有文件。`verify_init.py` 对两代自举编译器核对模板字节、运行结果、参数错误和非空目录保护。

## 原生函数值

```sh
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_functions.py \
  --bundle target/self-host/work-1-v49-http-health-candidate
xtsc run examples/callbacks.xts
```

专项用两代编译器验证箭头、具名函数作值、跨模块重载、回调返回值、求值顺序和分模块缓存。闭包用例覆盖共享写入、工厂独立绑定、嵌套捕获和循环体局部，C 入口用 ASan/UBSan 和分配计数验证回收。负例覆盖借用捕获、签名不匹配、无初始化函数值、类型推导不足和 C ABI 边界。[函数值规格](../docs/spec.md#29-原生函数值)

## 原生 Map、Set 与可空类型

```sh
xtsc run examples/map.xts
xtsc run examples/typed-map.xts
xtsc run examples/set.xts
xtsc run examples/nullable.xts
xtsc run examples/non-null.xts
python3 -B bootstrap/verify_nullable.py --bundle target/self-host/work-1-v37-map-inline-key-r2-candidate
python3 -B bootstrap/verify_collect.py --bundle target/self-host/work-1-v37-map-inline-key-r2-candidate
```

集合专项运行 stage2 和 stage3，覆盖真实模块调用、扩容时的别名、删除重插、零值、C 入口重入及未释放的分配计数，并检查只使用类型注解的生成 C 会裁剪哈希实现。35 种 Map 和 5 种 Set 实例在原生优化构建和 ASan/UBSan 下对照输出，字符串键和值另经释放原缓冲区的 C 回调测试。

### v105 有界整数容器实验

[布局分析](../docs/adr/0005-collections.md#v105-有界整数容器实验) · [macOS 逐轮结果](results/2026-12-29-macos-arm64-v105-layouts.json) · [Windows 逐轮结果](results/2026-12-31-windows-x64-v105-layouts.json)

本实验使用已验收的 macOS v104-r1 或 Windows v104 包、Python 3 和 Clang。它不会安装新的编译器。以下命令分开运行，消毒器只验证正确性，不参与速度排名。

```sh
export XTSC_CC=/opt/homebrew/opt/llvm/bin/clang
python3 -B bench/dense_collections.py --bundle target/self-host/work-2-v104-r1-candidate \
  --sanitize --output target/dense-checked.json
python3 -B bench/dense_collections.py --bundle target/self-host/work-2-v104-r1-candidate \
  --rounds 12 --output target/dense-release.json
```

Windows x64 在仓库根目录执行以下 PowerShell 命令。未指定 `XTSC_CC` 时，脚本优先使用便携包内的 Clang。

```powershell
$env:XTSC_TEST_BUNDLE = (Resolve-Path .\dist\xtsc-windows-x64-v104).Path
New-Item -ItemType Directory -Path target -Force | Out-Null
py -3 -X utf8 -B bench/dense_collections.py --bundle $env:XTSC_TEST_BUNDLE --sanitize --output target/dense-checked.json
py -3 -X utf8 -B bench/dense_collections.py --bundle $env:XTSC_TEST_BUNDLE --rounds 12 --output target/dense-release.json
```

基准用 `xtsc --release --no-cache --emit=c` 取得 v104 的 `Map<u32, u32>` 与 `Set<u32>` 特化，再用相同的 Clang C11 `-O2 -fno-fast-math -ffp-contract=off` 分别构建七种布局。每个进程只运行一种布局。每组预热一次，再轮转并颠倒进程启动顺序，取 12 次中位数。原型和哈希对照共享同一份二进制输入。Python 对照字典和集合检查结果，另用带计数的程序核对分配、扩容峰值和释放。

- `keys` 是存活键数，`domain` 是键的排他上界。用固定种子 105 生成数据，包含零和最高键。除全满组外，混合查询一半命中，删除后换入不相交的另一批键，偶数轮后恢复。全满组删除后插回原键。
- `buildUs` 含初始化和首次装入。`hitNs`、`mixedNs` 按单次查询计，`churnPairNs` 按一次删除加一次插入计，`scanNs` 按一次遍历中的每个存活元素计。遍历使用相同的累加工作，不含回调。紧凑哈希对照直接扫描桶，公开的保序语义另用带顺序链接的哈希表测量。
- `storage.liveBytes` 只计存活的后备存储，不含对象头、分配器元数据和输入。`peakBytes` 包含扩容时同时存活的新旧缓冲区。macOS 和 Linux 通过 `wait4` 采集 `rssMiB` 和 `cpuMs`。Windows 通过 `GetProcessTimes` 采集 `cpuMs`，用 `peakWorkingSetMiB` 单列进程峰值工作集。进程计数包含程序及输入，未写入的零页可能尚未驻留。

### v105 调用点反向索引

[实验设计和选型](../docs/adr/0005-collections.md#编译器调用点反向索引) · [Windows 原始数据](results/2026-12-31-windows-x64-v105-references.json) · [复现脚本](../bench/reference_index.py)

脚本从便携包的 `report.json`、`stage2/check.json` 和冻结源码提取调用与目标坐标，校验编译器、检查报告、运行库、标准库及参与的源文件摘要。声明候选按行首函数声明识别，每个实际目标都必须匹配文件、行、列。三组键在计时前生成，跨文件累加时保留原始换行字节。三种布局共用同一份 XTS 循环，分别编译为独立程序。PowerShell 下从仓库根目录执行以下命令。

```powershell
$bundle = (Resolve-Path .\dist\xtsc-windows-x64-v104).Path
New-Item -ItemType Directory -Path target -Force | Out-Null
py -3 -X utf8 -B bench/reference_index.py --bundle $bundle --stage stage2 --sanitize --output target/refs-checked2.json
py -3 -X utf8 -B bench/reference_index.py --bundle $bundle --stage stage3 --sanitize --output target/refs-checked3.json
py -3 -X utf8 -B bench/reference_index.py --bundle $bundle --rounds 12 --output target/refs-release.json
py -3 -X utf8 -B bench/reference_index.py --bundle $bundle --rounds 6 --passes 32 --output target/refs-scale.json
```

- 执行[边界用例](../bench/dense_map_test.xts)，再通过[独立分配探针](../bench/reference_alloc.h)强制合法构造分配失败。检查无效上界不触发分配、失败结果不可写、释放后存活字节归零。插桩与无插桩程序都逐项对照 Python 按完整坐标分组得到的前驱和链头。
- Release 每组预热一次，正式轮数取 6 的倍数，轮转并交替反转三种布局的启动顺序。每个进程只建一次表，默认做 128 轮查询和完整引用链遍历。`--passes 32` 用于核对总耗时随重复次数的变化。`--sanitize` 只做正确性检查。
- `buildUs` 含建表和写入链表，`lookupNs` 为单次查链头，`walkUs` 为一轮完整引用链遍历。`storage` 只跟踪索引表的后备存储，进程内存另列。编号转换、输入读取、输出和释放均在计时外。

### v104 字节集合位图基准

`bench/set_u8.py` 对两个包使用同一份输入和 `--release --no-cache`。每组先各预热一次，再交替先后顺序各跑 12 次。程序内的单调时钟只测目标循环，进程 CPU 包含输入准备和退出。`--metrics` 使用单独的二进制。均匀访问 256 种字节时，4、128、224 和 256 个键分别对应约 1.56%、50%、87.5% 和 100% 命中。结果不应外推到所有查询分布。

```sh
python3 -B bench/set_u8.py --previous target/self-host/work-2-v103-r1-candidate \
  --candidate target/self-host/work-2-v104-r1-candidate --rounds 12 --output target/set-u8.json
python3 -B bootstrap/verify_byte_set.py --bundle target/self-host/work-2-v104-r1-candidate --sanitize
xtsc run examples/byte-set.xts --release --no-alloc --metrics
xtsc run bench/set_u8_escape.xts --release --no-cache --metrics
```

| 循环负载 | v103-r1 中位数 | v104-r1 中位数 | 耗时比 |
| --- | ---: | ---: | ---: |
| 查询 4 个键 | 102.17 ms | 10.52 ms | 9.71× |
| 查询 128 个键 | 131.90 ms | 77.95 ms | 1.69× |
| 查询 224 个键 | 70.80 ms | 26.51 ms | 2.67× |
| 查询 256 个键 | 58.62 ms | 9.23 ms | 6.35× |
| 重复插入 | 18.08 ms | 6.26 ms | 2.89× |
| 删除后重插 | 77.89 ms | 6.34 ms | 12.29× |
| 反复创建四元素集合 | 21.10 ms | 1.77 ms | 11.93× |
| 8 MiB 按 1 KiB 分块去重 | 67.68 ms | 12.71 ms | 5.33× |
| 带一次遍历的 128 键查询对照 | 70.77 ms | 70.50 ms | 1.00× |

查询每档 16,777,216 次。重复插入与删除重插各 4,194,304 轮。短命集合 524,288 个。有序对照为 8,388,608 次查询和一次遍历，验证两版保留相同实现。分块去重中每个集合只计本块，累计托管分配从 33,521,664 字节降至 0，进程 CPU 中位数从 69.59 ms 降至 14.75 ms。累计分配不等于峰值驻留内存。跨函数返回的压力样例应输出 `146309625`，两版仍各分配 500,001 个对象。[详细结果](results/2026-12-29-macos-arm64-v104.json)

### 窄整数 Set 查询基准

在 M1 Pro 上用同一份生成 C 拆分 v29 查询路径。419 万次查询中，有下标检查的原路径与移除检查的夹具分别用时 41.76 ms 和 41.85 ms。用寄存器中的等价键替代输入数组读取时为 36.26 ms。单测索引与取键为 2.95 ms，同一循环附加哈希为 6.97 ms。各替换会改变机器码及硬件行为，数字按独立对照解读。[归因样本](../target/benchmarks/v29-integer-has/attribution.json)

v30 为 `Set<i32>`、`Set<u32>` 和 `Set<u8>` 按键宽选择单数组布局，测试使用 131,072 个键、4,194,304 次查询及 50% 命中。下表是 18 轮交错运行的各阶段中位数，单位是毫秒。XTS 使用 Clang `-O2`，Rust 使用标准 `HashSet<i32>` 和 `-C opt-level=3`，Go 使用 `map[int32]struct{}` 和默认优化。每轮校验命中数、删除数和最终大小。

| 实现 | 插入 | 查询 | 删除 | 每轮总时长 |
| --- | ---: | ---: | ---: | ---: |
| XTS v29 | 3.27 | 41.95 | 1.82 | 46.96 |
| XTS v30 | 3.46 | 22.76 | 1.68 | 27.84 |
| Rust 1.97.1 | 3.39 | 31.25 | 0.99 | 35.67 |
| Go 1.26.2 | 5.78 | 42.82 | 2.27 | 51.04 |

同样使用 `collect` 的旧布局基线为 41.71 ms。v30 在 18 对样本中均降低了查询耗时，查询中位数下降约 45%。131,072 个窄整数键触发 262,144 桶时，表缓冲区从 2,097,152 字节减至 1,048,580 字节。额外场景中，接近扩容阈值的大表查询从 65.62 ms 降至 43.74 ms，128 个 `i32` 键从 2.59 ms 降至 2.04 ms。`u8` 小表的查询收益随轮次波动。[复现脚本](../target/benchmarks/v29-integer-has/verify_set32_release.py) · [原始样本](../target/benchmarks/v29-integer-has/set32-release-comparison.json)

### 字符串 Set 的临时键和回收

在同一台 M1 Pro 上交错运行冻结的 v30、v31 和 v32，每个负载各 12 轮，校验每次运行累加的集合大小。v31 让字符串 Set 的直接数字 `toString()` 插入实参借用栈缓冲区。v32 对已证明局部的字符串 Set 提前释放对象、桶和键，同时让原生 `has` 和 `delete` 借用直接数字实参。[原始样本](../target/benchmarks/v32-set-scopes/comparison.json)

| 负载 | v30 峰值 MiB | v31 峰值 MiB | v32 峰值 MiB |
| --- | ---: | ---: | ---: |
| 5 千个单键集合 | 2.75 | 2.75 | 1.69 |
| 5 万个单键集合 | 12.59 | 12.58 | 1.69 |
| 50 万个单键集合 | 110.92 | 110.92 | 1.69 |
| 200 万次重复插入 | 32.45 | 1.67 | 1.69 |
| 40 万次不同键插入 | 22.42 | 22.34 | 4.63 |

200 万次重复插入的循环中位数分别为 31.17、21.31 和 20.88 ms。50 万个单键集合的进程中位数分别为 53.86、53.65 和 38.67 ms，包含启动和清理。v32 在循环内释放集合，循环中位数从 v30 的 22.80 ms 增至 26.43 ms。[复现脚本](../target/benchmarks/v32-set-scopes/run.py)

### 重复构造字符串 Map

每组新建一个 Map，把 0 至 99 的十进制字符串作为键，外层数字的十进制字符串作为值。每轮累加表的大小作为校验。下表记录 M1 Pro 八轮交错样本的中位数，循环时间不含原生编译，RSS 为进程峰值。[原始样本](../target/benchmarks/v35-map-strings/release-comparison.json)

| 500 万次插入 | 循环耗时 | 峰值 RSS |
| --- | ---: | ---: |
| Bun 1.4.4 | 99.9 ms | 36.2 MiB |
| XTS v34 默认构建 | 823.1 ms | 612.6 MiB |
| XTS v35 默认构建 | 656.8 ms | 1.75 MiB |
| XTS v34 Release | 236.3 ms | 612.6 MiB |
| XTS v35 Release | 133.9 ms | 1.78 MiB |

5000 万次插入的三轮对照中，Bun、v35 默认构建、v35 Release 的循环中位数分别为 1.00、6.99、1.46 秒。同一份生成 C 的对照中，两位十进制格式化把该组中位数从 154.0 降至 132.7 ms。额外将初始容量固定为 256 桶时为 99.0 ms，此结果用于定位反复扩容开销。对照脚本记录编译、循环、整进程和峰值 RSS。[完整负载](../target/benchmarks/v35-map-strings/full-workload.json) · [扩容与转换对照](../target/benchmarks/v35-map-strings/runtime-controls.json) · [复现脚本](../target/benchmarks/v35-map-strings/measure.py)

## 局部对象与字符串回收

类专项覆盖作用域内的栈对象、局部文本的栈缓冲区，以及长文本在 `return`、`break`、`continue` 和正常退出时的释放。整程序和分模块构建会读回跨作用域的类引用、字符串和 Map 值。ASan/UBSan 构建检查定制 `std` 保留字符串参数的行为，逐次重入时读取运行库的存活分配块计数。[类专项](verify_classes.py)

```sh
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_classes.py \
  --bundle target/self-host/work-1-v37-map-inline-key-r2-candidate
```

Apple M1 Pro 上 v35 和 v36 各跑十轮 Release，对照校验值一致。循环计时从原生程序内部采集，RSS 是进程峰值。[原始样本](../target/benchmarks/v36-local-storage/comparison.json) · [复现脚本](../target/benchmarks/v36-local-storage/measure.py)

| 负载 | v35 循环中位数 | v36 循环中位数 | v35 峰值 RSS | v36 峰值 RSS |
| --- | ---: | ---: | ---: | ---: |
| 100 万次构造小对象、拼接并查询文本 | 22.84 ms | 13.17 ms | 46.89 MiB | 1.64 MiB |
| 50 万次拼接长文本并查询 | 34.48 ms | 30.89 ms | 188.42 MiB | 1.66 MiB |
| 500 万次 Map 插入，键值先保存到局部变量 | 209.95 ms | 128.69 ms | 87.13 MiB | 1.75 MiB |
| 5000 万次 Map 插入，键值直接传给 `set` | 1382.87 ms | 1388.24 ms | 1.78 MiB | 1.78 MiB |

## XTS 标准库数学 API

```sh
python3 bootstrap/verify_std.py --bundle target/self-host/work-1-v37-map-inline-key-r2-candidate
python3 bootstrap/verify_json.py --bundle target/self-host/work-1-v37-map-inline-key-r2-candidate
python3 bootstrap/verify_std.py --compiler /path/to/xtsc
```

`stdlib/std.xts` 通过模块私有的 `declare function` 绑定宿主 C 数学库，并在导出的 `unsafe` 边界内调用。示例和验收覆盖 `abs`、`min`、`max`、取整、幂、指数、对数、三角函数、`atan2`、`hypot` 和 `fmod`，同时检查命名空间导入与具名导入。`--bundle` 会对 stage2、stage3 分别编译运行；`--compiler` 只接受已支持 `--std`、`--runtime-dir` 和 `--check --json` 的 XTS 驱动。
使用 `--bundle` 时，标准库和运行库固定从构建包的 `sources/stdlib/std.xts` 与 `sources/src` 读取，不依赖当前工作区的同名资源。

## XTS 标准库 UTC 时间 API

```sh
python3 bootstrap/verify_time.py --bundle target/self-host/work-3-v59-ok-if-r2-candidate
python3 bootstrap/verify_time.py --compiler /path/to/xtsc
```

`stdlib/time.xts` 导出墙钟、单调时钟、UTC 日期换算和文本格式化。`stdlib/os.xts` 导出阻塞休眠 `sleepMillis`，协程用 `await os.sleep` 等待。`DateTime.year` 使用 `usize`，月、日、时、分、秒和星期使用 `u8`。Gregorian 换算只做整数运算，输入是从 Unix 纪元起的非负 `usize` 秒或毫秒，不读取本地时区或 C `tm`。`DateTime.year` 因此覆盖完整 `usize` 秒输入范围。`unixMillis` 也返回 `usize`，宿主墙钟早于 1970-01-01 时，带检查的毫秒换算触发 `integer overflow`。`--bundle` 默认使用构建包自己的 `sources/stdlib/std.xts` 和 `sources/src`，也可用 `--stdlib`、`--runtime-dir` 显式覆盖。

`unixSecondsFromUtc(year, month, day, hour, minute, second)` 返回 `UnixSecondsResult`。成功变体携带 `seconds: usize`。错误变体使用稳定代码：1 为 1970 年以前，2 为非法月份，3 为非法日期，4 为非法时分秒，5 为超出 `usize` 秒范围。多个字段同时非法时按 `1 > 5 > 2 > 3 > 4` 选择代码。`utcIso(date)` 输出 `YYYY-MM-DDTHH:mm:ssZ`，`formatUtc(date)` 输出 `YYYY-MM-DD HH:mm:ss UTC`。年份短于四位时补零。ISO 在 9999 年以后使用带 `+` 的扩展年份，可读格式保留完整十进制值但不带符号。格式化函数信任调用方提供的 `DateTime` 字段，不对手工构造的非法记录再次校验。

验收覆盖 Unix 纪元、Y2K、2000 年闰日前后、2100 年非闰世纪、2038 年时间戳、10^18 秒宽年份、`usize` 最大秒和毫秒、正向与反向换算、非法年份/月份/日期/时间码及组合错误优先级、最大时间戳后一秒、毫秒截断与跨日进位、宿主墙钟范围、单调时钟量级和不减性、至少 5 ms 的睡眠及 `time.`、`os.`、`std.` 命名空间边界。ISO 和可读文本使用精确输出比较。链接的 C 验收程序还分别注入纪元前墙钟和周期 `SIGALRM`，确认 `unixMillis` 溢出 trap，以及 `sleepMillis` 在多次 `EINTR` 后按剩余时间睡满 100 ms。时间包装动态库的未定义符号检查覆盖墙钟、单调时钟、正向换算和反向换算，确认没有 `malloc`、`calloc`、`realloc` 或 `free`。内置 `time` 调用闭包裁剪保证未调用 `utcIso`/`formatUtc` 时不引入字符串运行库。当前原生绑定范围为 macOS arm64，其余 `clock_gettime` 或 `nanosleep` 错误触发 `abort`。

无分配符号检查使用完整的包内标准库，以 `-O0` 分别构建整程序和分模块动态库。格式化、时钟和日期换算都使用同一套资源。 [集成快照复现](../docs/status.md#当前自举包和复现)

## 文件系统模块 `fs`

`stdlib/fs.xts` 提供同步文件 I/O 和目录操作。

```sh
python3 bootstrap/verify_io.py --bundle target/self-host/work-3-v59-ok-if-r2-candidate \
  --reference target/debug/xtsc
```

`verify_io.py` 在 stage2、stage3 和提供 `--reference` 时的 Rust 参考编译器上运行同一套文件 API 验收。覆盖调用方缓冲读取、精确容量、短目标截断、空文件、二进制往返、9,001 字节跨块读取、空路径与嵌入 NUL、1,024 字节拒绝边界（最大可接受 1,023 字节）、权限和路径错误、只读切片拒绝写入、`umask=0` 下的新文件权限、既有权限保留、原子覆盖、有效与悬空符号链接替换、目标为目录的符号链接拒绝、FIFO 不得阻塞、空间不足回滚、临时文件清理、8,000,000 字节信号重试和双 writer 并发可见性。写入在 `fflush` 后恢复完整权限位，再执行最终 `fsync`。当前实现只验收 macOS arm64 普通文件。

## 目录与文件系统变更 API

```sh
python3 bootstrap/verify_fs.py --bundle target/self-host/work-3-v59-ok-if-r2-candidate \
  --reference target/debug/xtsc
```

`verify_fs.py` 在 stage2、stage3 和提供 `--reference` 时的 Rust 参考编译器上运行同一套目录 API 验收。覆盖空目录、多条目、中文名、含换行名称、完整条目或截断、零容量、`.`/`..` 跳过、非目录、缺目录、权限拒绝、重复建目录、删普通文件、删符号链接、删非空目录、重命名覆盖、同路径重命名、路径边界和 300 次资源循环。目录枚举只读取 Darwin arm64 的 `dirent` 名称长度与名称偏移，目标缓冲区由调用方提供；结果不排序，条目之间使用单个 `0x00` 分隔。当前只承诺 macOS arm64。

## 标准库进程执行

```sh
python3 bootstrap/verify_process.py --bundle target/self-host/work-3-v59-ok-if-r2-candidate \
  --reference target/debug/xtsc
```

`verify_process.py` 在 stage2、stage3 和提供 `--reference` 时的 Rust 参考编译器上运行同一套进程 API 验收。参数使用 NUL 分隔，空段被忽略。门禁覆盖普通退出 0、1、7、42 和 255，`SIGTERM`/`SIGKILL` 的 `128 + signal` 状态，空参数、不存在程序和无执行权限文件，16 参数与 512 字节边界，标准输入、标准错误、环境变量和当前目录继承，精确容量、短容量、零容量、NULL 指针拒绝以及大输出持续排空。C harness 在捕获缓冲区后放置 canary，并在每轮调用前后比较打开 descriptor 数；子进程必须全部被回收。`SIGALRM` 覆盖 `waitpid` 与 `read` 的 `EINTR` 重试。当前实现只承诺 macOS arm64，不提供 shell 展开、超时、进程组、信号转发或独立标准错误捕获。

## TCP 标准模块

```sh
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_ipv6.py \
  --bundle target/self-host/work-1-v49-http-health-candidate
xtsc run examples/net-ipv6-loopback.xts
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_net.py \
  --bundle target/self-host/work-1-v49-http-health-candidate
xtsc run examples/net-loopback.xts
```

IPv6 专项在 `::1` 验证双向收发、EOF、独立的系统 IPv6 对端、分模块缓存和地址错误。`::1%1` 和 `::1%en0` 在创建套接字之前就会拒绝，区域使用数字 `scopeId` 参数。

IPv4 专项使用 `127.0.0.1` 的临时端口，对 stage2 和 stage3 验证默认构建、Release 构建和分模块冷热缓存。覆盖连接拒绝、端口占用、对端重置、EOF、写偏移、失效句柄和裸指针调用诊断。C 调用者分别在 ASan/UBSan 的整程序构建和分模块动态库中验证 `MutSlice<u8>`、同线程回调重入和入口退出后的描述符回收。[接口规格](../docs/spec.md#28-原生-tcp-标准模块)

## 异步 TCP 收发

```sh
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_async_tcp.py \
  --bundle target/self-host/work-1-v49-http-health-candidate
xtsc run examples/net-async-loopback.xts
```

在两个地址族的回环上核对定时器先于数据触发，以独立系统对端验证短读和 EOF，并测试跨模块成对等待、关闭唤醒、分模块冷热缓存和缓冲区诊断。严格 C11 和 ASan/UBSan 覆盖生成的程序，以及发送缓冲区饱和时的定时器恢复。[验收脚本](verify_async_tcp.py) · [写入背压探针](async_tcp_backpressure_probe.c)

## 异步 TCP 服务端

```sh
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_async_server.py \
  --bundle target/self-host/work-1-v49-http-health-candidate
```

专项在 IPv4 和 IPv6 临时回环端口验证两个 worker 的接入上限、空闲客户端读超时以及其他客户端的回包。生成程序以严格 C11 和 ASan/UBSan 复测，并覆盖分模块缓存、循环内 `await`、`break`、`continue` 和 `os.workers` 的实参求值次数。[示例](../examples/net-async-server.xts) · [规格](../docs/spec.md#213-异步-tcp-服务端)

## HTTP/1.1 路由和正文

```sh
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_http_health.py \
  --bundle target/self-host/work-1-v58-async-fetch-r2-candidate
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_http_fetch.py \
  --bundle target/self-host/work-1-v58-async-fetch-r2-candidate
```

专项用 `curl` 和独立系统客户端验证健康检查、中文回复和二进制回显。持久连接专项覆盖顺序复用、一次发送多个请求、空闲关闭、半包超时和连接内请求上限。限制一次底层发送最多七字节时校验完整响应。独立压力副本放大回显缓冲区以填满 TCP 发送窗口，确认真实写阻塞时仍能服务健康请求，满载排队的连接可在写超时后获得空出的 worker。两种构建均使用严格 C11、ASan 和 UBSan。[示例](../examples/http-health-server.xts) · [规格](../docs/spec.md#214-http11-路由和正文)

`verify_http_fetch.py` 在普通和增量 Release 构建中验证两个异步请求与 `os.sleep` 共用事件循环。回环服务会扣留慢请求的后半段正文，直到快速请求完成且定时器触发后收到放行请求。[示例](../examples/http-fetch-async.xts) · [规格](../docs/spec.md#http-服务端与客户端入口)

## UDP 数据报

```sh
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_udp_ipv6.py \
  --bundle target/self-host/work-1-v49-http-health-candidate
xtsc run examples/net-udp-ipv6-loopback.xts
XTSC_CC=/opt/homebrew/opt/llvm/bin/clang python3 -B bootstrap/verify_udp.py \
  --bundle target/self-host/work-1-v49-http-health-candidate
xtsc run examples/net-udp-loopback.xts
```

两代编译器验证回环、独立系统对端、发送者地址、截断后的报文边界、空发送、零容量接收、错误句柄和退出回收。IPv6 专项直接用收到的来源地址向对端回复，并核对跨地址族的调用拒绝。两个专项还覆盖 C 切片与分模块缓存。[接口规格](../docs/spec.md#210-原生-udp-数据报)

## 原生异步函数与事件循环

```sh
xtsc run examples/async-functions.xts
python3 bootstrap/verify_async.py --bundle target/self-host/work-1-v49-http-health-candidate
python3 bootstrap/verify_async_loop.py
python3 bootstrap/verify_async_loop.py --sanitize
```

原生专项使用两个自举阶段运行异步入口与辅助函数，验证跨模块结果、实参求值顺序、跨挂起点的局部值、一万层等待链、进程退出状态、增量缓存和不支持的产物模式。

验证脚本用 C11 编译运行时与手写的协程状态机。测试覆盖真实单调时间、零时长恢复顺序、队列重投递、取消与重用、拒绝递归运行、销毁后解除关联，以及三轮每轮一万个同时挂起的定时器。第二个用例固定时钟，验证截止时间相同的顺序，以及时钟、分配、等待错误和 `EINTR` 重试。输出的帧大小来自 `sizeof`，统计范围是帧本体。 [原生异步 ADR](../docs/adr/0006-native-async-runtime.md)

### M:N 调度原型

```sh
python3 -B examples/task-scheduler/run.py
python3 -B bootstrap/verify_task_scheduler.py
python3 -B bootstrap/verify_task_scheduler.py --sanitize
```

C 调度器用共享就绪队列和单调定时器调度显式任务帧。示例通过 C ABI 调用 XTS 计算函数，可以比较 1 个和 4 个工作线程的结果，并观察实际换线程次数。专项独立核对任务恢复的线程身份、并行进度和帧状态。语言级任务创建、结果等待和资源上下文集成由后续阶段接入。[可运行示例](../examples/task-scheduler/README.md) · [异步与调度 ADR](../docs/adr/0006-native-async-runtime.md)

## XTS interface 结构化组合与继承

用下列命令验收当前自举包的 stage2 与 stage3。 [验收记录](../work/work-1.md#静态接口集成)

```sh
python3 bootstrap/verify_interface.py --bundle target/self-host/work-1-v37-map-inline-key-r2-candidate
```

验收覆盖单基和多基继承、基列表从左到右 DFS 的规范布局、钻石继承字段去重、派生字段追加、非接口基、直接重复基、成员冲突、继承环和 128 条 `extends` 边上限；同时覆盖跨模块具名导入、记录的结构兼容、接口方法签名检查、字段布局投影、字段重排时来源只求值一次、普通与 volatile 指针写入，以及公开 C ABI 边界。继承后的方法只作为静态见证，不生成 vtable，也不能从接口值动态调用。依赖模块的隐藏接口签名可在源码模块间链接，根模块公开接口签名时报错。当前包还覆盖派先生成的 10,000 层继承链、字段级 `readonly` 的字面量初始化与非法写入，以及跨模块记录、判别联合和接口布局。 [work-3 验收记录](../work/work-3.md) · [work-12 验收记录](../work/work-12.md)

## 内置 std 函数裁剪

两套 C 后端从用户模块和保留的标准库调用计算传递依赖，在代码生成时滤掉其余内置 `std` 函数。全部函数体继续经过类型检查。XTS 分模块构建保留原有模块边界，用户模块的原生符号、头文件和声明输出继续参与验收。

使用同一完整标准库和只导出 `utcFromUnixSeconds` 所得日期字段的动态库，对照源码仅改动 XTS 的 `compiler/codegen.xts`。macOS arm64、Homebrew Clang 22.1.6 下，`--release` 整程序由 50,216 降至 33,528 字节，`--release --incremental` 由 54,888 降至 33,640 字节。裁剪后四种组合的产物均无 `_malloc`、`_calloc`、`_realloc` 或 `_free` 引用。 [体积和源码身份](../target/self-host/work-1-std-pruning-size.json)

用上述同源码对照包在系统 Clang 下交错执行 52 模块的 `-O0` 增量构建，每版每场景各 21 次。表中为 p50 / p95，单位为毫秒。

| 场景 | 裁剪前 | 裁剪后 |
| --- | ---: | ---: |
| 无改动构建 | 273.8 / 393.6 | 287.4 / 520.7 |
| 私有函数体编辑 | 394.2 / 451.3 | 355.8 / 451.7 |
| 公开记录布局编辑 | 378.7 / 595.5 | 372.4 / 582.4 |

产物、运行输出和模块重编数均通过对照。无改动 p95 在本轮上升，私有编辑 p50 下降而 p95 基本持平，公开布局的 p50 和 p95 均下降。 [完整计时样本](../target/self-host/work-1-std-pruning-ab.json)

```sh
env PATH=/opt/homebrew/Cellar/llvm/22.1.6/bin:/usr/bin:/bin:/usr/sbin:/sbin \
  python3 bootstrap/benchmark.py --bundle target/self-host/work-1-prune-std \
  --compare-bundle target/self-host/work-1-unpruned-std-comparison \
  --incremental --profile debug --cc /usr/bin/clang --samples 21 \
  --output target/self-host/work-1-std-pruning-ab.json
```

## XTS 生成 C11 可执行程序

```sh
./target/release/xtsc compiler/codegen.xts --release --no-cache -o /tmp/xts-emit-c
/tmp/xts-emit-c examples/codegen.xts > /tmp/xts-generated.c &&
  clang -std=c11 -O2 -fno-fast-math -ffp-contract=off /tmp/xts-generated.c -lm -o /tmp/xts-generated &&
  /tmp/xts-generated
```

示例通过 `Slice<u32>` 调用另一个模块中的 `sum`，可执行文件退出码为 42。Rust seed 构建 `xts-emit-c`，然后由 XTS 写出应用程序的 C 源码。`xts-emit-c` 成功时向 stdout 写 C，失败时返回非零状态并输出诊断。后端检查通过后才开始输出 C。

后端使用带类型标注的 AST、字段和变体标识、局部声明及已选函数。当前覆盖标量、固定数组、只读切片、跨模块调用与重载、分支和循环。记录与判别联合按依赖顺序生成布局，支持值复制、载荷收窄和标签读取。记录字段、实参和数组元素按源码顺序求值。

自举后端还支持 `Ptr<T>` 取地址、转换、读写、volatile 和带溢出检查的偏移，支持 `argument`、`argumentCount`、`sizeOf` 和 UTF-16 字符串字面量。原生声明支持标量和标量指针签名，可通过 `from` 指定 C 符号。导入 `std` 的程序复用 Rust seed 的 C 输出运行库，链接时给 Clang 加 `-I src`。

macOS arm64 上可由 Rust seed 构建 stage1，随后用生成器和 Clang 两次自编。独立入口 `xts-emit-c` 通过 stdout 输出 C。集成构建和运行使用下面的 XTS 驱动。

```sh
python3 bootstrap/verify_codegen.py
python3 bootstrap/verify_codegen.py --sanitize
python3 bootstrap/verify_codegen.py --self-host
python3 bootstrap/verify_codegen.py --self-host --sanitize
```

验收脚本比较两版后端生成程序的退出状态、输出和预期 trap，并检查目录迁移前后 C 输出逐字节一致。`--self-host` 比较 stage2 与 stage3 的 C 和可执行文件，再用 stage3 跑差分语料。sanitizer 模式同时检查 XTS 生成器与其产出的可执行文件。

XTS 后端支持字符串 `+`、模板插值和基本类型的 `.toString()`，沿用现有格式化规则和 UTF-16 `.length`。同一拼接表达式中的连续字符串片段一起分配，插值表达式仍按源码顺序各求值一次。动态字符串由最外层原生入口的线程本地 arena 持有，入口返回时释放。

固定布局记录以对象字面量初始化，用普通导出函数封装行为。引导时跨阶段运行嵌套记录的组合示例，检查原值与更新后的字段。

## XTS 驱动构建原生产物

```sh
./target/release/xtsc compiler/driver.xts --release --no-cache -o /tmp/xtsc-stage1
/tmp/xtsc-stage1 compiler/driver.xts --release --no-cache -o /tmp/xtsc-stage2
/tmp/xtsc-stage2 examples/codegen.xts -o /tmp/xts-sum --release
/tmp/xtsc-stage2 run examples/codegen.xts
/tmp/xtsc-stage2 --check --json compiler/driver.xts
/tmp/xtsc-stage2 examples/api.xts -c --release -o /tmp/xts-api.o
/tmp/xtsc-stage2 examples/api.xts --emit=dylib --release -o /tmp/xts-api.dylib
/tmp/xtsc-stage2 examples/api.xts --emit=decl -o /tmp/xts-api.d.xts
```

驱动原生调用 Clang，支持可执行文件、`-c`、`--emit=dylib|c|header|decl`、`--check --json` 与 `run`。可执行文件和动态库可重复指定 `--link <path>`。普通构建默认在入口源码旁写产物，`-o` 可指定已有目录中的路径。`run` 通过 `--` 接收程序参数，并返回程序的退出状态。Clang 路径由 `--cc`、`XTSC_CC` 或 `clang` 选择。构建包优先选用包内资源，独立二进制从当前工作目录取 `stdlib/std.xts` 与 `src`。所有安装方式都可通过 `--std` 和 `--runtime-dir` 指定资源。

`clang` 解析到 macOS 系统 `/usr/bin/clang` 时，驱动通过 `xcrun` 选定实际 Clang。每次构建从管道读取一次 SDK 环境，后续的探测、预处理和编译共享这份内存快照。采集失败时由 `xcrun` 逐次启动 Clang。系统默认命令支持整程序目标文件缓存和分模块缓存。

`--cache-dir target/xtsc-cache` 或 `XTSC_CACHE_DIR` 为 XTS 驱动启用 C/ABI 和目标文件缓存。`--verbose` 将命中状态写到 stderr，`--no-cache` 优先于缓存目录配置。

- C/ABI 命中后复用生成的 C 和头文件或声明，跳过绑定、类型检查及代码生成。加载器仍读取、解析源码并构建模块图。
- 目标文件缓存使用 Clang 的预处理结果和工具链身份查找 `.o`，命中后跳过 Clang 代码生成。每次仍预处理，以纳入实际使用的系统头文件、运行库和宏展开。整程序构建生成可执行文件或动态库时每次重新链接，读取当前的 `--link` 输入。

已验证 Homebrew Clang 22.1.6 和 Apple CLT Clang 21.0.0 的直接可执行文件。可通过 `--cc` 指定完整路径。自定义脚本和无法确认身份的工具链走普通 Clang 构建路径。缓存目录应由当前用户控制，条目原子写入并校验键与 SHA-256。自举验收显式绕过缓存。

可执行文件、`run` 和动态库也可以显式使用逐模块构建。

```sh
target/self-host/next/stage2/xtsc examples/main.xts --incremental \
  --cache-dir target/xtsc-module-cache --verbose -o /tmp/xts-example
```

`--incremental` 生成一份共享 C 运行库和每个 XTS 模块的实现段。每段带上本模块声明、已选的跨模块函数原型和用到的传递类型布局。Clang 对整个输入预处理一次，再把结果拆成独立翻译单元。目标文件以共享运行库、模块段、编译器与工具链身份为键。验收用例有四个模块。私有函数体或未被使用的公开签名变化时，三个对象命中，一个重编。被引用的布局或函数签名变化时，两个对象命中，定义方和调用方重编。

每次构建加载源码并解析导入。分模块 C/ABI 缓存核对完整源码图、编译器身份和缓存内容，命中时跳过绑定、类型检查和 C 生成。每个入口、产物类别和头文件模式各保留一份快照，写入以原子替换发布。源码改动后重新生成 C，目标文件按实际依赖失效。

目标文件未命中时最多同时启动四个 Clang 编译。Windows v116.2 起，满足[完整输入校验](#windows-v1162)的 EXE 可以跳过最终链接，其余构建链接本次取到的对象。改变共享运行库需求或导入顺序可能影响其他模块。带 `--no-cache` 时重新编译全部独立单元，供对照验证。无法确认工具链身份或无法拆分预处理结果时回退到整程序构建。

在支持文件扩展属性的文件系统上，模块缓存直接保存 Mach-O 对象，SHA-256 随同一文件原子发布。命中时驱动校验缓存键和对象字节，链接器通过继承的文件描述符读取同一文件，可省去复制到暂存目录。文件描述符预算不足或链接器拒绝该输入形式时，驱动使用常规路径链接。文件系统无法写入扩展属性时，使用原有的带校验容器及暂存复制。`--link` 提供的额外文件每次照常读取。

分模块构建以同一次 Clang `-###` 探测取得编译选项和 Darwin 链接参数。识别出一个编译作业和一个 Mach-O `ld` 作业时直接启动链接器，按模块顺序替换探测用的对象，再写入本次暂存产物。该路径按 argv 传参，保留 SDK、部署目标、动态库安装名和额外链接输入。`--link` 传入 C 源等需要额外作业的情况仍走 Clang 驱动。`--verbose` 会显示无法识别计划或直接链接失败时的回退。

工具链探测与 C 生成并行。缓存未命中时，先启动 Clang 预处理，再写入 C/ABI 快照和读取链接计划。预处理结果在内存中归一化临时路径并按模块拆分，缓存键和未命中模块的编译继续使用同一批归一化字节。每次构建读取当前的系统头和运行库。驱动回归覆盖自定义运行库、`CPATH` 头文件改动、外部 LLVM bitcode 链接，以及包含引号、反斜杠及非 ASCII 字符的输出目录。

`xtsc --complete <byte-offset> --json <input.xts>` 从 stdin 读取编辑器缓冲区，以入口路径为上下文解析命名空间导入。补全读取目标模块的导出函数签名，按名称排序并保留重载的声明顺序。类型位置和只导出类型的模块会显示导出类型、类和接口及其泛型参数。两代编译器的输出由 VS Code 协议测试和 Rust seed 差分验证。

含 C ABI 导出的构建同时生成 `.h`。驱动在私有目录暂存产物，以输出目录锁串行发布，主产物发布失败时恢复旧头。`--emit=header` 可单独输出 C 头。`--emit=decl` 生成可导入的 `.d.xts`，显式输出路径也须使用 `.xts`。声明文件合并已加载模块的导出，同名记录或无法合并的重载会给出诊断。`.dylib` 的安装名使用 `@rpath/<文件名>`。

```sh
python3 bootstrap/verify_driver.py
python3 bootstrap/verify_driver.py --sanitize
python3 bootstrap/verify_abi.py
```

`verify_driver.py` 从 Rust seed 建立 stage1，由 XTS 驱动构建 stage2 和 stage3，逐字节比较两代的 C、可执行文件和自检 JSON。它还检查运行参数、Clang 错误、输出写入失败、并发发布和临时文件清理。`--sanitize` 使用 ASan/UBSan 验证 stage1 驱动。`verify_abi.py` 验证 C 直接链接和 `dlopen`、XTS 导入声明后链接、切片和字符串边界检查、冲突诊断及发布回滚，并比较两代生成的 `.o`、`.dylib`、`.h` 和 `.d.xts`。两套脚本均可用 `--bundle` 直接验收已构建的 stage2/stage3。正式切换仍需完成全量语言语料、缓存、性能和发布验收。

## 基准和检查

```sh
python3 bootstrap/benchmark.py --seed seed-v0 --samples 21
python3 bootstrap/benchmark.py --bundle target/self-host/next --samples 21
python3 bootstrap/benchmark.py --bundle target/self-host/next --incremental --samples 21
python3 -m unittest discover -s bootstrap -p 'test_*.py'
cargo test --test records
```

基准输出在 `results/baseline.json`。Rust 完整和增量重建、10k/100k 行冷检查及完整构建、单文件无缓存与热缓存分别记录原始样本、p50、p95、最大值和产物大小。生成语料使用显式 `.xts` 导入，单文件样例取自被测 seed 的源码归档。报告保存脚本和源码摘要。Rust 增量样本修改隔离源码副本中的词法器文件。

`--bundle` 使用构建包内的 stage2 和标准库，默认将结果写到 `target/self-host/native-benchmark.json`。它分别记录 10k 行、100k 行和编译器自身的 JSON 检查、无缓存构建、冷缓存填充与热缓存命中。构建时间包含启动进程、Clang、链接和产物发布。每次缓存样本均验证两级缓存状态和可执行文件字节。冷缓存指本次的缓存目录为空，操作系统仍可复用文件页。

加 `--incremental` 时记录 10k 行项目使用 `-O0` 和 `--release` 的分模块构建，默认输出 `target/self-host/module-benchmark.json`。每次私有函数体编辑要求命中 51 个模块对象并重新编译 1 个。每次公开记录布局编辑要求命中 50 个对象并重新编译定义方和入口。两组样本都核对可执行文件的运行结果，最后分别与相同源码的干净构建比较字节。Apple 链接器在 `-O0` 下可生成不同 UUID，此时只忽略 UUID 和代码签名载荷，并校验两个原始签名。可用基准脚本的 `--cc` 在验证编译器包之后改用另一套 Clang 来构建测试项目。

`--profile debug` 或 `--profile release` 只测一种优化级别。加 `--compare-bundle <基线包>` 时先校验两份构建包，再交替更换两版的采样顺序。两版编译同一份测试项目，分别使用各自包内的标准库、运行库和独立的构建缓存。报告包含两份构建包的摘要和逐次样本。

完整 `xtsc` 发布能力与日常 Rust 构建依赖的移除按 ADR 后续阶段验收。

### 动态对象与静态类型基准

```sh
python3 -B bootstrap/bench_v_object.py \
  --bundle target/self-host/work-18-v68-v-object-r2-candidate \
  --compare-bundle target/self-host/work-18-v66-candidate \
  --cross-module \
  --output target/self-host/work-18-v68-v-object-r2-benchmark.json
```

使用 Release 配置分别构建静态记录、静态引用类和 `v_object` 的三字段程序。默认测量 800 万次现有对象读写和 20 万次局部构造后读取。加 `--cross-module` 时，另测将同样的对象传给导入函数后读写，保留动态查键成本。加 `--compare-bundle` 时，两个版本轮流使用同一语料采样。每个变体默认测七次并核对校验和。报告记录循环计时中位数、进程峰值 RSS、`strip -x` 体积及一次冷构建时间。加 `--incremental` 时核对确实编译了分模块对象。可证明不逃逸的动态局部对象可以替换为局部字段，其他同步对象由入口分配区持有。异步入口 GC 通过独立专项验收。[基准脚本](bench_v_object.py) · [回收专项](verify_v_object.py)

## 2026-11-26 基线

macOS 27.2.1 arm64，Rust 1.97.1，Homebrew Clang 22.1.6。每项保存 21 个原始样本。项目语料为 50 个模块的合成整数运算，实际包含 10,103 和 100,103 行。Clang 能常量折叠该输入。当时的生成脚本使用 `.tsr` 文件名和无后缀导入。

| 工作负载 | p50 | p95 |
| --- | --- | --- |
| Rust seed 完整 release 重建 | 6175.92 ms | 6498.44 ms |
| Rust seed 增量 release 重建 | 6108.63 ms | 6476.98 ms |
| 10k 行检查 | 35.33 ms | 54.85 ms |
| 10k 行完整构建 | 477.47 ms | 511.94 ms |
| 100k 行检查 | 146.39 ms | 165.74 ms |
| 100k 行完整构建 | 2710.61 ms | 2841.77 ms |
| 单文件无缓存构建 | 214.90 ms | 240.24 ms |
| 单文件热缓存命中 | 47.07 ms | 61.10 ms |

热缓存测量在子进程中清除 `LIBRARY_PATH`、`COMPILER_PATH`、`CCC_OVERRIDE_OPTIONS`，每个样本要求编译器明确报告缓存命中。项目构建样本在计时后运行产物并核对输出。原生词法器通过常规 `xtsc --release --no-cache` 入口构建，当前可执行文件为 36,552 字节。

原始数据和各工作负载的生成脚本摘要保存在 [baseline.json](results/baseline.json)。

## 2026-11-27 XTS 原生构建基准

macOS 27.2.1 arm64，Homebrew Clang 22.1.6，由验证构建包的 stage2 执行。每项 21 个样本。表中为 p50 / p95，单位为毫秒。完整构建使用 `--release` 并包含链接。

| 工作负载 | JSON 检查 | 无缓存构建 | 冷缓存填充 | 热缓存命中 |
| --- | ---: | ---: | ---: | ---: |
| 10,104 行合成项目 | 25.7 / 29.8 | 508.4 / 551.7 | 806.3 / 842.4 | 334.9 / 359.6 |
| 100,104 行合成项目 | 142.6 / 149.4 | 5446.6 / 5691.6 | 5955.4 / 6269.8 | 668.0 / 688.3 |
| 编译器自身，9,055 行 | 69.7 / 73.4 | 2890.2 / 2956.7 | 3236.7 / 3296.4 | 369.5 / 414.1 |

整数运算按运算符生成辅助函数，保留溢出和除零检查。在约 10 万行语料的一次 Clang 单段对照中，仅将 `u32` 加法拆出独立辅助函数，`-O2` 目标文件生成从 17.9 秒降至 4.3 秒。上表记录最终实现的完整构建，包含其余阶段。

10k 整程序热缓存的 p95 为 359.6 ms，高于 ADR 的 100 ms 目标。热缓存样本重复构建同一份源码。

### 逐模块缓存初版

10,105 行应用包含 50 个业务模块、入口和标准库，共生成 52 个目标文件。每种配置测量 21 次无改动和 21 次私有函数体编辑，均包含完整前端、预处理、链接和发布。编辑样本全部命中 51 个对象，只编译变更模块。表中为 p50 / p95，单位为毫秒。冷构建各取一次样本。

| 工具链 | 优化 | 冷构建 | 无改动 | 私有函数体编辑 |
| --- | --- | ---: | ---: | ---: |
| Homebrew Clang 22.1.6 | `-O0` | 1767.1 | 424.8 / 526.4 | 427.7 / 475.0 |
| Homebrew Clang 22.1.6 | `-O2` | 1589.7 | 393.8 / 457.1 | 419.7 / 449.7 |
| Apple CLT Clang 21.0.0 | `-O0` | 1201.3 | 276.5 / 325.2 | 315.1 / 418.1 |
| Apple CLT Clang 21.0.0 | `-O2` | 1073.7 | 268.2 / 310.5 | 257.4 / 285.5 |

单模块编辑的 300 ms 目标在本机 Apple Clang 的 `-O2` 样本中达到。默认 `-O0` 和 Homebrew Clang 的样本仍高于目标。两套工具链的无改动构建也仍高于 100 ms 目标。

### 按接口依赖复用模块

同一机器和工具链，使用按需生成签名与布局的新 stage2。私有函数体场景仍为 10,105 行。公开布局场景为 10,106 行，交替改变跨模块返回的记录字段大小和对齐。每个配置各测 21 次无改动、私有编辑和公开布局编辑，包含完整前端、预处理、链接和发布。每次私有编辑命中 51 个对象并重编 1 个。每次公开布局编辑命中 50 个对象并重编 2 个。表中为 p50 / p95，单位为毫秒。冷构建各取一次样本。

| 工具链 | 优化 | 冷构建 | 无改动 | 私有函数体编辑 | 公开布局编辑 |
| --- | --- | ---: | ---: | ---: | ---: |
| Homebrew Clang 22.1.6 | `-O0` | 1740.2 | 440.9 / 520.5 | 441.4 / 495.8 | 488.3 / 558.1 |
| Homebrew Clang 22.1.6 | `-O2` | 1524.2 | 392.2 / 449.6 | 421.1 / 461.0 | 466.5 / 498.8 |
| Apple CLT Clang 21.0.0 | `-O0` | 1123.2 | 285.8 / 322.7 | 302.5 / 357.6 | 354.1 / 448.0 |
| Apple CLT Clang 21.0.0 | `-O2` | 935.6 | 273.4 / 301.3 | 255.4 / 293.9 | 306.8 / 345.5 |

默认 `-O0` 的私有编辑 p95 仍高于 300 ms。两组编辑与干净构建的产物一致。Apple Clang 的 `-O0` 样本只在 Mach-O UUID 和代码签名载荷不同，两个原始签名均通过校验。本轮原始样本在 `target/self-host/interface-benchmark.json` 与 `target/self-host/interface-benchmark-clt.json`。

### 直接链接缓存对象

使用相同的万行项目、52 个模块、两套工具链和每种配置 21 个样本。无改动的样本全命中，私有编辑和公开布局编辑分别重编 1 个和 2 个模块。表中为 p50 / p95，单位为毫秒。冷构建各取一次样本。

| 工具链 | 优化 | 冷构建 | 无改动 | 私有函数体编辑 | 公开布局编辑 |
| --- | --- | ---: | ---: | ---: | ---: |
| Homebrew Clang 22.1.6 | `-O0` | 1721.9 | 352.2 / 408.1 | 422.2 / 435.3 | 455.7 / 491.3 |
| Homebrew Clang 22.1.6 | `-O2` | 1480.2 | 352.2 / 368.9 | 403.5 / 434.1 | 436.6 / 459.8 |
| Apple CLT Clang 21.0.0 | `-O0` | 1167.4 | 243.3 / 273.8 | 266.6 / 292.5 | 306.1 / 335.1 |
| Apple CLT Clang 21.0.0 | `-O2` | 930.5 | 227.1 / 241.8 | 248.7 / 268.4 | 278.9 / 312.2 |

Apple CLT Clang 的默认 `-O0` 私有编辑达到 300 ms 目标。无改动构建尚未达到 100 ms 目标。两组编辑都与干净构建通过产物对照，Apple CLT Clang 的 `-O0` 仅有已知的 UUID 和签名载荷差异。原始样本在 `target/self-host/inherited-objects-benchmark.json` 与 `target/self-host/inherited-objects-benchmark-clt.json`。

### 直接运行 Clang 选出的链接器

沿用相同的 52 模块语料和每种配置 21 个样本。新驱动在探测时获取链接命令，随后直接启动 `ld`。每组仍包含预处理和实际链接。表中为 p50 / p95，单位为毫秒。冷构建各取一次样本。

| 工具链 | 优化 | 冷构建 | 无改动 | 私有函数体编辑 | 公开布局编辑 |
| --- | --- | ---: | ---: | ---: | ---: |
| Homebrew Clang 22.1.6 | `-O0` | 1734.7 | 301.1 / 352.2 | 393.4 / 467.2 | 433.7 / 457.6 |
| Homebrew Clang 22.1.6 | `-O2` | 1464.7 | 282.3 / 307.2 | 372.4 / 422.7 | 420.2 / 444.7 |
| Apple CLT Clang 21.0.0 | `-O0` | 1151.5 | 213.8 / 268.4 | 252.4 / 286.2 | 298.3 / 336.7 |
| Apple CLT Clang 21.0.0 | `-O2` | 957.9 | 211.0 / 251.8 | 236.7 / 252.4 | 298.9 / 337.6 |

Homebrew Clang `-O0` 的无改动 p95 从 408.1 ms 降到 352.2 ms，私有编辑的中位数下降 28.8 ms，p95 上升 31.9 ms。Apple CLT Clang `-O0` 的私有编辑 p95 为 286.2 ms。两种工具链的无改动构建仍高于 100 ms 目标。两组编辑通过与干净构建的产物对照。原始样本在 `target/self-host/planned-link-benchmark.json` 与 `target/self-host/planned-link-benchmark-clt.json`。

### 并行探测与内存归一化

沿用上表的机器、52 模块语料、工具链和采样次数。每次仍包含前端、Clang 预处理、链接和发布。表中为 p50 / p95，单位为毫秒。冷构建各取一次样本。

| 工具链 | 优化 | 冷构建 | 无改动 | 私有函数体编辑 | 公开布局编辑 |
| --- | --- | ---: | ---: | ---: | ---: |
| Homebrew Clang 22.1.6 | `-O0` | 1695.9 | 267.7 / 304.4 | 363.8 / 402.6 | 398.8 / 448.5 |
| Homebrew Clang 22.1.6 | `-O2` | 1355.2 | 273.8 / 333.3 | 353.4 / 385.6 | 381.6 / 440.4 |
| Apple CLT Clang 21.0.0 | `-O0` | 1106.8 | 207.2 / 233.5 | 230.5 / 256.9 | 279.8 / 311.7 |
| Apple CLT Clang 21.0.0 | `-O2` | 874.6 | 196.4 / 234.2 | 219.8 / 249.6 | 275.5 / 303.1 |

默认 `-O0` 的无改动和两类编辑的 p95 都下降。Homebrew `-O2` 无改动的 p95 在全量基准中从 307.2 ms 升到 333.3 ms。在万行无改动场景交错运行两版 stage2，各取 21 次热样本，p95 从 289.8 ms 降到 258.7 ms。两类编辑的产物与干净构建一致，Apple `-O0` 仍仅有 Mach-O UUID 和签名载荷差异。无改动构建仍高于 100 ms 目标。

本轮原始样本位于 `target/self-host/memory-snapshot-benchmark.json`、`target/self-host/memory-snapshot-benchmark-clt.json` 和 `target/self-host/memory-snapshot-homebrew-release-ab.json`。

### 分模块 C/ABI 快照与分块读取

沿用相同机器、工具链和 52 模块语料。每种配置测量 21 次，表中为 p50 / p95，单位为毫秒。冷构建各取一次样本。构建报告同时验证 C/ABI 和模块对象的命中情况，并与干净构建对照产物。

| 工具链 | 优化 | 冷构建 | 无改动 | 私有函数体编辑 | 公开布局编辑 |
| --- | --- | ---: | ---: | ---: | ---: |
| Homebrew Clang 22.1.6 | `-O0` | 1711.4 | 256.5 / 293.0 | 372.5 / 407.3 | 434.3 / 459.7 |
| Homebrew Clang 22.1.6 | `-O2` | 1509.5 | 254.9 / 272.8 | 362.1 / 387.7 | 420.5 / 466.5 |
| Apple CLT Clang 21.0.0 | `-O0` | 1306.7 | 185.1 / 246.7 | 252.9 / 294.1 | 316.8 / 357.0 |
| Apple CLT Clang 21.0.0 | `-O2` | 1034.6 | 181.0 / 227.9 | 244.9 / 262.5 | 314.0 / 356.8 |

两套工具链无改动构建的中位数下降，Apple `-O0` 的无改动 p95 和两套工具链的编辑 p95 在这轮较高。另用 Homebrew `-O0` 交错运行两版，每版各 21 次。无改动构建 p50 / p95 从 238.7 / 259.4 ms 降到 223.3 / 253.3 ms。公开布局编辑从 377.3 / 418.4 ms 降到 375.4 / 400.4 ms。无改动仍高于 100 ms 目标。

独立的前端对照每次启动新进程并执行 `--check --json`，两版每个样本的输出一致。10k 行 p50 / p95 从 23.7 / 26.1 ms 降到 19.7 / 22.0 ms。100k 行从 139.9 / 146.9 ms 降到 101.3 / 109.0 ms。

本轮原始样本位于 `target/self-host/split-emission-benchmark.json`、`target/self-host/split-emission-benchmark-clt.json` 和 `target/self-host/split-emission-ab.json`。

### 预处理与缓存发布并行

沿用相同的 52 模块、约万行语料。旧版和新版交错构建，每种模式每版各取 21 次样本。每次私有编辑命中 51 个模块对象，重编 1 个。表中为 p50 / p95，单位为毫秒。

| 工具链 | 场景 | 上一版 | 本轮 |
| --- | --- | ---: | ---: |
| Homebrew Clang `-O0` | 无改动 | 232.1 / 255.6 | 228.0 / 254.2 |
| Homebrew Clang `-O0` | 私有函数体编辑 | 371.2 / 402.0 | 358.3 / 400.8 |
| Apple CLT Clang `-O0` | 无改动 | 171.1 / 198.6 | 165.7 / 227.6 |
| Apple CLT Clang `-O0` | 私有函数体编辑 | 253.4 / 291.5 | 232.0 / 262.8 |

两种工具链的私有编辑中位数下降，无改动构建仍高于 100 ms 目标。两类产物均通过干净构建对照，Apple `-O0` 只允许 UUID 和签名载荷差异并验证签名。原始样本位于 `target/self-host/overlap-cache-ab.json`。

隔离测试使用 52 个普通 Mach-O 对象和 Homebrew Clang 生成的链接参数。原计划经过 `/usr/bin/ld` 时中位数为 69.2 ms，改为执行 `xcrun --find ld` 返回的实际链接器后为 59.2 ms，随后去掉 `-lto_library`、由链接器选择插件时为 33.0 ms。三种实验产物字节一致。正式构建使用 Clang 选定的参数和插件，驱动测试另外链接真实的外部 LLVM bitcode。

这一轮的 `/usr/bin/clang` 转发器会回退到整程序路径。上表的 Apple 增量样本用 `--cc` 指定 CLT 中的实际 Clang，并通过 `SDKROOT` 指定同一个 macOS SDK。

### 系统默认 Clang 增量构建

相同机器和 10,105 行、52 模块语料。仅用系统 PATH 选择 `/usr/bin/clang`，两版交错运行，每种模式每版各 21 次。参数为 `-O0 --incremental`，包含预处理、链接和发布。表中为 p50 / p95，单位为毫秒。

| 场景 | 上一版 | 本轮 |
| --- | ---: | ---: |
| 无改动 | 1001.7 / 1029.1 | 185.2 / 243.0 |
| 私有函数体编辑 | 1048.8 / 1069.4 | 309.4 / 341.1 |

上一版通过整程序回退完成构建。本轮无改动全命中，私有编辑只重编 1 个模块。冷构建各测一次，从 1272.1 ms 变为 1317.8 ms。增量与干净分模块构建的产物仅在 Mach-O UUID 和签名载荷不同，两份签名均通过校验。原始样本在 `target/self-host/system-clang-ab.json`。

### 系统 Clang 复用 SDK 环境

`xcrun --find clang` 与 SDK 环境采集并行。原生构建复用本次采集的环境。系统 Clang 回归覆盖显式 SDK、部署目标、包含空格的 `CPATH`、包含换行的环境值、依赖头文件修改，以及环境采集失败后的回退。

和 `system-clang` 版交错测量同一个 10,105 行、52 模块项目。系统 PATH 选择 `/usr/bin/clang`，参数为默认 `-O0 --incremental`。每个场景、每版各 21 次，包含预处理、链接和发布。表中为 p50 / p95，单位为毫秒。

| 场景 | system-clang | xcrun-parallel |
| --- | ---: | ---: |
| 无改动 | 191.5 / 220.0 | 189.2 / 215.3 |
| 私有函数体编辑 | 304.6 / 364.0 | 275.3 / 340.9 |

无改动时 52 个模块全部命中，私有编辑只重编 1 个模块。两版产物均与干净分模块构建对照，差异限于 Mach-O UUID 和签名载荷，原始产物的签名均通过校验。无改动 p95 仍高于 100 ms，私有编辑 p95 仍高于 300 ms。原始样本在 `target/self-host/xcrun-parallel-ab.json`。

### 工具链查询与 C 生成并行

`concurrent-discovery` 在读取 C/ABI 缓存或生成 C 之前启动系统 Clang 路径和 SDK 环境查询。开始原生构建前读完查询管道并回收子进程。类型错误回归使用 128 KiB 环境变量验证诊断、旧产物保留和暂存目录清理。 [驱动验收](verify_driver.py)

macOS 27.2.1 arm64，`/usr/bin/clang` 转发至 Apple CLT Clang 21.0.0，SDK build 26B118。按 `-O0 --incremental` 交错构建 52 模块语料，每轮每版每场景各 21 次。表中为 p50 / p95，单位为毫秒。首轮由两版共用候选包的资源目录，其标准库和运行库与基线包摘要一致。复测由两版各自加载包内资源。

| 轮次 | 场景 | xcrun-parallel | concurrent-discovery |
| --- | --- | ---: | ---: |
| 首轮 | 无改动 | 254.4 / 352.1 | 242.6 / 353.3 |
| 首轮 | 私有函数体编辑 | 358.9 / 441.2 | 328.5 / 393.4 |
| 首轮 | 公开记录布局编辑 | 418.4 / 672.3 | 469.0 / 651.5 |
| 复测 | 无改动 | 341.2 / 640.7 | 359.5 / 554.8 |
| 复测 | 私有函数体编辑 | 406.2 / 631.8 | 397.2 / 495.0 |
| 复测 | 公开记录布局编辑 | 402.8 / 597.2 | 404.1 / 516.8 |

私有编辑的 p50 和 p95 在两轮都下降。无改动和公开布局编辑的变化取决于场景和轮次。两轮绝对耗时波动较大，候选两次均高于无改动 p95 100 ms 和私有编辑 p95 300 ms 的目标。

逐次检查的模块重编数为无改动 0、私有编辑 1、公开布局编辑 2。每次编辑产物的输出符合预期。两版、两类编辑的末次产物均通过干净分模块构建对照，差异限于 Mach-O UUID 和签名载荷，两份签名均通过校验。 [首轮数据](../target/self-host/work-1-module-comparison.json) · [复测数据](../target/self-host/work-1-module-comparison-isolated.json)

```sh
env PATH=/opt/homebrew/Cellar/llvm/22.1.6/bin:/usr/bin:/bin:/usr/sbin:/sbin \
  python3 bootstrap/benchmark.py \
  --bundle target/self-host/concurrent-discovery \
  --compare-bundle target/self-host/xcrun-parallel \
  --incremental --profile debug --cc /usr/bin/clang --samples 21 \
  --output target/self-host/work-1-module-comparison-isolated.json
```

### 分模块预处理快照扫描

分模块驱动一次读取 Clang 的预处理文件，同一扫描归一化生成路径并登记模块边界。74 个差分用例逐字节比较归一化快照、模块偏移和回退判定。驱动回归用真实 Clang 验证额外 `#line` 标记引发整程序回退。

macOS arm64、Apple CLT Clang 21.0.0、`-O0`，对 52 模块语料每版每场景交错测量 21 次。独立的分阶段实验在两版驱动的临时副本上，从读预处理文件前计时到模块边界确认后，也各测 21 次热构建。表中为 p50 / p95，单位为毫秒。

| 场景 | work-1-std-math-utc | work-1-snapshot-scan |
| --- | ---: | ---: |
| 归一化与模块边界 | 15.9 / 33.7 | 10.4 / 23.6 |
| 无改动构建 | 237.0 / 377.5 | 217.8 / 404.6 |
| 私有函数体编辑 | 312.0 / 440.7 | 319.0 / 360.8 |
| 公开记录布局编辑 | 338.7 / 493.4 | 337.4 / 578.6 |

扫描阶段中位数下降 34%。整次构建 p95 随场景变化，候选的无改动和私有编辑仍高于 100 ms 和 300 ms 的目标。逐次核对的模块重编数为 0、1、2。编辑产物通过运行输出和干净分模块构建对照。 [整次构建数据](../target/self-host/work-1-snapshot-scan-ab.json) · [分阶段数据](../target/self-host/work-1-snapshot-scan-phase.json)

```sh
env PATH=/opt/homebrew/Cellar/llvm/22.1.6/bin:/usr/bin:/bin:/usr/sbin:/sbin \
  python3 bootstrap/benchmark.py --bundle target/self-host/work-1-snapshot-scan \
  --compare-bundle target/self-host/work-1-std-math-utc --incremental \
  --profile debug --cc /usr/bin/clang --samples 21 \
  --output target/self-host/work-1-snapshot-scan-ab.json
```
### 数值 Map 的默认构建与 Release

每轮新建 50 万张 `Map<string, number>`，每张插入 100 个数字字符串键。原样负载的 v36 默认构建是 Clang `-O0`，五轮中位数为 5259.16 ms。以下七轮交错对照使用已编译的 Release 二进制与 `bun run`，都计入进程启动。读回负载校验每张表的大小和动态查找的值，汇总输出为 125049750000。[原样基准](../target/benchmarks/v37-map-number/baseline.json) · [Release 样本](../target/benchmarks/v37-map-number/release-r2.json) · [复现脚本](../target/benchmarks/v37-map-number/measure.py)

| 负载 | v36 Release | v37 r2 Release | Bun 1.4.4 |
| --- | ---: | ---: | ---: |
| 原样插入 | 777.73 ms | 612.55 ms | 905.28 ms |
| 插入并读回校验 | 912.34 ms | 752.01 ms | 943.56 ms |

单独查询对照使用 4096 个有效键和 4,194,304 次查询，命中率为 50%。14 轮中，四码元短键的进程中位数从 92.70 降到 85.55 ms，十六码元键为 103.13 和 102.64 ms。空键和一个 U+0001 码元精确碰撞，脚本核对删除空键后仍可读取另一个键。[查询对照](../target/benchmarks/v37-map-number/lookup-r2.json) · [查询脚本](../target/benchmarks/v37-map-number/lookup.py)

## XTS 标准库数学 API
