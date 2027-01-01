# 从 XMediaBar 看 XTS 需要补的语言能力

2027-01-01 · Windows x64 · 初测 XMediaBar 0.1.7-dev · 复测 0.1.10-dev · XFrame 0.2.0-dev

**Windows v116 进度**　原生签名检查、字符串比较、模块常量、记录表、原生字符串参数借用以及整数和字符串 `switch` 已交付。68 项用例中，44 项运行通过，7 项生成 C，17 项在检查阶段被拒绝，0 项在构建阶段失败。下一轮的表达式工作见[路线图](../../roadmap.md)。

[v116 验收记录](../../../bootstrap/results/2027-01-01-windows-x64-v116.json)包含 31 个场景输入和 954 组动作输入的分派对照。下文保留早期观察和原始验收条件，最新语言边界以[规范](../../spec.md)为准。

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
