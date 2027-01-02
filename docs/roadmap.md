# XTS 路线图

更新于 2027-01-02。当前基线为 [macOS arm64 v104-r1 和 Windows x64 v121](status.md#当前自举包和复现)。以下排期以原生 XTS 为主，轻量 FaaS 待设计评审，TypeScript 迁移继续暂缓。

## 优先级与依赖

按 [ADR 0010](adr/0010-xframe.md) 将后续可复用的图形接口放在独立框架 XFrame 中。`std.math` 保留，`std.window` 继续兼容。下表 v110–v112 的图形工作由 XFrame 承接，xtsc 负责通用外部包、原生依赖和必要的编译器改进。两个项目独立版本化。

**Windows v114 已支持记录数组、只读切片、静态表和可空槽位。** [验收记录](../bootstrap/results/2027-01-01-windows-x64-v114.json)包含 XMediaBar 的 41 条搜索配置、XFrame 的 9 个隐藏窗口和独立计时。标题匹配性能接近，读取元数据和更新完整槽位仍有额外成本。后续按真实热点决定是否优化布局。

**Windows v115 已支持同步原生字符串参数 `borrow`。** [同一 C 函数的对照](../bootstrap/results/2027-01-01-windows-x64-v115.json)覆盖 1 万和 100 万次动态文本读取。两组的 XTS 累计分配均降至 0 B。原生实现仍须遵守[参数寿命约定](spec.md#原生字符串参数借用)。XFrame 隐藏窗口验证只在临时副本中标注了三个接口。

**Windows v116 已支持整数和字符串 `switch`。** [分派规则](spec.md#整数和字符串-switch)覆盖常量标签、默认路径和循环控制。[验收记录](../bootstrap/results/2027-01-01-windows-x64-v116.json)包含 31 个场景输入、954 组动作输入、整程序与分模块计时，以及 XMediaBar 临时迁移副本的原生链接。

**Windows v116.1 已缓存外部 C 对象。** [XMediaBar 编译基准](../bench/xmediabar_build.py)在迁移后的项目上复测 10 轮，单函数修改中位数从 1,140 降至 764 毫秒，无改动从 986 降至 640 毫秒。[分组计时](../bootstrap/results/2027-01-01-windows-x64-v116-1.json)另记录了两份项目快照、不同负载下的编译和完整构建脚本耗时。

**Windows v116.2-r1 已支持分模块 EXE 复用。** [与 v116.1 同期对照](../bootstrap/results/2027-01-01-windows-x64-v116-2.json)使用固定的 XMediaBar 0.1.12-dev 输入，12 轮无改动构建中位数从 951 降至 524 毫秒，单函数修改从 1,115 降至 891 毫秒。两项仍高于 100 和 500 毫秒的目标。52 模块公开布局修改从 552 增至 586 毫秒，需要继续跟踪缓存未命中的开销。

**Windows v117 已支持复合赋值、条件表达式、两种整数进制和静态多行文本。** [语言规则](spec.md#复合赋值条件表达式和整数进制)和[回归脚本](../bootstrap/verify_expressions.py)覆盖左值求值一次、分支收窄、整数陷阱和字符串存储。XMediaBar 的隔离副本改写了 31 处重复赋值。布局函数在 1,048,576 组输入下的 8 个字段完全一致，迁移前后 162 张 PNG 逐文件相同。[实测记录](../bootstrap/results/2027-01-01-windows-x64-v117.json)

**Windows v118 已支持原生导入头文件。** [生成规则](spec.md#原生导入头文件)覆盖完整模块图、链接名前缀、签名冲突和借用说明。[C/C++ 回归](../bootstrap/verify_import_header.py)与 [XMediaBar 适配](reviews/xmediabar-language/README.md#v118-开发观察)已通过。0.1.13-beta 和 0.1.14-beta 两份独立快照的 20 个宿主接口一致，分别通过 162 和 163 张图像的逐文件对照。[验收记录](../bootstrap/results/2027-01-01-windows-x64-v118.json)

**Windows v119 已验证可变短字符串的局部存储复用。** 在[原始对照](reviews/xmediabar-language/README.md#v119-开发观察)中，普通重赋值和 `+=` 各运行 100 万次，累计 XTS 堆分配从 13,777,780 B 降至 0 B。逐字符验证的[性能测试](../bench/mutable_text.py)另测了循环外声明、超过 64 个 UTF-16 码元的替换及进程峰值。XMediaBar 两版的交互和渲染已是 0 B，未测得应用层的分配收益。[验收记录](../bootstrap/results/2027-01-02-windows-x64-v119.json)

**Windows v120 已支持[只读原生指针和不透明地址](spec.md#只读原生指针)。** [C11、C++20 和 DLL 验收](../bootstrap/verify_readonly_pointer.py)覆盖只读参数和返回、偏移、嵌套限定及签名变更。XMediaBar 和 XFrame 的[隔离迁移](reviews/xmediabar-language/README.md#v120-开发观察)保留了 C++ 像素接口的 `const`，修正了一处图层测试声明。普通指针与只读指针读取 16,777,216 个像素的两份程序在相同构建模式下生成相同的 PE。[验收记录](../bootstrap/results/2027-01-02-windows-x64-v120.json)

**Windows v121 已支持[原生字符串返回](spec.md#原生字符串返回)。** `declare fn caption(): copy string` 在返回时将宿主的 UTF-16 视图复制为 XTS 字符串。未标注的原生 `string` 返回仍被拒绝。XMediaBar 0.1.16-beta 的[隔离迁移](reviews/xmediabar-language/README.md#v121-开发观察)只需一个宿主暂存字符串。342 步交互和 190 张 PNG 测试均未发生 XTS 堆分配。[验收记录](../bootstrap/results/2027-01-02-windows-x64-v121.json)

**下一步建议评审 [GitHub 依赖、共享缓存与多版本](adr/0011-github-packages.md)。** 先在本地目录验证依赖边、锁格式、类型隔离和原生包冲突，再接入远程提交、共享缓存、源码树校验和离线导出。保持现有 `path` 工作流。

**后续字符串优化按实际使用排期。** [读取实验](reviews/xmediabar-language/README.md#原生读取性能)中，10 万次 65 码元的复制累计分配 13 MB，作用域退出后归零。先结合真实长文本的长度分布评估局部溢出块复用，保留跨分支、循环回边和旧值别名的反例。继续评估最后一次读取早于下一次写入的别名和连续追加的长度上界。

**候选 · 异步字符串局部变量。** `const s = read(); await std.os.sleep(1); std.println(s);` 在 `read` 是普通同步函数或原生包装时都报 `unsupported_async_local`。捕获字符串的同步闭包可跨挂起。若扩展直接写法，需证明帧内字符串在暂停、恢复、失败和提前退出路径上的归属，验证多轮 GC 后内容不变及任务结束后的释放。[阶段对照](reviews/xmediabar-language/README.md#v121-开发观察)

按 [ADR 0009](adr/0009-static-ownership-and-string-returns.md) 继续记录复制、释放与分配成本。图形侧保留与 Godot MultiMesh 的同场景对照。

v106–v108 已具备[条件编译、图形数学和窗口输入](graphics.md)。v108.1 和 v109 使用 v108 自举包完成了与 C++、Godot GDScript 和 C# 的[游戏 CPU 基准](performance-v108-1.md)及 [D3D11 首帧](graphics.md#d3d11-首帧)。v110–v111 的图形代码和验收记录由 XFrame 独立维护。早期性能检查使用 [v108-r1 窗口修复](../bootstrap/README.md#windows-v108-r1)。显式列式布局与 SIMD 实验保留，结合实测差距排期。长期目标仍是让 XTS 独立完成模型推理和训练。以逐个迁移真实工作负载衡量对 PyTorch 的替代程度。自主算子要求团队能用 XTS 定义、编译、调度和验证新计算，且核心路径能脱离 Python、PyTorch 和第三方算子库运行。平台驱动与设备编译工具链仍是外部依赖。

v104 已交付[字节集合位图](adr/0005-collections.md#v104-字节集合的位图布局)。v105 已在 macOS arm64 和 Windows x64 完成[有界整数容器实验](adr/0005-collections.md#v105-有界整数容器实验)。Windows 已用[真实调用记录](adr/0005-collections.md#编译器调用点反向索引)验证显式 DenseMap。此例优先用已有的连续编号和专用数组，直接按源码偏移建表时优先用 Map。DenseMap 保留为实验，SparseSet 留给需要频繁遍历和交换删除的场景。恢复布局实验时，比较同一批记录在 AoS 与显式 SoA 布局下的访问和转换成本。[轻量 FaaS F0](#faas-lite) 等待设计评审，[计算 G0](#compute-roadmap) 独立排期。通用编译器、标准库、自举和普通程序不要求安装 GPU SDK。

| 建议阶段 | 交付内容 | 通过条件 |
| --- | --- | --- |
| v100 已验收 | [函数和回调类型的 `nogc` 契约](spec.md#nogc-函数与回调契约) | 普通模式也检查声明体和传参，拒绝可能触发 GC 的实现，错误指向违规调用。 |
| v101 已验收 | [按需推导与跨模块标量函数摘要](spec.md#nogc-函数与回调契约) | 覆盖递归调用组、静态泛型实例和匿名函数。修改函数体导致效果变化时，增量与完整检查一致。 |
| v102 已验收 | HTTP 字段借用与回调验证 | [字段视图](../examples/http-views.xts)与[直接读取整数](../examples/http-numbers.xts)通过 `--no-gc`。逐个调用点验证同步访问者，未知目标和切片逃逸仍拒绝。 |
| v103 已验收 | [流式 HTTP 请求体](../examples/http-stream-server.xts) | 定长与 chunked 均可按块消费。验证暂停背压、断连、超限、单次收尾和连接复用。[实测数据](../bootstrap/results/2026-12-29-macos-arm64-v103.json) |
| v104 已验收 | [`Set<u8>` 位图](../examples/byte-set.xts) | 8 组非遍历负载快 1.69–12.29 倍，1 KiB 分块去重快 5.33 倍。需要遍历时保留原布局。普通构建空对象增加 8 字节。[测量数据](../bootstrap/results/2026-12-29-macos-arm64-v104.json) |
| v105 原型已测 | 显式 DenseMap 和 SparseSet，公开接口待定 | 两端使用相同的 14 组输入。16,384 个键、密度 50% 时，半命中查询相对紧凑哈希在 [macOS](../bootstrap/results/2026-12-29-macos-arm64-v105-layouts.json) 分别快 4.43 和 5.82 倍，在 [Windows](../bootstrap/results/2026-12-31-windows-x64-v105-layouts.json) 分别快 4.74 和 3.22 倍。键域大且分散时，首建和内存代价高。 |
| v105 Windows 负载已测 | [调用点反向索引](../bootstrap/README.md#v105-调用点反向索引)与[原型边界](adr/0005-collections.md#原型边界) | 同一批 11,577 条调用记录，3 种键、3 种布局的前驱和链头逐项一致。两代均通过越界和分配失败验证。[实测数据](../bootstrap/results/2026-12-31-windows-x64-v105-references.json) |
| v106 Windows 已验收 | [`when` 条件编译](spec.md#when-条件编译)、目标预定义和自定义 feature | [两代测试](../bootstrap/verify_when.py)覆盖模块与局部选择、未选中导入、模式切换、缓存、诊断和编辑器查询。 |
| v107 Windows 已验收 | [`f32`、向量与矩阵](graphics.md#在-cpu-上变换坐标) | [数值及 ABI 测试](../bootstrap/verify_graphics_math.py)核对舍入、数组、泛型、C 互调、相机和投影。变换示例通过 `--no-alloc`。 |
| v108 Windows 已验收 | [`window` 窗口、消息循环与键鼠输入](../examples/window.xts) | [原生测试](../bootstrap/verify_window.py)覆盖可见性、尺寸、焦点、按键、文本、鼠标、多窗口与关闭。此阶段不要求 GPU。 |
| v108.1 Windows 已测 | [XTS、C++、Godot GDScript 和 C#](performance-v108-1.md) | 叉积、仿射变换、位置更新、成对球体检测和对象分配共 8 组负载。每轮校验全部输出，分别记录中位数、P95 和进程峰值工作集。[复现命令](../bootstrap/README.md#windows-v1081-游戏-cpu-基准) |
| v109 Windows 已验收 | [D3D11 首个渲染示例](../examples/d3d11/main.xts) | 通过 `window.nativeHandle`、`math` 和示例专用桥接代码，在硬件和 WARP 上实测清屏、变换、显示、缩放、最小化恢复与重建。[逐帧验收](../bootstrap/README.md#windows-v109-d3d11) |
| v110 XFrame Windows 已验收 | [D3D11 顶点缓冲区、着色器、RGBA8 纹理与深度测试](graphics.md#xframe-图形资源) | 硬件和 WARP 分别回读 13 帧，逐字节检查采样、更新、失败回退、遮挡和重建。双窗口与跨线程检查通过，每轮跟踪的 26 个原生对象都已释放。 |
| v111 XFrame Windows 已验收 | [批量绘制和实例化](graphics.md#xframe-批量绘制) | 同一组网格和变换分别走三条路径。两代编译器在硬件和 WARP 上每组精确核对 60 帧、绘制次数和上传量。分别计时 CPU 准备、提交与 GPU 区间。16,384 个动态方块用实例化提交一次，实例流 768 KiB，静态复用时无需重传。 |
| v111.1 Windows 已验收 | [跨模块记录构造](graphics.md#跨模块构造成本) | 同一 XFrame 场景中，分模块 Release 填充 16,384 个实例的中位数从 497.70 降至 323.45 微秒。直接写字段为 321.60 微秒。核对矩阵字节、回调语义、目标文件和缓存依赖。 |
| v111.1 Windows 已验收 | [本地包管理](packages.md) | 通过 `xts.json` 声明公开入口、相对路径、精确版本和按需原生链接项。支持增删、查看依赖、锁定及只读检查。XFrame 作为独立依赖通过两代编译器的 12 次外部应用验证。 |
| v112 Windows 已验收 | [字符串比较](spec.md#22-数值和字符串)与[原生导入检查](../bootstrap/verify_native_imports.py) | 四个相等运算符按 UTF-16 内容比较，保持求值顺序。1 万次动态标签比较使用 `==` 后，整程序和分模块的 XTS 堆分配均由 97,780 B 降至 0 B。未使用的无效原生声明在单次检查、常驻检查和构建中报告相同错误。[验证记录](../bootstrap/results/2027-01-01-windows-x64-v112.json) |
| v113 Windows 已验收 | [模块级 `const` 和 `export const`](spec.md#模块常量与定长数组) | 数值、布尔和字符串支持具名及命名空间导入。局部常量和导出常量可确定数组长度。修改导出值后，检查服务、整程序和分模块构建均验证了变更和回退。[回归](../bootstrap/verify_constants.py) · [基准](../bench/module_constants.py) · [记录](../bootstrap/results/2027-01-01-windows-x64-v113.json) |
| v114 Windows 已验收 | [记录数组、切片与静态表](spec.md#模块常量与定长数组) | [按值读写、长度推导和缓存](../bootstrap/verify_arrays.py)通过。41 条记录的 205 个字段及编号边界一致。两代编译器实测[隐藏窗口槽位](../bootstrap/verify_window_slots.py)的中途失败、休眠重建和逆序关闭。 |
| v115 Windows 已验收 | [原生字符串参数 `borrow`](spec.md#原生字符串参数借用) | [借用回归](../bootstrap/verify_native_borrow.py)覆盖参数寿命、跨模块转发、生成声明及增量缓存。[同一 C 函数计时](../bench/native_borrow.py)与[隐藏窗口文字绘制](../bootstrap/verify_window_text.py)分别核对 CPU 耗时、XTS 分配和缓存内容。 |
| v116 Windows 已验收 | [整数与字符串 `switch`](spec.md#整数和字符串-switch) | [分派验证](../bootstrap/verify_value_switch.py)覆盖重复值、整数边界和异步恢复。[应用对照](../bootstrap/verify_value_routes.py)记录场景选择和动作调用。 |
| v116.1 Windows 已验收 | [原生 C 对象缓存](../bootstrap/README.md#windows-v1161) | [缓存专项](../bootstrap/verify_windows_cache.py)覆盖直接和包内输入、头文件变化、损坏修复、并发发布和 DLL 调用。 |
| v116.2-r1 Windows 已验收 | [分模块 EXE 复用](../bootstrap/README.md#windows-v1162) | 依赖内容、库顺序、工具链和缓存映像都经过校验。r1 保留相同的输出文件，覆盖等长同时间戳修改、配套头文件修复、并发发布与失败回滚。 |
| v117 Windows 已验收 | [常用表达式和模块多行常量](spec.md#复合赋值条件表达式和整数进制) | [四类新写法](../examples/expressions.xts)已在整程序和分模块模式下验证。XFrame 临时副本的 700 字节默认着色器改为跨模块常量，WARP 检查通过。 |
| v118 Windows 已验收 | [原生导入头文件](spec.md#原生导入头文件) | 支持按真实链接名筛选、去重和借用标记，冲突时报告两处声明。[跨语言测试](../bootstrap/verify_import_header.py)与两份 XMediaBar 宿主验证通过。 |
| v119 Windows 已验收 | [可变局部字符串](spec.md#可变局部字符串) | [专项](../bootstrap/verify_mutable_text.py)覆盖普通重赋值、`+=`、自引用、别名、超长替换、控制流、缓存和异步诊断。 |
| v120 Windows 已验收 | [只读原生指针](spec.md#只读原生指针) | `ReadonlyPtr<T>`、`Ptr<void>` 和 `ReadonlyPtr<void>`，逐层校验 C/C++ 签名。XMediaBar 0.1.15-beta 隔离副本的 342 步交互与 190 张 PNG 对照通过。 |
| v121 Windows 已验收 | [原生字符串返回](spec.md#原生字符串返回) | `copy string` 即时复制、调用方存储、局部快照、跨挂起存活和 [C/C++ 回归](../bootstrap/verify_native_return.py)。 |
| 后续包管理建议 | [GitHub 包与共享缓存](adr/0011-github-packages.md) | 先以本地目录验证多版本、别名和原生冲突。再验证完整提交、JSON 锁、源码树 SHA-256 与跨项目复用。保留可编辑路径和随项目离线分发。 |
| XFrame v112 建议 | Godot MultiMesh 对照 | 固定场景、分辨率、可见实例、材质、画质和垂直同步设置，分别测 CPU 提交与 GPU 帧耗时。 |
| 布局实验候选 | 显式 SoA、SIMD 和受限的布局选择 | 先复核[连续访问的向量化限制](performance-v108-1.md#进一步检查变换循环)。单列扫描、全记录访问、随机访问分别与 AoS 比较。指针、别名、切片和 ABI 行为保持一致后才考虑自动选择。 |

### 效果与布局的约束

- `nogc fn` 和 `visit: nogc (value: T) => void` 为 v100 语法。调用方可依赖已验证的签名。实现方即使没有开启全局 `--no-gc` 也必须兑现声明。v101 可以按需验证同步具名函数、箭头和未标注的局部 `const` 别名，未知原生实现和无法验证的函数值仍被拒绝。公开契约变化必须使依赖它的缓存失效。
- 无动态分配的函数可满足无追踪 GC 约束，反向不成立。单独检查闭包创建、捕获和借用逃逸。允许确定性释放的动态内存。保留 `--no-alloc` 作为[嵌入式等特化场景](#ownership-profiles)的可选检查。
- 采用 ECS 常用的数据布局技术，普通容器无需加入 [ECS world](#ecs-world)。256 个 `u8` 值的成员位图只需 32 字节，插入顺序和容器元数据另计。现有 Map/Set 保留共享别名、插入顺序、删除再插入和遍历中修改的语义。交换删除仅用于明确无序的容器。稀疏大键必须限制索引内存。
- 优先让显式 SoA 和张量共用连续的标量存储、对齐与借用规则。已暴露地址、固定布局或连续记录 `Slice<T>` 的对象不得静默改列式存储。需要转换时明确记录复制成本。

<a id="faas-lite"></a>

## 轻量 FaaS 与调用生命周期

**当前只讨论设计，F0 暂不实施。** 第一版面向同一信任域的原生 AOT 函数。一个常驻宿主复用代码、事件循环和有界线程池，每次调用只建立必要的状态。普通 CLI、库和自举继续按需链接。下表是计划，v104 尚未实现调用隔离。详见 [ADR 0002](adr/0002-faas-runtime-isolation.md)。

| 阶段 | 并行节点 | 最小交付与验收 |
| --- | --- | --- |
| F0 调用边界 | 设计评审后 | 先用内存输入输出和定时器执行两个交错的异步调用。验证身份、日志、截止时间和结果各自独立，取消一个不影响另一个。无宿主构建不引入调用表、额外线程或每次函数调用的上下文查询。 |
| F1 资源归属 | F0 验收后 | 子任务、日志、句柄、内存和待完成操作归属调用。验证跨线程恢复、预算耗尽、提前返回、重复取消及旧完成事件晚于槽位复用。运行结束后活动资源计数恢复基线。 |
| F2 流式接入 | v103 | HTTP 适配器把一条消息映射到一次调用。同一长连接先后两次请求不可复用调用权限或取消状态。对慢上传、超限、断连与响应背压做回环测试，按实际持有的字节记账。 |
| F3 共享池与密度 | F1 后可独立压测，F2 后补真实 HTTP | 按调用组限制准入、公平调度和待完成 I/O。Linux 4 核配额下先测 1、100、1000、10000 个挂起定时器调用，目标运行时工作线程至多 8 个，另报进程总线程。验证队列有界、过载拒绝和负载撤销后回收。 |
| F4 不互信代码 | 单独评审和验收 | 分开验证受限 Wasm 实例与 Linux 隔离进程。Agent sandbox 需要独立故障边界、权限和配额测试。缺少隔离条件时拒绝部署，不回退到共享原生进程。 |

### 现在就要遵守的接口约束

- **效果检查与授权分离。** v100 的 `nogc` 只约束追踪回收。文件、网络、进程、环境、原生调用和 GPU 使用权由宿主策略控制，不通过函数名、请求头或类型标注授予。F0 只验证受信函数生命周期，不承诺拦截任意原生代码。
- **异步资源有明确所有者。** 新增 I/O、任务和 G2 设备提交时，写清归属、预算、完成凭据和取消后的清理路径。等待者取消后，操作结束前仍由宿主持有资源并计费。共享模型权重等长期资源由宿主显式提供，调用临时数据不能悄悄变成全局状态。
- **轻量程度要能测量。** 使用相同 Release handler 对照普通常驻入口与轻量宿主。分别测产物及依赖大小、拉取和解包、启动至首次响应、热调用 p50/p95/p99、吞吐、CPU、峰值 RSS、句柄和线程数。按各档稳定 RSS 与空闲基线的差值计算每个挂起调用的增量，另报回收后残留。先建立基线，再决定池化和预热策略。

<a id="compute-roadmap"></a>

## GPU、自主算子与模型框架

### 最先交付的可运行示例

第一条路径用同一份 FP32 输入在 CPU 和 macOS Metal 上计算向量加法，再做二维矩阵乘法。结果回读逐项核对，并测出设备常驻和每次往返两种场景的盈亏平衡点。第一版允许用小型 C ABI 适配层和手写设备内核验证资源生命周期。只有 G3 的 XTS 内核通过验收后才标记为具备自主算子能力。

| 阶段 | 依赖与交付 | 可复现的退出条件 |
| --- | --- | --- |
| G0 数值和工具链 | 复用 v107 的 `f32` 和显式转换，补齐 FP32 缓冲区、CPU 参考程序和设备能力探针。 | CPU 无 GPU 环境可独立验证。检查宿主、设备、SDK、着色器编译和最小提交。缺设备或工具时明确报告未验证。 |
| G1 同步设备执行 | 依赖 G0。先提供设备、队列、缓冲区、上传、执行、等待、读回和释放。先做 Metal，保留 Linux CUDA 实现空间。 | XTS 程序跑通向量加法与矩阵乘法，验证空输入、非整块尾部、非方阵、错误尺寸和资源释放。强制 GPU 时禁止静默回退。 |
| G2 张量与异步生命周期 | CPU 张量可从 G0 启动，设备提交依赖 G1。定义类型、形状、步长、偏移、设备和共享存储。 | 视图、转置、广播、显式连续化与 CPU 对照。跨队列依赖、取消、设备失败和提前返回均不提前释放或重复释放。 |
| G3 自主算子 | 依赖 G1 的执行接口和 G2 的存储契约。建立 XTS 受限内核子集、设备中间表示、算子注册和后端生成。 | 用户在编译器仓库外添加一个融合偏置与 ReLU 的算子，自行定义形状规则、CPU 参考和 XTS 内核。无需修改编译器或手写平台代码即可在设备运行。再以归约和分块矩阵乘法验证共享存储与同步。 |
| G4 模型推理 | 依赖 G2–G3。先支持即时执行、参数加载、线性层、激活、归约与稳定 softmax。 | 固定权重和输入运行两层 MLP，逐层对照参考输出。再迁移小型 Transformer 推理，覆盖嵌入、归一化、注意力及 KV 缓存。独立进程无需安装 Python 或 PyTorch。 |
| G5 单设备训练 | 依赖 G4 的算子及张量。实现反向自动微分、梯度累加、损失、SGD、AdamW、数据批处理和检查点。 | 自定义算子可注册反向规则。小张量梯度通过有限差分与参考对照，覆盖共享参数和广播。固定随机种子训练 MLP，比较损失、梯度和参数更新。中途保存再恢复，与连续训练对照。 |
| G6 生产迁移 | 依赖 G4 或 G5 的目标工作负载。补 Linux CUDA 后端、跨设备一致性和模型部署。根据剖析结果选择融合、内存复用、混合精度和多卡训练。 | 对每个模型分别验收推理、训练、恢复、依赖、性能及资源上限。第二个 GPU 后端复用同一 XTS 算子源码与测试。多卡另验通信、同步和故障恢复。 |

### 必须先确定的边界

1. **数值。** [现有 number](spec.md) 保持 binary64。v107 已提供语言级 `f32`。张量存储可显式选择 FP32，设备侧仍需定义舍入、非有限值、累加精度和乘加融合策略。形状乘积和字节偏移必须检查溢出。静态泛型特化元素类型，批大小等运行时维度不默认逐值编译。
2. **所有权。** 设备存储由宿主持有，视图共享底层所有者。异步提交必须持有输入、输出和临时存储直到设备完成。短期 Slice、请求区和栈地址只能同步借用，异步时需复制或转移所有权。取消等待不表示设备已停止。显式记录拷贝、同步与显存峰值。
3. **内核约束。** `nogc` 只说明追踪回收需求。设备端另验可调用函数、地址空间、线程索引、边界、屏障和可写别名。首版拒绝宿主 I/O、任意 FFI、递归、堆分配及无法证明安全的捕获。内核缓存按源码依赖、后端、目标设备能力、工具链和数值选项隔离。
4. **独立性。** PyTorch 可在隔离的对照环境生成固定输入、权重、输出和梯度。第三方库可作为基准或可选加速路径。验收自主实现时关闭外部算子并核对实际执行后端。默认先迁移模型行为，暂不承诺 Python API、文件格式及整个生态的兼容性。

### 计算验收与性能记录

- 每个算子保留标量参考、固定样本和随机差分。按数据类型、归约长度预先登记绝对与相对误差，单独检查 NaN 和无穷。建议首轮向量长度取 0、1、255、256、257、2²⁰，矩阵覆盖 3×5 乘 5×7 以及 128、512、1024 阶方阵。
- 使用 Release，记录设备、系统、编译器、驱动、线程数、精度和批大小。分别报告冷启动与编译、预热后设备执行、上传和读回、含同步的端到端耗时。预热后至少 30 次，报告 p50、p95、吞吐、CPU 时间、RSS 和设备内存峰值。异步计时必须等待结果可用。
- 正确性对照使用 CPU 参考。性能对照同时包含优化 CPU 实现（macOS 可选 Accelerate）和同设备同精度的成熟实现。只有计入转换与传输后仍有稳定收益的区间才考虑自动调度。慢于 CPU 的样本也要保留。
- 普通自举只跑 CPU 与无设备回归。硬件验收单独保存设备信息、实际执行后端和结果。每个迁移目标标明仍依赖外部实现的算子、训练能力和回退条件。只完成一个内核或一次推理，不能据此判定框架迁移完成。

## 既有进展与平台待办

macOS arm64 在 v78 对齐两端标准库，v79 新增文件元数据，v80 支持文件流和工作任务等待 I/O，v81 增加文件自动释放和流方法，v82 加入按需运行时统计，v83 优化跨函数返回的临时字符串，v84 缩短文件缓冲区和局部集合的存储寿命，v85 支持按参数分析 Buffer 借用与跨模块返回，v86 分别判断记录和联合的返回字段，v87 优化局部闭包的环境和捕获变量，v88 支持同步回调借用及局部缓冲区的提前释放，v89 支持同步回调返回字符串和记录包装，v90 缩短任务句柄寿命并复用协程帧字段，v91 增加静态分配说明，v92 优化跨函数的短期字符串借用，v93 可检查可执行程序是否依赖追踪 GC，v94 增加严格无动态分配检查，v95 增加有界内联证明，v96 增加 `xtsc init` 项目模板，v97 支持有界文本裁剪和 UTF-8 解码，v98 将其扩展到作用域所有的动态文本，v99 加入 HTTP 字段借用和同步请求区。Windows x64 的 v104 便携包已在本机验证文件流、工作池 I/O、`nogc` 契约与推导、HTTP 请求体流式处理和字节集合位图。两个平台的验收范围分别记录在[项目状态](status.md#当前自举包和复现)。当前优先开发原生 XTS，轻量 FaaS 待设计评审，TypeScript 迁移继续暂缓。

v81 已实现[文件作用域清理](adr/0008-resource-lifetime-and-error.md)、三种流工厂和文件方法委托。读一块和读到末尾可分别用 `read` 和 `readAll`，得到独立的 `Buffer`。`rw` 更新已有文件，`w` 用显式提交发布暂存文件。[文件和流的接口](adr/0007-stream-byte-counts.md)

v82 提供 [prof](spec.md#运行时统计-prof) 和 `--metrics`。后续用同一输入核对流式读写前后的累计分配量、GC 停顿和文件句柄数。需要按类型或跨工作线程归因时，再单独评估统计成本和生命周期。精确存活对象数、CPU 采样和任务时间线尚未实现。

v83 按[静态所有权 ADR](adr/0009-static-ownership-and-string-returns.md)让调用方持有可证明短期消费的同步字符串结果。[专项](../bootstrap/verify_string_return.py)覆盖直接调用、局部绑定、跨模块转发及逃逸回退。

v84 让局部文件读取结果直接持有 I/O 缓冲，允许借用跨越等待写入的挂起点。同步函数的局部集合支持整数 Set 和不可变别名链。[专项](../bootstrap/verify_scoped_storage.py)覆盖逃逸回退、提前退出和覆盖标准库。

v85 为普通 Buffer 构造、切片与拼接提供调用方存储。编译器逐参数检查借用，不能证明时保留原寿命。[示例](../examples/buffer-return.xts) · [专项](../bootstrap/verify_buffer_return.py)。Buffer 没有显式消费操作，文件等可消费资源仍需完善跨函数转移和别名失效诊断。

v86 按字段分析返回记录和判别联合。调用方保留一个字段时，其他字段仍可在局部释放。[示例](../examples/record-return.xts) · [内存对照](adr/0009-static-ownership-and-string-returns.md#v86-实测) · [专项](../bootstrap/verify_record_return.py)

v87 分开判断闭包环境和捕获变量的寿命，直接调用及不可变别名链可以使用栈存储。返回闭包与局部闭包仍能读写同一变量。[示例](../examples/local-closure.xts) · [内存对照](adr/0009-static-ownership-and-string-returns.md#v87-实测) · [专项](../bootstrap/verify_local_closure.py)

v88 已支持同步函数逐参数判断回调借用，跟踪已证明局部所有的 Buffer 和文件读取块到最后一条使用语句。循环、分支和异步写入在完成后才触发释放。[借用示例](../examples/borrowed-callback.xts) · [释放示例](../examples/last-use.xts) · [综合测试](performance-v88.md)

v89 支持[同步回调返回值](spec.md#同步回调返回值)和记录包装。用 HTTP 长连接验证响应内容、分配量、GC 与跨请求保留值。暂不增加专用请求分配区。[示例](../examples/callback-return.xts) · [实测方法](../bench/callback_http.py)

v90 支持按最后一次等待释放任务句柄。同一帧内使用期分离的同型字节数组可复用存储。验证重复等待、循环回边、挂起期间的 I/O 和异常退出。[示例](../examples/async-lifetime.xts) · [串行与批量对照](../bench/async_lifetime.py)

v91 已提供 [`--explain-alloc`](spec.md#静态分配说明)。编译器和编辑器可以解释局部存储、托管区、返回目标和协程帧复用。结合 [prof 示例](../examples/explain-alloc.xts)核对运行时实际分配。

v92 已支持[同步字符串借用](adr/0009-static-ownership-and-string-returns.md#v92-跨函数字符串借用)。以 [measure(text)](../examples/string-borrow.xts) 为例，5 万次调用的累计托管分配从 977,780 字节降为 0。长字符串的创建仍可能分配。[借用回归](../bootstrap/verify_string_borrow.py) · [基准脚本](../bench/string_borrow.py)

v93 已支持 [`--no-gc`](spec.md#无追踪-gc-检查)。从 `main` 沿直接调用检查托管存储需求，失败时给出调用链。通过后构建时可省去追踪回收器。长字符串与局部集合仍允许在作用域内分配。[示例](../examples/no-gc.xts) · [回归](../bootstrap/verify_no_gc.py)

v94 已支持 [`--no-alloc`](spec.md#无动态分配检查)。它在同一入口可达图上拒绝所有仍可能动态分配的存储决策，并为标量数学、时钟、纯字符串查询和 `prof` 计数等内部调用登记无分配契约。通过后省去追踪回收器，且 `--metrics` 可确认堆分配为零。[示例](../examples/no-alloc.xts) · [回归](../bootstrap/verify_no_alloc.py)

v95 增加[有界内联证明](spec.md#有界内联证明)。不可变局部字符串模板、数字格式化、固定数组和长度有界的 `bytes.from`/`fromUtf8`/`slice`/`concat` 在证明不会超过内联容量时通过 `--no-alloc`，并沿局部别名和直接函数返回值传播。超长、未知参数、逃逸和未证明操作仍拒绝。[示例](../examples/no-alloc-bounded.xts) · [回归](../bootstrap/verify_no_alloc.py)

v97 为 `strings.substring`、`trim` 系列和 `bytes.toUtf8` 增加[局部目标写入](spec.md#有界内联证明)，分别验证 64 个 UTF-16 码元和 64 字节的输入上界。严格检查保留对未知来源、逃逸及修改过的转发路径的拒绝。

v98 在普通构建和 `--no-gc` 中支持[动态文本返回](spec.md#动态长度文本的调用方存储)。同步具名函数可将裁剪结果转发到调用方，局部解码可按实际长度分配。两条路径均保留原有的 `--no-alloc` 容量要求。[示例](../examples/owned-text.xts)

v99 已提供 [Header 和 Query 同步借用](../examples/http-views.xts)及 4 KiB 请求区。v102 支持[路径参数视图和十进制字段解析](spec.md#http-字段借用和请求区)。v103 已提供流式请求体，响应和下载仍待扩展。动态长度字符串、`v_object`、请求级 Arena、流式 HTTP 和嵌入式 profile 的完整规划见[内存所有权、动态长度与嵌入式 profile 计划](#ownership-profiles)；这些能力面向 `--no-gc` 或特化 profile，不要求普通 HTTP 通过 `--no-alloc`。间接调用和未知原生调用仍需证明才能放行。暂不引入装饰器。长期共享与弱引用单独评估。

流式接口接下来让 `readInto(buffer)` 返回有效前缀的借用切片。先验证判别联合借用、跨 `await` 传输和缓冲区复用。随后再支持通用 `pipeTo`、HTTP 回显与文件下载。完善消费后的别名诊断和跨函数资源契约，待错误传播机制确定后再讨论直接链式打开。

两端已统一 `fs` 与 `os` 的公开类型和重载。[目录遍历示例](../examples/fs-stat.xts)用 `fs.listDirectory` 枚举，再用 `fs.stat` 区分文件、目录、链接与其他条目。[Windows v104](../bootstrap/results/2026-12-31-windows-x64-v104.json) 从上一版 stage2 和固定 seed 重建，四份编译器一致。两代均通过[元数据专项](../bootstrap/verify_fs_stat.py)、[文件流](../bootstrap/verify_fs_stream.py)和[工作池 I/O](../bootstrap/verify_task_io.py)，覆盖目录联接、重命名和关闭唤醒。

Windows x64 已完成首轮增量构建提速。52 模块 Release 无改动和私有编辑的 p95 分别为 **239.6 和 337.4 毫秒**，仍高于目标。Windows 固定 seed 恢复已在本机通过，发布方向仍需把恢复流程接入隔离 CI，并在独立宿主复验。异步传输已由入口管理句柄，下一步测量多文件排队与同步提交对事件循环延迟的影响。

| 顺序 | 要交付的结果 | 通过条件 |
| --- | --- | --- |
| P0 两端已验证 | 文件流支持分块读写、显式提交和放弃。 | [文件流专项](../bootstrap/verify_fs_stream.py)核对空文件、超过 16 MiB、同路径复制、失效句柄和写入失败时保留原文件。 |
| P0 两端已验证 | `fs.stat(path: string)` 查询末段条目的类型、普通文件大小和修改时间。 | 两代编译器、整程序与分模块模式通过。Windows 原生验证包含 NTFS 目录联接。[规格](spec.md#文件元数据) |
| P0 本机已验证 | 两端 `fs.listDirectory(path)` 和 `fs.listDirectory(path, maxEntries)` 返回 `DirectoryResult`。成功后用 `names.size`、`has` 和 `forEach`。 | [目录专项](../bootstrap/verify_fs_directory.py)覆盖空目录、Unicode 文件名、精确上限、超限失败和文件变更后的名称寿命。保留三参数缓冲区接口。 |
| P0 本机已验证 | 两端的文件大小、目录创建、删除、重命名与枚举接受字符串路径。 | [两种路径接口测试](../bootstrap/verify_fs_paths.py)覆盖重载选择、UTF-8 长度限制、失败时保留源文件和完整目录项。 |
| P0 本机已验证 | 两端 `fs.readBytes`、`fs.writeBytes` 与 `bytes.Buffer` 直接配合。 | [验收](../bootstrap/verify_fs_bytes.py)覆盖空文件、奇数长度、非法 UTF-8、超限、独立持有和失败保护。 |
| P0 本机已验证 | `bytes.Buffer` 和两端的 `fs.readText`、`fs.writeText` 共用严格 UTF-8 编解码。 | [字节缓冲区](../bootstrap/verify_bytes.py)覆盖独立持有、切片与拼接。[文件专项](../bootstrap/verify_fs_text.py)覆盖中文路径、跨块编码、超限、原子替换与失败保留。[字符串专项](../bootstrap/verify_strings.py)覆盖两种构建及 DLL 链接。 |
| P0 本机已验证 | 两端自举版 `path` 及 `os` 进程信息，标准库按注册表规模加载。 | [路径](../bootstrap/verify_path.py)覆盖盘符、UNC、中文和长路径。[进程信息](../bootstrap/verify_os_context.py)区分空值与缺失。[临时扩展至 41 项](../bootstrap/verify_standard_registry.py)验证导入去重、补全与缓存。 |
| P0 已验证 | Windows 缓存整程序生成的 C、ABI 和目标文件。 | 整程序构建每次重新链接，损坏的条目会重建。覆盖工具链配置、并发写入、运行库和外部链接输入变更。[专项](../bootstrap/verify_windows_cache.py) · [整程序基准](../bootstrap/README.md#windows-整程序缓存) |
| P0 已验证 | Map 的回调依次接收值和键，Set 的回调接收元素。覆盖已有键不改变位置，删除重插排到末尾。 | 两代编译器覆盖 35 种 Map 和 5 种 Set。通过别名增删在回调返回时报错，扩容、碰撞、字符串寿命通过 ASan 与 UBSan 检查。[遍历专项](../bootstrap/verify_collection_order.py) · [集合 ADR](adr/0005-collections.md) |
| P1 已验证 | `json.stringify` 支持字符串键 Map。v107 新增 `f32` 后覆盖八种值类型。[KV 快照](../examples/http-kv-snapshot.xts) 移除手工维护的键序表。 | 新旧服务相互读取快照，相同输入的文件逐字节一致。写盘失败后新增和更新均不可见。验证 256 KiB 边界和服务重启。[快照专项](../bootstrap/verify_http_kv_snapshot.py) |
| P1 功能已验证 | Windows 通过 `--incremental` 分模块生成 `.exe` 和 `.dll`。 | 52 个模块在无改动、私有函数体编辑、公开布局变更时分别重编 0、1、2 个。两类编辑后的 PE 与禁用缓存的分模块构建逐字节一致。[复现和耗时](../bootstrap/README.md#windows-分模块构建) |
| P1 性能推进中 | Windows 便携包减少入口头文件开销，在符合条件时将模块打成临时归档，直接调用 LLD。 | 54 个示例的禁用缓存、冷缓存和跨阶段热缓存 PE 逐字节一致。Release 无改动和私有编辑 p95 分别下降 52.6% 和 40.9%。[同机对照](../bootstrap/README.md#windows-增量构建实测) |
| P1 已验证 | XTS 自举驱动提供 `check-server` v2，复用未变模块和符合条件的函数检查。 | 两代编译器各 41 次输出与单次命令逐字节一致。服务重启、回退、丢弃过期响应以及 VS Code 保存和修复已验证。[专项与实测](../bootstrap/README.md#windows-常驻检查服务) · [编辑器 ADR](adr/0003-incremental-editor-check.md) |
| P1 已验证 | `await net.connectAsync(endpoint, timeoutMs)` 支持 IPv4 和 IPv6，超时参数可省略。 | 两代编译器通过连接、拒绝、超时和关闭回归。ASan 与 UBSan 覆盖就绪与超时竞争、资源回收和槽位复用。[Windows 验收](../bootstrap/README.md#windows-异步-tcp-主动连接) |
| P1 本机已验证 | Windows x64 固定 `seed-windows-x64-v1-r2` 与 LLVM-MinGW 归档，可离线恢复并从源码重建 seed。 | 固定 seed、上一版 stage2 和恢复后的 stage2 三次引导均通过。六份编译器及其 C、头文件和诊断一致。[恢复流程](../bootstrap/README.md#windows-离线恢复) · [摘要](../bootstrap/results/2026-12-12-windows-x64-recovery.json) |

## 下一批工作建议

下面几项可以独立推进。排序是基于现有缺口的建议，尚未确定 0.2.0 的发布时间和范围。

| 方向 | 下一项工作 | 验收依据 |
| --- | --- | --- |
| 语言基础 | 先交付模块级常量和跨模块导入，再推进记录数组、静态表与原生借用。 | 沿用[上表](#优先级与依赖)逐项验收。应用副本验证源码简化，独立负载验证运行成本。 |
| 依赖包管理 | [评审包实例、多版本与分发快照](adr/0011-github-packages.md)。 | 在隔离目录离线执行锁定构建，验证依赖缺失、源码变更和版本冲突。仅分发锁中列出的包。 |
| 图形后端 | XFrame 对照 Godot MultiMesh。 | 固定分辨率、可见实例、材质和同步设置。区分脚本填充、引擎提交与 GPU 区间。 |
| 数据布局 | 将调用位置、目标和前驱编号分别存成记录数组和显式列数组。 | 按相同输入校验单列扫描、整条记录读取和沿引用链随机访问，分别记录转换、稳态与峰值内存。 |
| 标准库 | 暂缓公开 DenseMap，保留 [XTS 原型](../bench/dense_map.xts)。 | 出现要求完整 `u32` 值域的实际负载后，计入编号和增量维护成本，验证借用、释放责任和[选型边界](adr/0005-collections.md#取舍)。 |
| 自举与发布 | 让独立 Windows 宿主和隔离 CI 使用恢复 ZIP 验证固定 seed 与上一版 stage2，保留 macOS 固定 seed 恢复验证。 | 两条路径对齐源码清单、诊断基准和各阶段摘要。按平台留存完整功能与性能记录，再用前一版 stage2 连续完成两次发布。[M5 与发布门禁](adr/0001-self-hosting.md#发布门禁) |
| Windows 构建 | 进一步拆分进程启动、加载源码图、C 生成和发布耗时。评估跨构建复用工具链校验结果的条件，保留头文件变动、同大小同时间戳配置编辑、外部链接输入变更的验证。 | 在同一台主机交替测量 52 模块固定样本，核对命中数、程序输出及 PE 字节。无改动、私有编辑的 p95 目标为 100、300 毫秒。[构建性能](#并行推进的编译器与发布工作) |
| 网络与任务 | 定义外部取消与传输完成并发时的行为。 | 验证取消与超时、关流竞争时只恢复一次，底层操作结束后才回收缓冲区。[异步 ADR](adr/0006-native-async-runtime.md) |
| 编辑器 | 继续测量 VS Code 保存流程，分离文件写入、检查与诊断发布的耗时。 | 在真实宿主同时记录扩展日志和诊断到达时间，增加多模块、跨文件编辑样本，核对修复后旧诊断的清理。[宿主探针](../editors/vscode/test/extension-host.js) |

## 已经能交付什么

| 使用场景 | 当前可用 | 还差什么 |
| --- | --- | --- |
| 写原生 XTS | 记录、判别联合与同步具名函数支持静态泛型。已有闭包、引用类、结构化接口、切片、集合有序遍历、字符串键 Map 编码、受检转换和 C ABI。 | 一般泛型约束、类到接口转换和闭包细粒度回收。 |
| 重建编译器 | macOS 的固定 Rust seed 与上版 stage2 已有双路径记录。Windows 的固定 Rust seed、上一版 stage2 和重新恢复的 stage2 在同一源码上生成相同的编译器与诊断。 | 独立宿主验证、隔离 CI 与连续发布。[自举工程](../bootstrap/README.md) |
| 交付程序 | macOS 可生成可执行文件、`.o` 和 `.dylib`。Windows 可生成 `.exe`、`.obj` 和 `.dll`，已验证 XTS 链接对象及外部调用 DLL 导出。 | Windows 导入库、静态归档、XTS 主动加载动态库和跨宿主 ABI 专项。 |
| 开发和系统调用 | VS Code 支持常驻检查、格式化、补全和回调定义跳转。标准库已有路径、文件、进程、时钟、TCP、UDP 和 HTTP。两端都能直接读取启动参数、环境变量和当前目录，使用字符串路径读写文本和二进制文件、枚举目录。 | 测量多文件排队、同步提交对事件循环延迟的影响。 |
| 运行 TypeScript | 适配器固定 15 个样例中有 13 个与 Node 输出一致，详见[兼容性示例](../examples/typescript-compatibility/README.md)。 | 迁移恢复后再做 async/await 和仅有 JS 实现及声明文件的包。Windows 便携包未验收该适配器。 |

## 原生 XTS 语言主线

当前集中开发 XTS 本身。语言设计依据是原生程序需要表达的行为、类型安全和运行成本。每项特性用 `xtsc` 直接检查、编译和运行 `.xts` 样例，并交付受影响的 VS Code 支持。已有 TypeScript 适配功能通过 `--source=ts` 显式选择，扩大可转换语义时单独排期。[交付步骤](../work/plan.md#语法变更交付步骤) · [适配器命令](../tools/typescript/README.md#使用)

| 状态 | 能力与边界 | 如何验收 |
| --- | --- | --- |
| 已实现 · 可空值与 Map | 尾部可选参数可省略。`!` 在取值时检查空值，`std.println` 可直接打印可空标量。整数和字符串键的 Map 按具体值类型返回 `V \| null`，共 35 种键值组合。 | 验证缺键、标量零值、UTF-16 内容键、哈希碰撞、扩容、别名和跨模块调用。[可运行示例](../examples/typed-map.xts) · [集合专项](../bootstrap/verify_collect.py) |
| 已实现 · 原生 Set | `Set<K>` 支持五种键类型，提供加入、存在查询、删除和只读大小。 | 验证内容去重、删除后重插、扩容别名和借用字符串寿命。[示例](../examples/set.xts) · [集合专项](../bootstrap/verify_collect.py) |
| 已实现 · 集合遍历 | Map 和 Set 均支持同步 `forEach`，没有用到遍历或 Map 编码时保留原来的桶布局。 | 结构改变会使遍历失效。`Map<string, V>` JSON 编码沿用相同的键序。[遍历示例](../examples/collection-order.xts) · [集合路线](adr/0005-collections.md) |
| 已实现 · 原生 JSON | `json.stringify` 编码类字段和字符串键 Map，`json.parse` 返回可收窄的值。 | [Map 示例](../examples/map-json.xts) · [OC 往返示例](../examples/json.xts) · [语义与查找复杂度](spec.md#25-json-标准模块) · [专项验收](../bootstrap/verify_json.py) |
| 已实现 · 原生引用类 | 具名 `class`、`new`、构造器、字符串、数值、布尔字段和直接方法。引用经赋值和函数返回保留同一实例。 | `xtsc run examples/Counter.xts` 输出 42、41；类专项覆盖构造顺序、整程序与分模块编译、类型错误和分配区回收。[用例](../bootstrap/verify_classes.py) |
| 已实现 · 局部回收 | 可证明局部使用的小对象和数字文本使用栈存储，较长的局部拼接结果在块退出时释放。 | 覆盖循环分支、返回、集合保存、分模块缓存及 ASan/UBSan。 [示例](../examples/local-storage.xts) · [回收基准](../bootstrap/README.md#局部对象与字符串回收) |
| 已实现 · 具名组合 | 类按值保存可递归嵌套的纯数值和布尔记录，通过 `player.position.x` 访问。 | 对照传入坐标、字段快照和实例别名，检查内联布局、嵌套 JSON 与跨模块缓存失效。[玩家示例](../examples/player-position.xts) · [组合 ADR](adr/0004-composition.md) |
| 后续 · 引用对象能力 | 在原生引用类的基础上推进接口互操作、`std.clone(p)` 和运行期回收。克隆依赖稳定的实例身份，可空重载按现有的空值规则定义。 | 从 `.xts` 验证克隆实例有独立身份、回收符合原生生命周期约定，并验证 `std.clone(null)`。[克隆语义](spec.md#24-引用对象的显式克隆设计待实现) |
| 已实现 · 原生动态自有属性 | `v_object` 支持字符串键、读写、共享身份和 `Object.hasOwn`。属性值用带标签的 `v_value` 表达。 | 对照 Node 的可观察结果，核对整程序和分模块构建、循环引用回收和 C ABI 拒绝。[规格](spec.md#216-原生动态对象) · [验证](../bootstrap/verify_v_object.py) |
| 后续 · ECMAScript 对象操作 | 补按 ECMAScript 顺序枚举自有键、删除及属性描述符，再推进原型、动态数组和函数属性。 | 用相同语料对照 Node，覆盖整数键顺序、删除后重新插入、属性标志和原型链。 |
| 已实现 · 原生 TCP | `net` 提供同步 IPv4 监听、连接、接受连接和字节收发。 | 两个平台已跑通[回环示例](../examples/net-loopback.xts)。拒绝连接、对端重置、失效句柄、C 回调重入和退出清理见 [macOS 专项](../bootstrap/verify_net.py)。 |
| 已实现 · 原生函数值 | 无捕获箭头函数、具名 `fn` 作值和 `(value: i32) => i32` 函数类型，支持跨模块传递和调用。 | 验证 `const cb = () => { ... }; cb();`、回调参数、重载选择、求值顺序、C ABI 拒绝和分模块缓存。[回调示例](../examples/callbacks.xts) · [专项](../bootstrap/verify_functions.py) |
| 已实现 · 具名函数类型与只读函数字段 | 给同步函数签名命名，将函数值作为具名记录的只读字段初始化和调用。 | KV 的内存与快照存储通过同一 `Store` 接口注入，核对跨模块别名、闭包复制、间接调用顺序和增量构建。[用例](../examples/callable-records.xts) · [专项](../bootstrap/verify_callable_records.py) |
| 已实现 · 闭包捕获 | 箭头可捕获共享绑定并逃逸创建函数。环境与共享绑定可分别使用栈存储。 | 覆盖多个闭包共享绑定、离开作用域后调用、循环体重复声明、多层转发和原生入口回收。[闭包示例](../examples/closures.xts) · [专项](../bootstrap/verify_functions.py) |
| 后续 · 闭包寿命 | 验证长驻入口的逃逸闭包回收和跨原生 ABI 的回调约定。 | 验证循环中短寿命闭包释放、跨边界调用、长期句柄的所有权和释放顺序。 |
| 已实现 · 原生 UDP | `net` 提供同步 IPv4 UDP 绑定、发送和接收，返回来源和截断信息。 | 两个平台已跑通 [UDP 回环](../examples/net-udp-loopback.xts)。独立系统对端、空报文、失效句柄和截断后读取下一条报文见 [macOS 专项](../bootstrap/verify_udp.py)。 |
| 已实现 · IPv6 TCP | `net.ipv6` 与 TCP 监听、连接重载支持同步 IPv6。IPv6 套接字只接收 IPv6 连接。 | 在 `::1` 验证双向收发、EOF、独立系统对端和非法地址，再回归 IPv4 TCP、UDP。[IPv6 回环](../examples/net-ipv6-loopback.xts) · [专项](../bootstrap/verify_ipv6.py) |
| 已实现 · IPv6 UDP | `bindUdp`、`sendTo`、`receiveFrom`、`receiveFromInto` 和 `close` 支持 IPv6 套接字。接收结果的来源地址可直接用于回包。 | 在 `::1` 验证报文边界、跨地址族句柄校验、独立系统对端和入口清理。[IPv6 UDP 回环](../examples/net-udp-ipv6-loopback.xts) · [专项](../bootstrap/verify_udp_ipv6.py) |
| 两端已验证 · 异步 TCP 主动连接 | `net.connectAsync` 支持 IPv4、IPv6 和可选的单调时钟截止时间。成功时返回可关闭的流。 | 验证回环收发、拒绝、超时、过期句柄和重复唤醒。[示例](../examples/net-async-connect.xts) · [专项](../bootstrap/verify_async_connect.py) |
| 已实现 · 异步 TCP 收发 | `net.readAsync` 和 `net.writeAsync` 等待已建立 TCP 流的就绪，使用固定字节数组。`os.join` 同时等待两个具名异步函数。 | 验证等待数据和发送缓冲区满时定时器都能触发，并检查部分读写、EOF 和关闭唤醒。[回环](../examples/net-async-loopback.xts) · [专项](../bootstrap/verify_async_tcp.py) |
| 已实现 · 异步 TCP 服务端 | 异步接受连接，固定 worker 数量限制活跃连接，读取可设超时。 | 一个客户端空闲时另一个正常收到回复，满载连接等待 worker 空出，空闲连接超时后关闭。[服务端示例](../examples/net-async-server.xts) · [专项](../bootstrap/verify_async_server.py) |
| 已实现 · 最小 HTTP/1.1 | `/health`、中文 `/hello`、带长度上限的二进制 `POST /echo`。请求头和正文共享读取截止时间，每连接最多顺序处理 16 个请求。 | 通过顺序复用、流水线边界、空闲和半包超时、7 字节短写及多客户端验收。[示例](../examples/http-health-server.xts) · [专项](../bootstrap/verify_http_health.py) |
| 已实现 · 异步写入截止 | `net.writeAsync` 支持单次写入超时，HTTP 响应头和正文共用两秒写入预算。 | 真正的发送背压触发超时，验证健康连接仍能回包，慢读连接关闭后 worker 恢复接入。[专项](../bootstrap/verify_http_health.py) |
| 已实现 · HTTP 公共入口 | `http.createServer` 运行用户回调。`await http.fetch` 在 macOS 使用 libcurl multi，在 Windows 使用 WinHTTP。 | Windows 已验收 HTTP 回环与并发定时器，外网 HTTPS 仍待验收。macOS 覆盖超时、UTF-8、同循环并发和增量构建。[规格](spec.md#http-服务端与客户端入口) · [客户端专项](../bootstrap/verify_http_fetch.py) |
| 已实现 · HTTP 分块上传 | `POST /echo` 支持分块二进制正文、扩展和尾部字段，解码正文上限为 16 KiB。 | 核对分段、慢客户端与其他连接并发、正文上限、短写和持久连接边界。[专项](../bootstrap/verify_http_health.py) |
| 已实现 · HTTP 应用正文 | `http.createServerWithBody` 把读完的正文借给同步回调。内存键值服务用 `strings.decodeUtf8` 处理 `PUT` 正文，并用 `GET` 读回。 | 固定长度和分块请求均通过回环测试，覆盖中文、非法 UTF-8、连接复用及普通和增量构建的持续覆写。[示例](../examples/http-kv-server.xts) · [专项](../bootstrap/verify_http_kv.py) |
| 已实现 · 键值快照 | `http-kv-server.xts --snapshot` 用稳定的键插入顺序保存 JSON，启动时校验并恢复 `kv.json`。 | 普通和真实增量构建均通过实际文件写入失败、原文件字节核对和进程重启恢复。[快照专项](../bootstrap/verify_http_kv_snapshot.py) |
| 已实现 · 官方 HTTP 路由 | 在 `http` 中注册方法和路径，使用路径参数和文本、JSON 响应构造。KV 示例复用官方路由。 | 验证 `HEAD`、`404`、带 `Allow` 的 `405`、分块正文、连接复用和真实增量构建。[路由示例](../examples/http-router-server.xts) · [专项](../bootstrap/verify_http_router.py) |
| 后续 · HTTP 和网络模块 | 异步 UDP、独立 DNS、TLS、KCP 和 QUIC 按依赖推进。 | 验证本机互通、错误处理和资源回收。[模块分工](../work/work-17.md#模块划分) |
| 已实现 · 原生异步函数 | `async fn` 支持直接等待具名函数和 `os.sleep(ms)`。调用可跨 XTS 模块并返回标量，分支和循环体支持直接挂起。 | `xtsc run examples/async-functions.xts` 输出 `42`。专项覆盖跨模块、增量构建、跨挂起局部变量和一万层等待链。 [异步 ADR](adr/0006-native-async-runtime.md) · [专项](../bootstrap/verify_async.py) |
| 已实现 · 工作池并行 | `task.spawn` 提交具名同步计算，`await` 读取标量结果，最后一次等待后可释放调用方句柄，调度器也完成通知后回收任务帧。 | 双线程同时运行时，事件循环仍可推进定时器。固定并发的百万次提交验证存活帧和 RSS 平稳。入口退出前等待后台工作完成。[示例](../examples/task-spawn.xts) · [专项](../bootstrap/verify_task_spawn.py) |
| 已实现 · 可迁移定时任务 | `task.spawn` 接受以定时器挂起的具名 `async fn`。等待时归还线程，到期后恢复同一帧。 | 确定性测试分别在整程序和分模块构建中占用原 pthread，验证到期后从另一条线程执行续体。[异步 ADR](adr/0006-native-async-runtime.md) · [示例](../examples/task-async.xts) |
| macOS 已验证 · 工作任务等待 I/O | TCP 由事件循环接管，文件读写使用按需启动的独立线程。 | [专项](../bootstrap/verify_task_io.py)验证单计算线程继续执行、超时与关流、文件忙、写入失败和异常退出。[异步 ADR](adr/0006-native-async-runtime.md) |

### 原生静态泛型

原生泛型在编译期确定类型参数、检查类型约束并单态化。AOT 产物使用具体的值布局和函数签名。同一构建中，具有相同声明和类型实参的实例应复用，并纳入分模块缓存。

具名泛型记录和判别联合已覆盖显式实例化、跨模块复用、普通与增量构建。`Request<T>`、`Option<T>` 和 `Result<T, E>` 共享具体布局和借用规则。`strings.parseInt` 已采用统一返回值。 [规格](spec.md#原生静态泛型与返回值) · [专项](../bootstrap/verify_generics.py)

同步具名函数已支持显式类型实参和从直接调用实参推导。HTTP 示例用 `pipe` 串起解码和校验，把成功正文交给类型化处理函数。相邻阶段类型不匹配时在调用处报错。 [函数规格](spec.md#静态泛型函数) · [HTTP 示例](../examples/http-typed-pipeline.xts)

#### 语言与 HTTP 待办

普通缺值统一用 `T | null`，调用方可省略的参数继续用 `value?: T`。`Result<T, E>` 用布尔 `ok` 收窄成功或失败。`if const` 支持把临时结果限制在一次分支中。仅需区分缺失和显式 `null` 的接口再用现有 `Option<T>`。结果构造器、unit、模式绑定和错误传播简写等待实际接口需求。 [语言规格](spec.md#原生静态泛型与返回值)

- [x] 用现有语法跑通 header、query、guard 和正文校验。查找返回可空值，鉴权和验证失败由 `Result` 传递，失败阶段短路。 [示例](../examples/http-typed-pipeline.xts) · [验收](../bootstrap/verify_http_request_pipeline.py)
- [x] 实现独立的 `jwt` 标准库，用 HS256 验证自有服务签发的访问令牌，并接入 HTTP guard。 [JWT 首版](#jwt-首版)
- [ ] 加入解密管道用例，覆盖解密失败、解密后校验失败和借用边界。
- [ ] 优先验证文件流自动释放。普通绑定和临时结果都从成功获取时开始追踪，局部别名共享同一份关闭责任。覆盖提前退出、显式提交、返回转移和异步借用。首版不增加 `using` 或 `defer` 关键字。[自动释放讨论稿](adr/0008-resource-lifetime-and-error.md)
- [ ] 用文件到 TCP 的传输用例评估错误传播。比较显式返回 `Result`、提前返回简写与静态类型的 `throw` 方案，核对统一 `Error` 捕获后的具体类型、部分写入进度、清理错误和异步调用边界。语法尚未选定。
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
| 两套编译器和编辑器 | 扩展 0.1.94 优先使用显式路径，默认查找 PATH，再查找工作区 release 和 debug 构建。Rust 工作区构建及两端自举驱动均提供常驻检查，旧版会回退到单次命令。 | 交付新语法时，用同一份正反例核对终端、默认编辑器和候选编译器，并记录实际路径。[选择顺序](../editors/vscode/diagnostics.js#L153) · [交付步骤](../work/plan.md#语法变更交付步骤) |
| 暂时的语言和标准库写法 | Windows 的 `listDirectory` 已有返回集合的重载。底层目录接口仍使用 `Ptr<u8>` 和容量，当前无法从本地数组构造可写切片。多个结果类型手写标签联合。类型种类的整数编码也同时出现在解析器、检查器和 C 发射器中。 | 二态结果逐步迁移到通用 `Result<T, E>`。安全切片入口与内部类型编号的统一表示单独排期。当前遇到实际的借用、越界或前后端不一致问题，按正确性缺陷修复。[目录接口](../stdlib/fs.xts#L617) · [类型编号](../compiler/check_types.xts#L8) |
| 平台与构建 | 两个平台共用 C11 后端。Windows 在自举快照中替换宿主绑定及 `fs`、`os` 实现，Darwin 继续使用现有文件布局。 | 对两份标准库的公开签名、错误码和路径边界做对照。用相同输入复验目录枚举、文件替换失败与进程输出截断。更换后端前先测端到端构建成本。[Darwin 文件模块](../stdlib/fs.xts) · [Windows 绑定](../bootstrap/windows/) |

走入口分配区的对象在最外层原生入口返回时批量释放。类专项分别计量 8193 个实例的入口回收，以及局部对象与临时文本的循环内回收。按可达性回收与长期持有的对象另行设计。[对象分配区](../src/runtime/objects.c) · [类专项](../bootstrap/verify_classes.py)

相等运算符的拼写、裸指针地址 API 的命名和 `unsafe` 块的表面语法可在 0.2.0 发布后一起复审。实例身份和裸指针地址的含义可以分别通过原生用例验证。TS 迁移继续挂起。

## TypeScript 迁移与 JS 包兼容

已有 TypeScript 子集可通过 `xtsc run --source=ts` 调用。适配器将 TS 的 `function` 转成 XTS 的 `fn`。扩大子集时，以 Node 对照验证项目、顶层执行、共享引用及异常行为。[普通类样例](../examples/typescript-compatibility/convert/classes.ts) · [对象别名样例](../examples/typescript-compatibility/runtime/record-aliasing.ts)

TypeScript 重载迁移后续覆盖 `typeof` 分支特化、运行时 `undefined`、执行分支和副作用。JS/npm 包按现有规格通过显式适配器运行。首个包样例使用 balanced-match，覆盖同一进程连续调用、包抛错和子进程退出，再扩展到 ESM 和 Node-API。[包基线](../examples/typescript-compatibility/packages/README.md) · [npm 适配规格](spec.md#5-npm-兼容)

## 并行推进的编译器与发布工作

- **局部分配与栈帧。** v36 已把作用域回收用于可证明局部使用的小对象和文本。后续测量短期 Map 的反复扩容，以及静态调用图能否省掉无需分配的入口保护。对大型按值数组和记录另测跨模块拷贝与栈帧。以分配次数、栈帧大小、峰值 RSS、构建时延和回调及 FFI 寿命用例验收。[局部存储对照](../bootstrap/README.md#局部对象与字符串回收) · [存储示例](../examples/local-storage.xts)
- **构建性能。** v117 实测 XMediaBar 0.1.13-beta 无改动时，预处理、工具链校验和链接阶段的中位数分别约为 298、76 和 40 毫秒。无改动总耗时中位数 592 毫秒，修改单函数为 971 毫秒。下一轮优先分开测量外部 C 与生成代码的预处理，并单独跟踪公开布局变化时的对象编译、链接输入校验和发布耗时。新增可选头文件和拼接生成的时间宏能绕过旧依赖清单的检查，现阶段每轮仍运行预处理。[当前实测](../bootstrap/README.md#windows-v117) · [早期基线](../bootstrap/README.md#windows-增量构建实测) · [性能目标](spec.md#6-验收)
- **本机自举走向正式发布。** 同一台机器上的两次自编只验证重建一致性。M5 还要求常规构建、测试和发布均无需重编 Rust，固定 seed 可离线恢复，并有干净宿主、隔离 CI、诊断对照、连续两轮性能记录和两版发布证据。[自举 ADR](adr/0001-self-hosting.md#发布门禁)
- **原生互操作。** Windows 已完成 `.obj` 链接和 DLL 导出调用。为 `.lib` 分别验证静态库和导入库，覆盖缺库、缺符号和架构不匹配。XTS 主动加载库、Linux `.so` 及带操作数的内联汇编另行验收。[原生调用规格](spec.md#4-原生调用与加载)

每轮可执行工具变更按人类计划请其他 work 独立复核，验收后更新全局安装，并从仓库外运行代表性样例。[协作计划](../work/plan.md)

<a id="ownership-profiles"></a>

## 内存所有权、动态长度与嵌入式 profile 计划

本节记录已讨论但尚未实现的语言、运行时和标准库能力。当前普通模式仍支持动态 `string`、`v_object` 和托管 GC；v93 的 `--no-gc` 与 v94/v95 的 `--no-alloc` 是可选检查模式，不改变默认语义。`--no-alloc` 定位为操作系统、MCU、bootloader、驱动、DSP 和硬实时等内存受限场景的特化 profile，不作为普通 XTS 或主分支的默认编程模型。

### 设计决定

- **保留一个编译器，按 profile 选择能力。** `--no-alloc`、嵌入式目标和无宿主运行库的代码仍在主仓库共享解析器、类型检查器、C 发射器和测试，不创建长期维护的独立编译器分支。默认构建不开启这些检查时，不应增加运行时成本。
- **区分 `--no-alloc` 和 `--no-gc`。** 任意长度字符串、动态数组和 `v_object` 属于动态分配，目标是在 `--no-gc` 下通过 Arena、所有权转移、最后使用点释放或引用计数确定释放；只有固定容量、借用切片和静态内联路径才应进入 `--no-alloc`。
- **把流式 I/O 与内存所有权分开。** 流式解决一次处理多少字节，所有权解决何时释放。两者可以组合，但 Rust 的 `String`/`Vec` 默认仍是动态堆分配，`no_std` 才对应无宿主，`no_std + alloc` 对应允许动态分配的确定性路线；Rust 的 `Read`/`Write`/`Stream` 和 HTTP body stream 只是流式 API，并非自动零分配。
- **普通 HTTP 和 `v_object` 不强制通过严格检查。** 现阶段 `http.query`、`http.header` 返回托管 `string | null`，请求头上限为 4096 字节，缓冲接口的正文上限为 16 KiB。`serveStream` 可按调用方设定的上限流式接收请求。`v_object` 的属性表仍由托管分配区和 GC 管理。这些 API 在普通模式继续可用，在 `--no-gc`/`--no-alloc` 下保持保守拒绝，直到下列所有权和 Arena 能力落地。

### 未实现能力与验收顺序

1. **显式所有权与借用类型。** 增加 `Arena`、`OwnedString`、`StringView`（或等价的只读借用视图）和 `OwnedObject` 概念。规定唯一所有者的最后使用/作用域释放、函数返回时的所有权转移、借用不能逃逸、共享时的引用计数规则。不可变字符串的引用计数可以在最后一个引用释放时立即回收；跨线程共享需明确原子计数策略和竞争成本。
2. **动态长度字符串。** 提供可增长字符串构造器和可转移的拥有型字符串，沿用现有长字符串能力，扩展到通用构造器与长期持有的值。HTTP 请求内的临时字符串优先由请求级 `Arena` 持有；需要跨请求保存的值必须显式复制到长期所有者。不能把动态长度字符串伪装成 `--no-alloc` 的固定内联槽。
3. **借用式 HTTP 字段。** v99 的 `queryView` 和 `headerView` 在同步回调内提供只读切片。v102 增加 `paramView` 和十进制整数读取。需要通用解码或规范化时，后续可提供 `queryInto`/`headerInto`，把结果写入调用方提供的 `MutSlice<u8>` 并返回成功、缺失、非法编码或容量不足。视图在同步回调返回后失效，不能保存到异步帧或 `v_object`。
4. **请求级生命周期。** v99 已在同步准备响应时为局部文本和 Buffer 提供独立请求区，编码后即释放。后续按逃逸证明扩展到字段解码、JSON 和临时对象。长驻 KV/会话数据使用显式长期所有者。验收长连接、慢客户端、异常断连和并发请求下的 RSS 平稳，以及跨请求值的独立副本。
5. **流式请求与响应 body。** v103 通过 `serveStream` 同步交付借用片段，提供显式暂停和提前响应。后续为大响应和客户端下载设计流式写入、按下游就绪恢复、短写处理、取消及独立写入截止，保留现有缓冲 API。
6. **`v_object` 所有权。** 先支持 Arena 所有的动态属性对象及其属性字符串，作用域或请求结束时整体释放；再评估唯一所有者对象的最后使用点释放。可逃逸共享对象需要引用计数；循环引用必须由 Arena 统一释放，或在 `--no-gc` 下拒绝未证明无环的对象，不能简单用引用计数承诺即时释放。普通模式继续保留现有 `v_object` GC 作为兼容路径。
7. **嵌入式 profile。** 规划 `--target`/`--profile=embedded`（名称待定），隐含 `--no-alloc` 和无 GC，支持 freestanding 构建：不链接宿主 OS、libc 堆、文件、网络、HTTP、JSON 或隐式格式化分配；固定栈/静态内存预算、panic/trap abort、链接脚本、目标 ABI/对齐和代码体积检查。QEMU 或硬件实机验证放到后续独立轨道，不阻塞语言和运行库设计。
8. **补齐严格证明缺口。** 在 `--no-alloc` 内继续评估更精确的解码上界、已知裁剪区间以及其他有界标准库调用的显式目标写入路径；只有能证明写入调用方内联/固定存储的操作才放行。未知长度参数、可变绑定、捕获逃逸、间接调用和未知原生调用继续保守拒绝。

### 验收与性能对照

- `--no-gc` + 请求 Arena：在重复 HTTP 请求、动态字符串和 `v_object` 负载下核对 GC 次数为 0、请求结束后 Arena 归零、RSS 随请求数保持平稳；循环引用只能由 Arena 释放或在 `--no-gc` 下明确拒绝。
- `--no-alloc` + 固定缓冲区：固定数组、借用视图和 `queryInto`/`headerInto` 的 `allocatedBytes`、`heapUsed` 和对象分配均为 0；超长和非法编码返回明确错误，不越界。
- 流式 HTTP 请求已覆盖 8 MiB 定长和分块输入。后续验证大响应和下载时的固定工作内存、写背压、慢客户端、截止时间、断连和复用。
- 嵌入式 profile：检查目标产物不依赖宿主运行库、默认不包含 GC/堆分配入口、固定栈和静态段预算、panic 语义、ABI/对齐和最小代码体积；硬件/QEMU 结果单独记录。
- 性能对照必须同时测普通 GC、`--no-gc` Arena/所有权和 `--no-alloc` 固定缓冲区三种模式，记录吞吐、p50/p99/p999、峰值 RSS、代码体积和编译耗时。引用计数共享可能增加复制/原子操作成本，Arena 会保留到请求结束，不能预设 no-GC 在所有负载下都更快。
- 变更涉及新语法、类型或标准库 API 时，按[语法变更交付步骤](../work/plan.md#语法变更交付步骤)同步编译器、VS Code 补全/诊断/跳转、示例、两代自举、ASan/UBSan 和 macOS/Windows 验收。

### 暂不采用

- 不把 `--no-alloc` 作为默认语义，不要求普通 HTTP、`v_object` 或动态字符串必须通过严格检查。
- 不为嵌入式或 `--no-alloc` 维护长期独立的编译器分支。
- 不承诺对任意循环引用或不可证明的共享对象进行即时释放；这类对象保留 Arena、明确错误或普通 GC 回退。
- 不把 Rust 当作“全部流式、无 GC 即无分配”的先例；只借鉴所有权/RAII、`no_std`/`alloc` 分层和流式 I/O 接口。

<a id="ecs-world"></a>

### ECS 装饰器提案（讨论中）

`@reflect([std.ecs])` 是候选写法。建议按以下顺序验证这个设计。

1. 先提供显式的 world API。以位置组件为例，`world.spawn(Position, { x: 0, y: 0 })` 创建一个实体并返回句柄。连续调用两次产生两个实体，即使坐标相等。复制句柄后，两份句柄指向同一实体。这里的 API 是设计示意。
2. 让 world 管理组件存储、迁移和释放。句柄要能识别所属 world 和已回收的实体。可按组件组合分组存储，用实际遍历性能决定布局。
3. 出现需要共享类型元数据的第二个使用场景后，再决定是否引入 `@reflect([...])`。装饰器仅描述类型，实例在显式加入某个 world 时才由它管理。普通引用类、`std.clone` 与 ECS 的交互另行定义。
