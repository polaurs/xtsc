# 从 XMediaBar 看 XTS 需要补的语言能力

2027-01-01 · Windows x64 · 初测 XMediaBar 0.1.7-dev · 复测 0.1.10-dev · XFrame 0.2.0-dev

**Windows v116 进度**　原生签名检查、字符串比较、模块常量、记录表、原生字符串参数借用以及整数和字符串 `switch` 已交付。68 项用例中，44 项运行通过，7 项生成 C，17 项在检查阶段被拒绝，0 项在构建阶段失败。后续进度见[路线图](../../roadmap.md)。

[v116 验收记录](../../../bootstrap/results/2027-01-01-windows-x64-v116.json)包含 31 个场景输入和 954 组动作输入的分派对照。下文保留早期观察和原始验收条件，最新语言边界以[规范](../../spec.md)为准。

### v121 开发观察

2027-01-02，Windows x64。[原生字符串返回](../../spec.md#原生字符串返回) · [所有权决策](../../adr/0009-static-ownership-and-string-returns.md#v121-原生结果与局部快照) · [专项](../../../bootstrap/verify_native_return.py) · [验收记录](../../../bootstrap/results/2027-01-02-windows-x64-v121.json)

**使用方式。** XMediaBar 可以在一个同步的 `unsafe` 调用中取得普通字符串。旧接口要先准备一个变量，将地址传给宿主，再返回其值。宿主原本用队列保留本轮事件中的每个结果。隔离副本改为一个 `std::wstring` 暂存区，在下次读取前完成复制。新链接名避免加载旧 DLL 时把出参签名当成按值返回。

```xts
declare fn nativeText(borrow key: string, index: i32): copy string from "xmb_copy_text";

export fn text(key: string, index: i32): string {
  unsafe(() => { return nativeText(key, index); });
}
```

**编译阶段对照。** [完整示例](../../../examples/native-return/main.xts)和最小复现分别检查、生成 C、构建、运行。`—` 表示没有可执行文件。表中的错误码在前三个阶段分别验证。

| 用例 | 版本 | 检查 | 生成 C | 构建 | 运行 |
| --- | --- | --- | --- | --- | --- |
| `Ptr<string>` 出参 | v120、v121 | 通过 | 通过 | 通过 | `Tab 1` |
| `copy string`，宿主复用缓冲区 | v120 | `parse_error` | `parse_error` | `parse_error` | — |
| 同一份源码 | v121 | 通过 | 通过 | 通过 | `Tab 1`、`Tab 2` |
| 原生 `: string` 未标注 | v120、v121 | `unsupported_c_extern` | 同左 | 同左 | — |
| 异步函数中用局部变量保存普通字符串跨 `await` | v120、v121 | `unsupported_async_local` | 同左 | 同左 | — |
| 同一写法保存原生返回结果 | v121 | `unsupported_async_local` | 同左 | 同左 | — |
| 同步函数捕获原生结果，异步函数保存闭包 | v121 | 通过 | 通过 | 通过 | `Tab 1` |

未标注结果属于刻意的安全限制，诊断现会提示 `copy string`。异步函数体也不接受直接的 `unsafe` 块，测试通过同步包装函数隔离这个限制。异步局部字符串仍有能力缺口。回归中另将 65 码元的原生结果保存在闭包里，在两次挂起之间产生 20 万份记录，整程序与分模块 Release 实测各经历 6 次回收，恢复后读取的旧值都正确。

```powershell
node docs/reviews/xmediabar-language/check.mjs dist/xtsc-windows-x64-v121/stage2/xtsc.exe ffi-header ffi-check ffi-borrow ffi-string-copy
```

81 项语言探针中，v120 有 58 项运行、8 项生成 C、15 项在检查阶段拒绝。v121 有 58 项运行、9 项生成 C、14 项在检查阶段拒绝。两版均无构建阶段失败。所生成的宿主头均通过 C11 与 C++20 语法检查。`ffi-header` 另会为可用的字符串出参和复制返回探针编译真实 C 宿主并运行，短文本均为 0 B XTS 堆分配。这些运行保留在头文件测试记录中，未重复加到 58 项中。

**实际发现的分配。** 在 XMediaBar 0.1.15-beta 和 XFrame 0.2.1-dev 隔离快照上，只接通复制时，342 步交互和全场景渲染分别留下 3,978 B 和 2,338 B。`--explain-alloc` 指向六个保守使用托管存储的调用点。`artist` 在长度检查后原样返回、字体名经可变别名读取、两行歌词在覆盖前把旧值赋给另一个局部变量。编译器分别支持受限的结果槽转发、不可变值借用和独立快照。保持相同 UI 源码复测，两组的累计 XTS 堆分配均回到 0 B。长期保存和跨挂起仍须单独验证。

**更新后的应用。** 使用 XMediaBar 0.1.16-beta 和 XFrame 0.2.2-dev 的隔离副本。v120 原版、v121 原版和 v121 迁移版各自执行整程序与分模块 Release。每组通过 20 个宿主 DLL 符号核对、342 步隐藏窗口交互和 190 张 PNG 对照，覆盖 29 个场景及 8 个歌词效果。六套图片逐文件完全相同。交互和绘制两种负载的 XTS 堆分配均为 0 B。MSVC 宿主、驱动和图形资源的分配不计入 XTS 指标。测试使用模拟显示环境，未修改真实应用目录。

#### 原生读取性能

[测量脚本](../../../bench/native_return.py)在独立进程内用 QPC 计时，开启 Release 和 `--metrics`。每种构建模式、长度和次数先预热每种实现一次，再轮换顺序各测 20 次。宿主复用静态数组，由单独的 C 函数逐次检查首尾、长度、调用次数，最后校验累加结果。时间包含宿主取值及再次传入 C 读取，排除进程启动和打印。旧视图只在宿主覆盖前有效。手动复制通过 `s + ""` 获得独立值。

下表为本机毫秒中位数。最后一列显示新接口的 p95。

| 构建 | 次数 × UTF-16 码元 | v120 出参视图 | v120 手动复制 | v121 出参视图 | v121 手动复制 | v121 `copy string` | p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 整程序 | 10,000 × 16 | 0.0977 | 0.1006 | 0.0952 | 0.0978 | 0.0938 | 0.1979 |
| 整程序 | 1,000,000 × 16 | 7.9856 | 8.1001 | 8.0170 | 7.9916 | 7.9550 | 9.1996 |
| 整程序 | 100,000 × 64 | 0.8358 | 0.8823 | 0.8305 | 0.8890 | 0.9040 | 0.9979 |
| 整程序 | 100,000 × 65 | 0.7970 | 4.7273 | 0.7867 | 5.0832 | 5.0314 | 5.7317 |
| 分模块 | 10,000 × 16 | 0.0774 | 0.0799 | 0.0781 | 0.0794 | 0.0761 | 0.0848 |
| 分模块 | 1,000,000 × 16 | 9.0604 | 9.1275 | 9.0393 | 9.2073 | 8.9701 | 9.3887 |
| 分模块 | 100,000 × 64 | 0.8774 | 1.0065 | 0.8761 | 0.9336 | 0.9579 | 1.0658 |
| 分模块 | 100,000 × 65 | 0.8367 | 5.0411 | 0.8267 | 5.4806 | 5.0014 | 5.9249 |

短结果在这个循环中没有动态分配。65 码元的 10 万次读取中，手动复制和直接返回各累计分配 13,000,000 B。作用域退出时 `heapUsed` 和 `heapCapacity` 都是 0，GC 次数为 0。64 → 65 码元触发溢出块分配的开销明显。应优先用实际的长标题、路径和歌词长度分布验证是否适合复用局部溢出块。短样本的微小时间差不足以证明稳定加速。

#### 应用编译开销

[构建基准](../../../bench/xmediabar_build.py)对同一份未迁移的 XMediaBar 0.1.16-beta 做了 12 轮交替测量。Release 构建使用锁文件、已编译的宿主输入和分模块缓存，包含进程启动、链接或恢复 EXE、写入输出的时间。每轮只修改 UI 中的一个标题字符串，随后对两个编译器各自的每次改动做无缓存重建，24 份 EXE 的 SHA-256 都与对应的增量结果相同。

| 操作 | v120 中位数 / p95（ms） | v121 中位数 / p95（ms） | 复用情况 |
| --- | ---: | ---: | --- |
| 检查主入口 | 230.7 / 249.9 | 224.9 / 266.5 | 同一份标准库，检查结果逐字节相同 |
| 无改动构建 | 544.2 / 704.2 | 532.8 / 652.5 | 命中 41 个模块和 EXE |
| 单函数修改 | 926.5 / 1073.6 | 917.1 / 1074.0 | 命中 40 个模块，重编 1 个 |

无改动和单函数修改两组中，v121 分别有 6 轮和 7 轮更快。两组耗时接近，尚未达到路线图中的 100 ms 和 500 ms 目标。

### v120 开发观察

2027-01-02，Windows x64。[指针规范](../../spec.md#只读原生指针) · [回归脚本](../../../bootstrap/verify_readonly_pointer.py) · [验收数据](../../../bootstrap/results/2027-01-02-windows-x64-v120.json)

**语言缺口。** XMediaBar 的图片与背景由宿主持有。v119 只能把返回值声明为 `Ptr<u8>`，导致生成的头文件与 C++ 实现的 `const uint8_t *` 冲突。截图还要求 `const void *`。v120 可以用原始类型接入这三处接口，C++ 实现无需去掉 `const`。

```ts
declare fn nativePicture(w: Ptr<u32>, h: Ptr<u32>, serial: Ptr<usize>): ReadonlyPtr<u8> from "xmb_picture";
declare fn nativeBackground(w: Ptr<u32>, h: Ptr<u32>, serial: Ptr<usize>): ReadonlyPtr<u8> from "xmb_background";
declare fn nativeCapture(view: i32, pixels: ReadonlyPtr<void>, w: u32, h: u32): boolean from "xmb_capture";
```

**实际声明错误。** XFrame 的 `same_frame` 已按 `const uint8_t *` 读取像素，测试中的 `sameFrame` 仍把第二个参数写成 `Ptr<u8>`。给 `frameBgra` 补上正确的只读返回类型后，编译器在 `tests/layers.xts` 的调用处报告 `argument_type`，指出期望 `Ptr<u8>`、实际 `ReadonlyPtr<u8>`。将测试声明与 C 对齐即可通过。矩阵上传、绘制、批量绘制也只读输入。着色器错误缓冲区由宿主填写，继续用可写指针。

**最小用例。** [可运行示例](../../../examples/readonly-pointer.xts)通过原指针更新 alpha，再通过只读视图读回。把写操作中的 `pixel` 换成 `view` 应触发 `readonly_pointer_write`。显式改成 `view as Ptr<u8>` 应触发 `readonly_pointer_cast`。两者在 `unsafe` 内也会拒绝。只读视图仍依赖原持有者保证寿命和长度。

```powershell
node docs/reviews/xmediabar-language/check.mjs dist/xtsc-windows-x64-v119/stage2/xtsc.exe ffi-header ffi-check ffi-borrow pointer-control
node docs/reviews/xmediabar-language/check.mjs dist/xtsc-windows-x64-v120/stage2/xtsc.exe ffi-header ffi-check ffi-borrow pointer-control readonly-pointer ffi-readonly
```

| 80 项独立用例 | 检查拒绝 | 检查通过后仅生成 C | 构建失败 | 实际运行通过 |
| --- | ---: | ---: | ---: | ---: |
| v119 | 16 | 7 | 0 | 57 |
| v120 | 14 | 8 | 0 | 58 |

两版都能运行 `pointer-control`。v120 新增 `readonly-pointer` 运行通过和 `ffi-readonly` 生成 C 通过。8 份原生头通过 C11、C++20 语法检查。独立专项另做了真实编译、双向调用和签名漂移反例。14 项拒绝包含两项只读保护、原生直接返回托管字符串及其他历史用例。检查结果不能直接当成功能缺陷数量。

**性能与行为。** [专项](../../../bootstrap/verify_readonly_pointer.py)在 16,777,216 次像素读取中逐轮更新一个值，普通和只读参数得到相同校验和 `2089785552`。同一构建模式下的两份 EXE 逐字节相同，两种模式均为 0 B XTS 堆分配。这个结论限于该循环。

**下游验证。** 使用 XMediaBar 0.1.15-beta 与 XFrame 0.2.1-dev 隔离副本。应用构建先生成 `xmb_` 前缀的 20 个函数声明并把头文件纳入桥接对象的缓存键。v119 原始源码、v120 原始源码和 v120 迁移源码均验证整程序与分模块构建。每种构建通过 342 步交互，29 个场景和 8 个歌词效果的 190 张 PNG 与基线逐文件一致。交互及渲染的 XTS 累计分配都是 0 B。验证使用隐藏窗口、模拟显示器和 WARP，未测硬件帧率或进程总内存收益。

**实际生成的代码。** 更新下游构建脚本快照后，用全局 v120 在两份干净副本分别构建原始版本和应用补丁的版本。两份 `XMediaBar.exe` 都是 746,496 字节，`.text` 段的 359,846 字节完全一致。带分配指标的 EXE 也有相同的机器指令段。`frameBgra` 和 `uploadBgra` 的导出签名随只读限定改变，PE 的导出名、构建标识、校验和及符号表存在差异。该比较不包含 C++ 宿主 DLL。

**待评审。** `xmb_text` 仍通过 `Ptr<string>` 写出 UTF-16 视图。只读指针无法证明缓冲区在下一次宿主调用或异步挂起后仍有效。直接返回托管 `string` 仍报 `unsupported_c_extern`。应先明确失效时刻、复制与释放责任，保留现有出参作为对照。

### v119 开发观察

2027-01-02 在 Windows x64 复测了 [v117 发现的可变字符串分配](#v117-开发观察)。应用可以直接写 `label += track`。当读取不会保留旧值时，编译器可为这个局部变量复用一个槽。[可运行示例](../../../examples/mutable-text.xts) · [规则和边界](../../spec.md#可变局部字符串) · [验收数据](../../../bootstrap/results/2027-01-02-windows-x64-v119.json)

从 xtsc 根目录分别运行两版。旧版只要求内容正确，候选版还要求四组短文本更新均报告局部拼接、累计分配和退出存活量为 0 B。

```powershell
node docs/reviews/xmediabar-language/check.mjs dist/xtsc-windows-x64-v118/stage2/xtsc.exe ffi-header ffi-check ffi-borrow mutable-alias
node docs/reviews/xmediabar-language/check.mjs (Get-Command xtsc).Source ffi-header ffi-check ffi-borrow mutable-text mutable-alias
```

两版均检查了 75 项。[新增两项](cases.mjs)分别验证同一个右侧两次读取旧值，以及赋值前保存的别名仍保留旧内容。56 项构建并运行成功，7 项原生声明生成 C 并通过 C11 和 C++20 头文件验证，12 项在检查阶段拒绝，构建阶段失败 0 项。直接从原生函数返回托管 `string` 仍在检查阶段拒绝。

下表是独立循环在 `--metrics` 下的 XTS 累计堆分配。各组都检查生成 C、构建及运行结果。1 万次的长度总和为 48,890，100 万次为 6,888,890。

| 写法 | 次数 | v118 | v119 |
| --- | ---: | ---: | ---: |
| 不可变局部，传给只读长度的 XTS 函数 | 10,000 | 0 B | 0 B |
| `let s = "a"; s = s + i;` | 10,000 | 97,780 B | 0 B |
| `let s = "a"; s += i;` | 10,000 | 97,780 B | 0 B |
| 上述两种可变写法各自运行 | 1,000,000 | 13,777,780 B | 0 B |
| 同步原生 `borrow` 读取格式化文本 | 10,000 | 0 B | 0 B |
| 未标注借用的原生函数读取格式化文本 | 1,000,000 | 13,777,780 B | 13,777,780 B |

**寿命与边界。** [专项测试](../../../bootstrap/verify_mutable_text.py)核对了 64 和 65 个 UTF-16 码元、嵌入的零、重复读取、分支、循环与提前返回。连续替换 1,000 次 65 码元文本时，每次只保留当前的 130 B。重置为短文本后，旧块容量归零。再用固定种子生成 128 次混合写入，逐步核对 Python 独立算出的内容。未标注借用的原生函数可保存传入的旧值，在下一次写入后仍须读到原内容。

**保留的限制。** 把下列每一行单独放进 `fn main(): i32 { … return 0; }`。五组都通过普通检查、生成 C、整程序和分模块构建及运行。严格检查要求证明所有可达分配都可避免。

| 函数体片段 | v119 实测累计分配 | `--no-alloc` |
| --- | ---: | --- |
| `let s = "a"; s += 1;` | 0 B | 通过 |
| `let s = "a"; s += 1; s += 2;` | 0 B | 拒绝 |
| `let s = "a"; s += 1; const old = s; if (old != "a1") { return 1; } s += 2;` | 10 B | 拒绝 |
| `let s = "a"; s += 1; const old = s; s += 2; if (old != "a1") { return 1; }` | 10 B | 拒绝 |
| `let s = "a"; for (let i: i32 = 0; i < 65; i++) { s += "x"; }` | 262 B | 拒绝 |

第二行可以继续推导追加后的长度。第三行里 `old` 已读完，但当前分析仍会让整个绑定使用托管存储。后续若放宽，第四行的 `old` 必须继续读到 `"a1"`。第五行跨过内联容量，长度 65 和 66 分别申请 130 和 132 B，退出时存活量为 0 B。循环外的初始长度无法保证每轮都足够短。另一个跨 `await` 保留文本的用例仍在检查阶段报 `unsupported_async_local`。

**实际项目。** 同一份 XMediaBar 0.1.14-beta 和 XFrame 0.2.1-dev 在隔离副本中运行。两版生成的 C 有 5 个局部字符串改用了新存储方式，分模块 Release 程序从 667,136 增至 669,696 字节。两种构建各通过 299 步隐藏交互，163 张 PNG 跨版本、跨构建模式逐字节相同。两版的交互和渲染都已是 0 B XTS 堆分配。此处使用 WARP 软件适配器，计数不含 C++ 宿主和驱动。[独立计时及复现](../../../bootstrap/README.md#windows-v119)

### v118 开发观察

[原生导入头](../../spec.md#原生导入头文件)已经覆盖下文第 5 节的需求。仓库外的 XMediaBar 0.1.13-beta 和 0.1.14-beta 分别在隔离副本中接入，XFrame 均为 0.2.1-dev。可在应用根目录运行以下命令。

```powershell
xtsc src/host.xts --locked --release --emit=import-header --import-prefix xmb_ -o build/host.imports.h
```

不筛选时，生成的 45 个声明包括 20 个应用符号和 25 个 XFrame 符号。应用单独生成时有 10 个借用参数。两个版本的头文件完全一致。将生成头的内容摘要加入 `bridge.cpp` 的构建输入，避免只改 XTS 声明时错误复用原生对象。实测宿主更新只需要重编这一份 C++ 源文件。

从 xtsc 根目录执行以下命令，可用[原始用例](cases.mjs)同时检查原生返回限制和已接受声明的 C11、C++20 头文件。使用便携包自带的 Clang，或设置 `XTSC_CC`。旧版基准可以省略 `ffi-header`。

```powershell
node docs/reviews/xmediabar-language/check.mjs (Get-Command xtsc).Source ffi-header ffi-check ffi-borrow
```

**Windows 字符串适配。** 宿主的旧 `Slice` 有转成 `std::wstring_view` 的辅助方法。C++ 中它和自动生成的 `xts_string` 是不同的类型。在 MSVC x64 上可用一个满足布局的宿主定义替换原来的类型，在使用前检查宽度、字段位置和对齐。以下写法仅适用于已验证的 Windows ABI。

```cpp
#include <cstddef>
#include <cstdint>
#include <string_view>
#include <type_traits>

#define XTSC_STRING_TYPE_DEFINED
struct xts_string {
    const wchar_t *data;
    size_t len;
    operator std::wstring_view() const {
        return data ? std::wstring_view(data, len) : std::wstring_view{};
    }
};
static_assert(sizeof(wchar_t) == 2 && alignof(wchar_t) == alignof(uint16_t));
static_assert(sizeof(xts_string) == 16 && alignof(xts_string) == 8);
static_assert(offsetof(xts_string, data) == 0 && offsetof(xts_string, len) == 8);
static_assert(std::is_trivially_copyable_v<xts_string> && std::is_standard_layout_v<xts_string>);
#define XTSC_IMPORT_NOEXCEPT
#define XTSC_IMPORT_API __declspec(dllexport)
#include "host.imports.h"
#undef XTSC_IMPORT_API
#undef XTSC_IMPORT_NOEXCEPT
```

宿主定义显式使用 `extern "C"` 和 `noexcept`。C++ 中省略 C 链接限定后，错误的参数列表有可能成为另一个重载。[跨语言回归](../../../bootstrap/verify_import_header.py)包含故意写错参数的反例、嵌套记录对齐、UTF-16 代理对和宿主回写视图。单一链接名对应多个别名时，任一调用方需要的借用限制都必须由宿主遵守。

**v118 时的指针限制，已在 [v120](#v120-开发观察) 复验。** `xmb_picture` 和 `xmb_background` 供上传像素使用。C++ 宿主返回 `const uint8_t *`，XTS 的 `Ptr<u8>` 只能生成 `uint8_t *`。隔离副本在核对两个调用点只把像素送入 `uploadBgra` 后用显式限定转换做兼容试验，禁止写回，未改动应用仓库。`xmb_capture` 的首个指针参数也需从 `const void *` 对齐到 `uint8_t *`。同一问题会出现在直接声明系统的 `malloc`、`free` 时。当前做法是仅选择宿主前缀，系统函数沿用系统头。后续应区分只读指针与不透明指针，分别验收传参和返回、禁止写入与隐式去除只读限定，并且保留 ABI 和寿命检查。

**验收结果。** 两个快照均通过了 MSVC 宿主构建和离线测试。每次 UI 演练包含 299 步、9 个窗口、2 个模拟显示器和两档 DPI。各自与原宿主对照，整程序和分模块截图分别为 162 张和 163 张，逐文件一致。XTS 堆累计分配均为 0 B，未计入 C++、Windows 或驱动的内存。[详细记录](../../../bootstrap/results/2027-01-01-windows-x64-v118.json)

### v117 开发观察

用同一份 [73 项测试](cases.mjs)复测。下列数字按到达的最后一个阶段统计。[验收记录](../../../bootstrap/results/2027-01-01-windows-x64-v117.json) · [语言规则](../../spec.md#复合赋值条件表达式和整数进制)

| Windows x64 | 运行通过 | 仅生成 C | 检查拒绝 | 构建失败 |
| --- | ---: | ---: | ---: | ---: |
| v116.2-r1 | 46 | 7 | 20 | 0 |
| v117 | 54 | 7 | 12 | 0 |

新增的 8 项运行通过用例可单独指定为必过项。脚本仍会运行整套探针，并确认不明确所有权的 C 返回值被拒绝。

```powershell
node docs/reviews/xmediabar-language/check.mjs (Get-Command xtsc).Source add-assign or-assign compound-index assignment-index ternary ternary-lazy hex binary local-multiline const-multiline ffi-check ffi-borrow
```

- XMediaBar 0.1.13-beta 隔离副本的 12 个文件中，逐处把 12 个加法、11 个减法和 8 个按位或改成复合赋值。另将预留宽度、按钮宽度的选择改为三元表达式并使用两种进制的掩码。布局文件从 1,831 减到 1,756 字节。整程序和分模块各验证 1,048,576 组布局输入，8 个字段都相等。两次构建均通过 299 步隐藏窗口交互，两套编译模式和迁移前基线的 162 张图片均逐文件一致。
- XFrame 0.2.1-dev 隔离副本把着色器从返回多行文本的函数改成导出常量，调用处直接读取 `backend.TexturedSource`。核对原文后使用 WARP 跑过资源与批次测试。两个下游项目的实际源码均保留。
- 格式化器和解析器要区分 `Box<Box<i32>>=...` 与 `flags >>= 1`，也要区分 `x?: i32` 与 `x == null ? 0 : x`。非插值反引号文本现在与引号字符串一样使用静态存储。测试临时文本在 64 和 65 个 UTF-16 码元之间的分配边界时，必须构造动态值。此前记录返回测试把无插值模板当成动态值，现已加入一个运行时数字。

**后续关注可变字符串写入。** 下列实验每轮重新创建局部变量，将 0 到 9,999 的十进制文本逐个拼接后读取长度，合计都为 48,890。可在脚本输出目录查看对应的源文件、生成的 C 与 `results.json`。

| 实验 | 写法 | v117 累计分配 |
| --- | --- | ---: |
| `format-choice` | 两个分支分别拼接一个后缀，再交给已证明只读的函数 | 0 B |
| `format-reassign` | `let s = "a"; s = s + i;` | 97,780 B |
| `format-append` | `let s = "a"; s += i;` | 97,780 B |

普通重赋值在 v116.2-r1 的累计分配也是 97,780 B。当时可变字符串的拼接结果仍进入入口分配区。[v119 复测](#v119-开发观察)已覆盖旧值别名、循环、提前退出、闭包捕获及跨模块调用。未标注借用的 FFI 字符串参数和原生返回值继续按现有寿命规则处理。

### v116.1 语言增强候选

在原来的 68 项之后补了 5 项，v116.1 共 46 项运行通过、7 项生成 C、20 项在检查阶段被拒绝。原生接口的用例只检查签名和 C 生成，不能证明运行时的字符串寿命。

| 工作项 | 复现用例 | 验收边界 |
| --- | --- | --- |
| 复合赋值 | `add-assign`、`or-assign`、`compound-index` | 保留目标类型、边界和溢出规则。`assignment-index` 证明当前下标写入可运行，改成 `+=` 后同一个下标函数也只能执行一次。 |
| 条件表达式和整数字面量 | `ternary`、`ternary-lazy`、`hex`、`binary` | 验证优先级、分支类型、无效数字和整数越界。`ternary-lazy` 未选分支中的除零不能执行。 |
| 模块级多行字符串 | `const-multiline`、`local-multiline` | 同一段反引号文本在局部变量中能运行，导出模块常量报 `invalid_constant`。先支持无插值的静态文本，验证换行、跨模块读取和着色器原文一致。 |
| 原生函数返回字符串 | `ffi-string-return`、`ffi-string-out`、`internal-string` | 当前直接返回报 `unsupported_c_extern`。先设计原生缓冲区的所有者、复制时机、有效期和释放方式。验收需要真实 C 调用、连续取值后保留旧结果、空串和长循环分配计数。 |

在仓库根目录运行 `node docs/reviews/xmediabar-language/check.mjs (Get-Command xtsc).Source assignment-index local-multiline ffi-check`。其中 `ffi-check` 要求现有 ABI 拒绝没有寿命约定的托管字符串返回。通过该项只说明诊断正确。

### v116.2 开发观察

XMediaBar 0.1.12-dev 的 30 份 XTS 源码中，形如 `x = x + n` 的写法有 31 处，按运算符分为 12 处加法、11 处减法、8 处按位或。例如 `bar.xts` 根据显示选项逐项设置标志位。编译器源码有 46 处，Windows 自举覆盖目录另有 7 处。后两项包含不同宿主的实现，按源码文本计数。用 `node docs/reviews/xmediabar-language/project.mjs (Get-Command xtsc).Source ../xmediabar` 复测。生成的 `project.json` 用 `repeatedByOperator` 和 `compilerAssignments` 统计运算符，`repeatedLocations` 记录相对应用 `src` 的路径、行号、变量和运算符，`castsFromGetToF32` 统计读取后直接转换的次数。文本匹配用于定位，逐处改写前仍要核对类型与副作用。

这轮 [Windows 构建驱动](../../../bootstrap/windows/driver_build.xts) 判断 C 源文件时，使用已有的 `matches` 比较 `"-"` 和 `".c"`，去掉了 45、46、99 三个 ASCII 数值。多个模块重复构造借用的字节范围时，优先检查能否共用范围比较函数。

0.1.13-beta 复测得到相同的 31 处重复左值。两个快照各有 136 处 `as f32`，其中 18 处紧跟 `b.get(...)`。例如 `(b.get("opacity") as f32) / 100` 同时承担数值转换和百分比换算。先评估应用层能否把单位收进读取接口。其余转换需要逐处核对精度，暂不据此放宽整数到浮点数的隐式转换。

[73 项用例的验收记录](../../../bootstrap/results/2027-01-01-windows-x64-v116-2.json)覆盖 v116.1、v116.2 和 v116.2-r1。三版逐项结果与诊断位置一致，46 项运行通过、7 项生成 C、20 项在检查阶段被拒绝。以下两类诊断容易误导开发者。

- `0xff`、`0b11` 和 `condition ? a : b` 都报 `expected semicolon`。支持这些语法时补齐缺数字、非法数字、少一个分支与越界的反例，检查报错位置指向实际出错的片段。
- `+=`、`|=` 和带下标的复合赋值报 `expected an expression`。支持后，用只读目标、类型不匹配和越界下标验证诊断，并对照 `assignment-index` 验证下标只求值一次。

原生函数直接返回托管字符串仍受 [ADR 0009](../../adr/0009-static-ownership-and-string-returns.md) 的寿命与 ABI 约束。同步读取参数的 `borrow` 已有独立验收，不能推导出返回值也可以借用。

这次优化还遇到一处资源管理需求。Windows 链接缓存命中后，驱动需要把原生分配的程序映像保留到发布锁内，再由构建入口统一释放。现在用 `Stage.image` 传递指针，成功、失败都经过同一个清理点。`defer` 用例目前报 `expected semicolon`。后续评审[资源寿命](../../adr/0008-resource-lifetime-and-error.md)时，可用这个场景验证正常退出、提前返回、发布回滚都恰好释放一次。跨函数转移所有权仍需单独约定。

### v116 下游迁移

XMediaBar 开发源码已使用字符串和整数 `switch`、模块常量、定长记录表、`Slice<Record>`、可空画布与原生字符串借用。XFrame 0.2.1-dev 对同步读取的文字、字体和着色器源声明 `borrow`。应用把音量、歌词偏移、页码和滑块单位的数字排版迁回 XTS。现在构建两仓需要 Windows v116 或更新版本。

用同一编译器核对迁移前后的 41 条搜索记录、29 个场景名称和 51 个动作键。应用的整程序与分模块构建都通过 294 步隐藏交互，155 张 PNG 逐一与原版相同。两个测试过程的 XTS 堆累计分配各为 0 B。对照使用缺少借用声明的旧 XFrame 时分别为 2,192 B 和 448 B。计数不含宿主、绘图后端和驱动的内存。

XMediaBar 0.1.12-dev 新增异常诊断，搜索项增至 42 条。记录表基准按实际表长完成 40,000 次扫描，本次共 1,680,000 次读取。未指定应用路径时仍使用 41 条合成数据。

[项目脚本](project.mjs)、[记录表基准](../../../bench/record_arrays.py)与[分派基准](../../../bench/value_switch.py)可以读取两种源码。[动作回归](../../../bootstrap/verify_value_routes.py)对新源码直接运行分派函数，用 v116 验收时保存的两份宿主调用摘要核对结果。旧源码仍走临时副本迁移。多行反引号文本目前不能直接初始化模块常量，着色器继续通过函数提供。

### v112 复测

本机安装的 stage2 与 v112 交付目录内的编译器 SHA-256 相同。使用文末脚本跑了 68 个用例。7 个字符串比较用例编译运行通过，含运行时创建的字符串。`ffi-string-return` 在普通 `--check --json` 阶段返回 `unsupported_c_extern`。第 0 项的编辑器展示未在本轮单独测试。

模块级 `const` 仍在解析阶段被拒绝，`Array<Record, N>` 仍要求原始元素类型。短文本格式化后传给普通原生声明，1 万次的累计分配为 97,780 字节，100 万次为 13,777,780 字节。提案中的借用语法暂未通过。该实验衡量单个原生入口内的分配，不能直接推断桌面进程的常驻内存。

对 XMediaBar 0.1.10-dev 复测，29 个 XTS 文件中有 20 个原生声明、643 个桥接调用点和 271 个不同的字面量键。31 个场景名对照全部通过。应用分别用 v108 兼容入口和 v112 锁定导入构建，两边各通过 294 步隐藏窗口交互，155 张渲染图逐文件相同。应用当前仍兼容 v108，统一到 v112 后可以直接替换 `actions.same`。

## 建议按这个顺序开工

| 顺序 | 改动 | 应用验收点 | 工作量与依赖 |
| --- | --- | --- | --- |
| 0 | 检查阶段校验原生导入签名 | 错误在编辑器和命令行同时可见 | v112 命令行已验 |
| 1 | `string` 内容相等与不等 | 删掉 `actions.same`，动态文本也能直接比较 | v112 编译和执行已验 |
| 2a | 模块级 `const` 和定长数组的编译期长度 | 共享场景名称、模式编号、搜索数量 | 中，需覆盖跨模块解析和增量失效 |
| 2b | `Array<Record, N>`、`Slice<Record>`、可空槽位 | 搜索项一张表，窗口和画布按槽管理 | 大，可先支持纯数值记录，与 2a 并行 |
| 3 | 对原生只读参数声明借用，向上推导到 XTS 包装函数 | 动态绘制短标签不产生逐次堆分配 | 中到大，独立于 1、2，涉及安全边界 |
| 4 | 普通整数和字符串 `switch` | 降低编号、动作分派的维护成本 | 中，字符串分派复用 1 |
| 5 | 导入端 C 头文件、精简常用语法 | C++ 签名漂移能在编译期发现，减少手写画图样板 | 分开交付，无需等完整语言版本 |

如果只做一次小迭代，从 2a 的标量常量开始。若目标是把更多动态界面文本从 C++ 迁回 XTS，优先并行做 3。暂时没有外部用户，可以一次性更新自举用例、XFrame 和应用，保留受检算术、生命周期和跨 ABI 的安全约束。

**现在可以直接改的兼容性约定。** 允许原先通过检查、构建才失败的非法原生声明提前报错。窗口状态和事件协议可以在应用与宿主同步换版时一起改，旧 DLL 不与新 EXE 混用。常量加入模块摘要后让旧缓存整体失效。旧编译器的兼容范围由自举流程决定，应用无需为 v108 永久维护另一套源代码。即使直接换版，仍需保留用户已有的设置和歌词来源顺序。

## 工程里哪些地方在绕路

路径以三个同级仓库 `xtsc`、`xmediabar`、`xframe` 为基准。统计来自 [project.mjs](project.mjs) 对应用 `src` 下 29 个 XTS 文件的词法计数。调用点数量不代表每帧调用次数或性能占比。

| 代码证据 | 归因 |
| --- | --- |
| `xmediabar/src/actions.xts:7–9,66–170` 用长度相等加 `strings.startsWith` 模拟相等，53 处 `same(key, "…")` | 字符串值比较缺失。分派语法也有限制。 |
| `xmediabar/src/prefs/search.xts:7–68,103` 有 41 条记录，其中 40 个显式编号，19 走末尾兜底。数字 41 出现在校验、缓存容量和两次遍历中 | 一旦新增条目，只改一处很容易漏掉其他位置。静态记录表和可引用的长度能同时解决。 |
| `xmediabar/src/main.xts:51–102` 分别存 9 个窗口和 9 个画布的 `usize`，用 0 表示空，再拼回 `Window` 和 `Canvas` | 单个可空记录已能运行，记录放进定长数组被禁止。数字槽位也绕开了记录类型对所有者的约束。 |
| `xframe/src/gpu.xts:16–18,51–56` 用函数返回三种批处理编号，用 30 个 `f32` 表示四边形顶点。`xframe/src/graphics.xts:64` 接受坐标切片和独立数量 | 常量和记录切片会提高上层可读性。底层顶点布局、预分配缓冲区的有效长度仍有独立意义。 |
| `xmediabar/src/host.xts:7–26,35–54` 有 20 个原生导入。八类读写和命令共 643 处调用，618 处直接写了字符串，去重 271 个键 | 宽泛的键值接口属于应用设计。当前 XTS 已能传固定布局记录，也能在内部对判别联合穷尽分派。 |

### 一个最容易误判的例子

`bar.xts:102` 用 `b.flag("spin")` 判断是否旋转，用 `b.real("spin", 0)` 读取角度。`native/values.cpp:134,237` 给 `volume` 返回数值或格式化文本。类似的跨读取通道复用还有 `notice`、`spotifyClient`、`spotifyCandidate`。直接把所有键换成同一种枚举，调用者仍能选错通道。

建议在应用里按语义生成或手写 `rotationEnabled()`、`rotationAngle()`、`volumePercent()`、`volumeLabel()` 等窄接口，旧键留在一处适配层。播放器和歌词匹配来源也应分别建模，见 `prefs/text.xts:246–250` 和 `prefs/parts.xts:16–20`。语言能帮助区分类型，具体播放器选择仍需应用测试。

## 0　原生导入签名在检查阶段就要生效

```ts
declare fn read(): string from "sample_read";
fn main(): i32 {
  unsafe(() => { const s = read(); return s.length as i32; });
}
```

两版普通 `--check --json` 都通过，生成 C 时都报 `unsupported_c_extern`。v111.1 加 `--release` 检查仍通过。加 `--no-gc` 或 `--no-alloc` 后能在检查阶段报错。对照组中，普通 XTS 函数返回 `string` 可运行，原生函数用 `Ptr<string>` 出参能生成 C。

- 在 [driver.xts](../../../compiler/driver.xts#L655) 的检查分支和 [typecheck.xts](../../../compiler/typecheck.xts#L5248) 的 `runChecker` 之间复用同一份 ABI 约束。现有实现见 [c_abi.signatureStatus](../../../compiler/c_abi.xts#L553) 和 [codegen.validateNative](../../../compiler/codegen.xts#L225)。若直接引入依赖会成环，抽出只读的签名检查模块。
- 首轮覆盖实际导入的 `declare fn` 和原生符号名。普通 XTS 模块间导出的 `fn read(): string` 仍合法。生成 DLL 或 C 头文件时才需要的导出约束继续按产物类型判断。
- 验收要求普通检查、[检查服务器](../../../compiler/check_server.xts)、增量重检和生成 C 对同一非法导入给出相同的错误类别及声明位置。无需为了编辑器诊断运行整个 C 后端。命令行门槛用 `ffi-check`。

## 1　字符串按 UTF-16 内容比较

```ts
fn same(a: string, b: string): boolean {
  return a == b;
}
```

当前普通字符串的 `==`、`!=`、`===`、`!==` 都会触发 `invalid_operator`。单侧写字面量也不例外。判别联合的标签测试和 `switch (event.kind)` 已经可用。

- **语义。** 对两个 `string` 按 UTF-16 码元序列比较，大小写敏感，保留内嵌零，不做规范化或区域转换。`==` 与 `===` 在同类型字符串上等价，两个不等运算符取反。混合类型、排序运算先保持拒绝。可空值先按既有规则收窄。
- **实现。** 在 [typecheck.binary](../../../compiler/typecheck.xts#L1089) 保留空值和标签收窄的优先级，在普通数值检查前单独接受相等类运算符。在 [codegen.emitBinary](../../../compiler/codegen.xts#L1298) 保证从左到右各求值一次。长度不同直接返回，两端长度为零时无需解引用，再按相同地址或等长内容比较。让 [text_borrow](../../../compiler/text_borrow.xts#L33) 识别比较只读且不会保留引用。
- **验收。** 覆盖独立地址同文、空串、同前缀不同长度、同长度不同内容、中文、代理对、内嵌零和副作用调用。比较自身零分配，原有判别联合收窄保持有效。可用 `string-eq string-ne string-strict string-strict-ne string-literal string-dynamic string-value` 先跑通主路径。

## 2　模块常量、记录表和窗口槽位

### 2a　常量与编译期长度

```ts
export const ViewCount: usize = 9;
const labels: Array<string> = ["任务栏", "灵动岛", "底部居中"];
const ModeCount = labels.length;
```

建议按三步实现。先支持模块级私有及导出的标量常量和限定名访问，再支持由字面量构成的只读表，最后补数组长度推导。`Array<T>` 仅在伴随非空数组字面量的绑定上推导定长，实际类型仍是 `Array<T, N>`。若希望保留单参数写法给将来的动态数组，可以只接受 `Array<T, _>` 作为推导语法，并同步调整探针。

- 常量首版只接受字面量、已知常量引用以及定长数组的 `.length`。拒绝循环、运行时调用、可变引用以及对表或元素的写入。数组长度允许已求值的正整数常量，尺寸乘法做溢出检查。局部常量与模块常量遵守同一长度规则。
- 导入端修改常量值时，要让依赖它的数组布局和增量缓存失效。普通 XTS 常量无需生成公开 C 全局符号。静态表只保留一份只读数据，按索引取元素时不应每次重新构造整表。
- 入口包括 [parser.parseDeclaration](../../../compiler/parser.xts#L1992)、[binder.collectDeclarations](../../../compiler/binder.xts#L344)、[bindImports](../../../compiler/binder.xts#L452)、[check_reuse](../../../compiler/check_reuse.xts) 和 [codegen](../../../compiler/codegen.xts)。同步更新格式化、补全、跳转、导出摘要和缓存。
- 现有代码已有一条过渡路径。[project.mjs](project.mjs) 把 `scenes.xts:6–37` 的名称分支提取到局部 `Array<string, 29>`。29 个名称、−1 和 29 两个边界共 31 次比较全部一致，运行时分配计数为 0。这个实验未测量栈复制、耗时或绘制逻辑。

### 2b　数组和切片能装按值记录

```ts
type Entry = { title: string; page: i32; };
const rows: Array<Entry> = [
  { title: "设置", page: 0 },
  { title: "歌词", page: 1 }
];

fn firstPage(): i32 {
  let ids: Array<i32, rows.length>;
  const row = rows[0];
  ids[0] = row.page;
  return ids[0];
}
```

1. **先做纯值布局。** 支持 `Array<Point, 2>` 整条读写、只读 `Slice<Point>` 参数、嵌套值记录。按已有记录的值语义复制，索引只求值一次。切片长度按元素计，元素大小与对齐由编译器计算。纯值记录通过后可先改 XFrame 坐标接口，向原生转换时显式确认结构体布局。
2. **接着做静态字符串记录。** 优先允许静态表含有字符串字面量。动态文本写入可变记录数组时，编译器要能证明所有者寿命覆盖读取，或提升存储寿命。在此之前对无法证明安全的写入给诊断。含短借用、引用类、嵌套可变切片的记录可以继续拒绝。
3. **再做可空槽位。** `let slots: Array<Slot | null, 9>;` 中每项初始为 `null`。`Slot` 包含一个 `Window` 和一个 `Canvas | null`。取出为不可变局部后沿用已有收窄，按值修改后显式写回。测试中途创建失败、休眠释放、重新创建和退出逆序关闭。类型收紧仍需配合资源关闭测试。

[类型参数约束](../../../compiler/binder.xts#L491) 明确拒绝非基础类型的数组和切片元素。还需检查 [arrayLiteral](../../../compiler/typecheck.xts#L852)、[其他类型假设](../../../compiler/typecheck.xts#L4896)、[emitArray](../../../compiler/codegen.xts#L2661)、[prepareTarget](../../../compiler/codegen.xts#L2953)、[记录存储](../../../compiler/record_storage.xts) 及 [C ABI](../../../compiler/c_abi.xts) 对布局的处理。只放宽绑定器会漏掉这些环节。

**业务验收。** 设置搜索添加一个条目时只改一行数据，校验、键盘导航、鼠标选择与列表遍历都读取表长度。旧编号 19 应显式占据第 19 号槽，越界单独处理。窗口部分去掉两个平行的裸句柄数组，保留正确的窗口和画布拥有关系。初期仍可保留已有的 `Array<T, N>` 显式长度写法。

## 3　原生字符串的两个方向要分开设计

### XTS 把临时文本交给原生函数

```ts
declare fn readLen(borrow s: string): usize from "read_len";
fn label(s: string): usize {
  unsafe(() => { return readLen(s); });
}
```

建议把 `borrow` 作为原生形参的上下文关键字。它承诺被调用方在返回后不再引用输入内存，不保存地址、不安排延迟读取，也不经返回值或出参泄露别名。需要缓存时先复制。原生代码的承诺属于可信边界，普通声明仍按保守规则处理。`borrow` 只描述参数寿命，不能据此推断原生实现零分配、无副作用或安全可重入。

| Windows x64 release 对照 | 循环次数 | XTS `allocatedBytes` | 返回时 `heapUsed` |
| --- | ---: | ---: | ---: |
| 固定文本送给只读长度的 C 函数 | 10,000 | 0 | 0 |
| `i.toString() + "%"` 送给 XTS 函数读长度 | 10,000 | 0 | 0 |
| 同一动态文本送给 C 函数读长度 | 10,000 | 97,780 | 97,780 |
| 同一动态文本送给 C 函数读长度 | 1,000,000 | 13,777,780 | 13,777,780 |

两个版本的结果一致。每组都校验读取长度之和。动态文本经纯 XTS 调用时，`--explain-alloc` 报告 `string-join/local`。经普通原生调用时变成 `string-join/managed`。单独编译一个经真实 `xframe/graphics.label` 传入拼接文本的函数，同样得到 `managed`。该图形用例只读分配计划，未启动窗口。

这里测的是最小程序的 XTS 运行时计数。长循环样例记录的 GC 周期为 0，生成的 `main` 使用入口字符串分配区，退出清理见 [strings.c](../../../src/runtime/strings.c#L104)。数据反映入口存活期间的分配压力。现有应用的分配报告有 117 处 `string-result/managed`、117 处 `library-call/unknown` 和 47 处 `native-call/unknown`，没有上述 `string-join` 站点。这些是静态分类，不能直接推算真实应用的内存增长，也不足以判定应用泄漏。

**实现建议**

- [text_borrow.analyze](../../../compiler/text_borrow.xts#L33) 当前遇到 `unsafe` 就保守退出。先识别只转发到已声明借用参数的同步薄包装，沿普通 XTS 参数及不可变别名传播。保留对未知调用、写入外部字段、捕获、异步挂起和指针逃逸的拒绝。不能仅删除 `unsafe` 判断。
- 复用 [现有短期字符串存储](../../../compiler/codegen.xts#L1473) 和 [分配报告](../../../compiler/allocation_report.xts)。短文本走已有的 64 个 UTF-16 码元内联槽，长文本用可在最后使用点或作用域结束时回收的存储。同步修改声明摘要、跨模块重检及 `--emit=decl`，不能在导入后丢失借用信息。原生 C 调用约定保持不变。
- 首批审计对象为 `xframe/src/win/graphics.xts:28–30`。`win/drawing.inc:148–168,176–199` 的文字布局缓存会复制输入，`win/graphics.c:233–238` 的字体名也有复制。分别核对原生函数的全部路径后再加标记。
- 验收先用 `ffi-borrow`，让短文本 1 万次调用的 `allocatedBytes` 为 0。再覆盖 64 与 65 码元、两个连续参数、同一值同时传给未知原生函数，以及跨模块包装。长文本允许临时分配，要求活跃存储有界。未标记的函数保持保守行为。

### 原生宿主把借来的文本交给 XTS

`xmediabar/src/host.xts:43–49` 通过 `Ptr<string>` 接收数据，再以普通 `string` 返回。`native/bridge.cpp:53–56` 将内容保存在 `native/app.hpp:160` 的队列，`native/app.cpp:315–317` 在下一轮 `step` 清空。现有注释规定只在本轮使用，普通 `string` 类型无法表达这个期限。`host.xts:62–80` 处理的图片指针也有类似约束。

先把长期持有的数据改为显式复制或由调用方提供存储。若需要零复制，再设计受作用域约束的借用视图，让越过下一帧、存入长寿命对象或被异步捕获的值无法通过检查。`Ptr<string>` 出参能生成 C 只证明签名可用。**不要为了消除出参就直接开放原生返回托管 `string`。** 设计与 [ADR 0009](../../adr/0009-static-ownership-and-string-returns.md) 对齐。

## 4　补普通值分派，继续保留判别联合的穷尽检查

```ts
fn page(key: string): i32 {
  switch (key) {
    case "lyrics": { return 2; }
    case "media":  { return 1; }
    default:       { return 0; }
  }
}
```

`switch (e.kind)` 的判别联合对照通过。普通 `string`、`i32` 和函数调用结果都报 `invalid_switch_selector`。建议先支持整数，再支持字符串。选择表达式只求值一次。分支沿用块和无贯穿规则，标签必须是同类型编译期常量，拒绝重复值、越界和多余的 `default`。普通值没有 `default` 时保留未匹配的控制流。判别联合继续做穷尽性检查、分支收窄和必然返回分析。

入口见 [parser.parseSwitchCase](../../../compiler/parser.xts#L1275)、[typecheck.validateSwitchSelector](../../../compiler/typecheck.xts#L3724)、[codegen.emitSwitch](../../../compiler/codegen.xts#L3494)。字符串第一版可直接按内容比较，先保证语义。是否需要专门优化分派由实际测量决定。

## 5　后续工具链与语法

| 建议 | 依据和边界 |
| --- | --- |
| 生成原生导入端的 C 头文件 | v111.1 对真实应用执行 `--emit=c` 有 20 个 `xmb_*` 导入，`--emit=header` 有 0 个。现有头文件服务于导出。可增加单独的导入头输出，按真实链接名去重并拒绝签名冲突。复用 [printLayouts](../../../compiler/c_abi.xts#L750) 和 [printInterface](../../../compiler/c_abi.xts#L846)，用 C 和 C++ 编译调用方与实现方，覆盖字段偏移、对齐、字符串长度单位、调用约定及 Windows 的 `wchar_t` 适配。 |
| `+=`、`-=`、`\|=`，随后考虑 `?:` | 应用有 33 处形如 `x = x + …` 的重复左值写法。`x++` 已支持，复合赋值被拒绝。复用 [prepareTarget](../../../compiler/codegen.xts#L2953) 让 `a[next()] += f()` 的地址仅计算一次，保留边界、溢出和求值顺序。`?:` 只执行选中的分支。 |
| 十六进制、二进制常量 | `0xff`、`0b11` 当前解析失败。可从 [lexer.scanNumber](../../../compiler/lexer.xts#L135) 和常量转换入手。按目标整型做范围检查，便于表示颜色和样式标志。 |
| 小范围的数值便利性 | 应用有 134 处 `as f32`。先在 XFrame 统一尺寸换算、颜色和字体样式辅助函数，保留显式精度损失。数组索引首选 `usize` 遍历。若接收 `i32` 下标，先检查负数，再检查上界，不能静默转换负值。 |
| 枚举、字面量联合、默认参数、`defer`、64 位整数 | 这些写法在本轮对应探针中均未通过。可选参数与重载已有正例，枚举先从稳定编号的实际需要决定。`i64`、`u64` 可在时间戳等场景单列评估。窗口跨帧存活，`defer` 不能代替所有权设计，沿用 [ADR 0008](../../adr/0008-resource-lifetime-and-error.md) 的成功获取、提前关闭、责任转移规则。 |

## 现在就能收回的应用复杂度

**把事件打包改成固定布局记录。** `native/shell.cpp:348–349` 把滑块编号与比例按 10001 打包，`actions.xts:40–41` 再除和取模。`native/settings_input.cpp:66` 按 3 打包拖动位置，`native/actions.cpp:274` 依赖同一约定。`actions.xts:166` 还用 −10000 代表切换。不同事件借同一个整数传值，协议容易分叉。

[可运行的 XTS 示例](event.xts) 与 [配套 C 端](events.c) 用四个 `i32` 分别保存种类、视图和两个载荷字段，C 通过 `Ptr<Wire>` 输出，XTS 转成 `range`、`move`、`toggle`、`unknown` 四种判别联合。两版均已编译、链接并执行，四种输入及队列结束全部通过，运行时堆分配计数为 0。真实接入时先校验视图、滑块范围、来源索引和协议版本，保留未知事件的处理。示例没有修改应用，也没有让联合本身跨 C ABI。

**分层建议遵循 [ADR 0010](../../adr/0010-xframe.md)。**

- `xtsc` 负责值比较、常量、数组布局、分派、借用检查和 ABI 工具。
- `std` 沿用通用字符串、容器、数学、文件等能力。本轮建议不增加图形、播放器或 Windows 专用模块。
- XFrame 负责窗口、画布、排版、图形资源和平台扩展。`graphics.label` 参数过长可以先用 XTS 记录和重载包装。`xframe/win/overlay` 继续承接 Windows 专用句柄和覆盖层。其他平台根据后端能力提供独立实现。
- XMediaBar 负责播放器判定、歌词匹配策略、设置表和交互。WinRT/SMTC、WASAPI、Explorer 任务栏集成等可以继续放原生适配层。C++ 行数包含平台绑定与测试，不能据此推断语言缺口数量。
- 本地包已在 v111.1 可用。`--locked --release --check` 通过真实应用，v108 直接检查会报 `unknown_package`。`xmediabar/tools/LegacyXts.ps1` 属于旧编译器兼容路径。团队统一到新版本后，可另行移除兼容脚本。

## 复测与交付条件

这份清单未改动编译器、标准库、XFrame 或 XMediaBar。探针使用 Node.js 内置模块和 Windows x64 自举编译器，结果写入 `target/xmediabar-language/<本次目录>/`。用下面的命令从 `xtsc` 根目录运行。改完语言后将 `$cc` 指向新生成的 stage2。

```powershell
$cc = (Resolve-Path -LiteralPath ./dist/xtsc-windows-x64-v112/stage2/xtsc.exe).Path
$review = './docs/reviews/xmediabar-language'

# 记录当前能力。通过的本地用例会实际运行，原生声明先生成 C。
node "$review/check.mjs" $cc

# 可分别执行。指定的能力仍缺失时返回非零退出码。
node "$review/check.mjs" $cc ffi-check
node "$review/check.mjs" $cc string-eq string-ne string-strict string-strict-ne string-literal string-dynamic string-value
node "$review/check.mjs" $cc const-scalar export-const const-table const-string-table array-const-size array-infer-size
node "$review/check.mjs" $cc array-record array-record-write array-win array-entry array-point-slice array-entry-table
node "$review/check.mjs" $cc array-nullable-win array-optional-slot
node "$review/check.mjs" $cc ffi-borrow
node "$review/check.mjs" $cc switch-i32 switch-string switch-expression

# 可选。需要同级应用仓库及其 xts.json 声明的 XFrame，使用支持本地包的版本。
node "$review/project.mjs" $cc ../xmediabar
```

[check.mjs](check.mjs) 按 [cases.mjs](cases.mjs) 逐项生成独立样例。`export-const` 通过后额外编译一个跨模块引用。`results.json` 保存编译器 SHA-256、各阶段结果、诊断位置、事件测试和分配计数。无额外参数时，现有正例失败或已通过编译的程序运行失败都会报错。`ffi-check` 要求普通检查提前拒绝非法签名。`ffi-borrow` 在新语法通过后会追加运行短文本零分配测试。拟议语法未定稿，决定采用其他拼写时同步替换用例。

[project.mjs](project.mjs) 只读分析指定应用，编译真实入口、生成导入统计和分配计划，再单独运行场景名对照。它依赖本次 `scenes.name` 的分支写法，迁成表后应把对照组改为固定测试数据。它不启动桌面组件，不读取播放器会话。

| 实测 stage2 | SHA-256 前 16 位 | 检查拒绝 | 检查通过后构建拒绝 | 成功生成 C 的原生用例 | 成功运行的本地用例 |
| --- | --- | ---: | ---: | ---: | ---: |
| v108 | `BE2C55AFC5F8568C` | 43 | 1 | 6 | 18 |
| v111.1 | `BCB11EACDDAF84DC` | 43 | 1 | 6 | 18 |
| v112 | `781510CDFE9C0F07` | 37 | 0 | 6 | 25 |

每版 68 项，另外单独运行了事件往返和 4 组文本分配实验。多项用例会命中同一个限制，不能把 43 个拒绝计成 43 个缺陷。源码定位参考本地 `e830ca6` 基线及工作区改动，版本结论以实际运行的二进制为准。未对其他平台、自举新功能或真实播放器长时间运行做验收。

### 修改语言时建议保留的三道验证

1. 用旧语法编写第一阶段编译器改动，等既有种子能产出支持新语法的编译器后，再把新语法用于编译器自身。复验自举、增量检查和全量构建的一致性。
2. 给每个新能力同时补成功、拒绝和运行时边界用例，覆盖普通检查、编辑器检查、生成 C、调试和优化构建。涉及导入导出的改动另测模块摘要和缓存失效。
3. 在 XFrame、XMediaBar 分别迁移一个真实调用点后跑原有回归。先比较设置搜索及事件结果，再核验窗口释放、任务栏、灵动岛、底部居中与播放器和歌词来源分离的行为。
