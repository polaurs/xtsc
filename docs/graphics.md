# Windows 图形程序入门

从仓库根目录使用 v108 自举的 `xtsc`。先试一次条件编译，再跑纯 CPU 数值示例，最后打开原生窗口。安装和验证步骤见[自举说明](../bootstrap/README.md#windows-v108)。

```powershell
xtsc run examples/when.xts --feature trace
xtsc run examples/graphics-math.xts --no-alloc
xtsc run examples/window.xts
```

第一条命令在 Windows 调试构建中依次打印 `windows` 和 `11`。第二条依次打印 `4 12 64 5 12 3 0`，每项占一行。第三条打开一个 800 × 480 的空白窗口。左键点击会在标题栏显示客户区坐标，调整大小会在终端打印尺寸。按 Escape 或点击关闭按钮退出。加上 `--feature smoke` 可以在桌面会话中创建隐藏窗口，处理一帧、打印 `window ok` 后退出。

要复现 XTS 与 C++、Godot GDScript 和 C# 的向量、变换、位置更新、碰撞与分配测试，见 [Windows CPU 基准](performance-v108-1.md)。

## 按目标选择代码

[条件编译示例](../examples/when.xts)在模块层选择导入和实现，在函数内按构建配置选择语句。可以在不同分支提供同名函数。只有选中的分支会加载依赖、检查类型并生成代码。所有分支都要满足 XTS 语法。

```typescript
when (target.windows && target.x64) {
  import { window } from "std";

  fn main(): i32 {
    const w = window.open("XTS", 800, 480);
    if (w == null) { return 1; }
    const keys = window.keys();
    while (window.wait(w, 16)) {
      if (window.keyPressed(w, keys.escape)) { window.requestClose(w); }
      when (feature.trace && build.debug) {
        if (window.resized(w)) { std.println(window.width(w)); }
      }
    }
    window.close(w);
    return 0;
  }
} else {
  fn main(): void { std.println("Windows x64 required"); }
}
```

`--feature trace` 由编译器读取。写在 `--` 之后的内容只交给程序。VS Code 设置 `"staticTs.features": ["trace"]` 后，保存文件即可查看对应的分支提示。[完整条件语法](spec.md#when-条件编译) · [编辑器设置](../editors/vscode/README.md#compile-time-selection-and-graphics)

## 在 CPU 上变换坐标

[math](../stdlib/math.xts) 的向量和矩阵是按值复制的记录，分量均为 `f32`。可以从 `"std"` 一次导入 `math` 和 `window`，也可直接使用 `std.math`、`std.window`。函数按参数类型重载。无上下文的数值字面量仍推导为 `number`，已有的 `number` 变量传入之前要显式写 `as f32`。

```typescript
import { math } from "std";

fn main(): void {
  const point = math.vec3(1, 2, 0);
  const move = math.translation(math.vec3(10, -3, 0));
  const grow = math.scaling(math.vec3(2, 3, 1));
  const model = math.mul(move, grow);
  const p = math.transformPoint(model, point);
  std.println(p.x);
  std.println(p.y);
}
```

这里使用**列向量**。`mul(move, grow)` 先缩放再平移，所以结果为 `(12, 3, 0)`。矩阵按列构造和存放，`matrix.c2.y` 是第 3 列第 2 行。`Vec3` 占 12 字节，`Mat4` 占 64 字节。传给图形 API 前还要按目标缓冲区的对齐与填充规则核对布局。

| 操作 | 接口和约定 |
| --- | --- |
| 标量 | `pi()`、`radians(degrees)`、`abs`、`sqrt`、`sin`、`cos`、`tan`、`isFinite`。角度参数使用弧度。 |
| 向量 | `vec2/3/4` 构造 `Vec2/3/4`，按顺序传入 `x, y, z, w` 中的相应分量。`add`、`sub`、`scale(v, s)`、`dot`、`length`、`normalize` 支持三个维度，`cross` 用于三维。零向量和含非有限分量的向量归一化返回 `null`。 |
| 矩阵 | `mat2/3/4` 用同维的列向量构造 `Mat2/3/4`。`identity2/3/4()`、`transpose`、`mul(matrix, vector)`、`mul(matrix, matrix)` 支持三个维度。 |
| 仿射变换 | `translation(offset)`、`scaling(factors)`、`rotationX/Y/Z(angle)` 返回 `Mat4`。`transformPoint` 取齐次分量 1，`transformDirection` 取 0。 |
| 相机 | `lookAt(eye, center, up)` 使用右手坐标系，相机朝向局部 −Z。视点与目标重合或上向量无法确定朝向时返回 `null`。 |
| 投影 | `perspective(fovY, aspect, near, far)` 要求垂直视场角在 (0, π) 内，宽高比为正，0 < near < far。`orthographic(width, height, near, far)` 以中心为原点，宽高为正，0 ≤ near < far。非法参数返回 `null`。 |
| 透视除法 | `projectPoint(matrix, point)` 返回归一化设备坐标，近、远面深度依次为 0 和 1。齐次分量为 0 或除法产生非有限结果时返回 `null`。调用方另行判断裁剪范围。 |

[可运行示例](../examples/graphics-math.xts) · [数值、投影和 C 调用测试](../bootstrap/verify_graphics_math.py)

## 驱动窗口和输入

[window](../stdlib/window.xts) 提供窗口、消息和输入。当前实现在 Windows x64 上使用 Win32。其他目标可以导入相同的声明，`available()` 返回 `false`，`open` 返回 `null`。在 Windows 上也要检查创建结果，例如没有可用桌面、标题无效或尺寸越界时创建可能失败。

| 生命周期 | 行为 |
| --- | --- |
| `open(title, width, height)` | 默认可见、可调整大小。宽高是请求的客户区尺寸，各取 1 到 32767。标题最长 32767 个 UTF-16 码元，不能包含 NUL 或孤立代理码元。 |
| `open(options)` | `window.Options` 包含 `title`、`width`、`height`、`visible` 和 `resizable`。成功时返回 `window.Window`。 |
| `setTitle`、`setSize`、`show(w, visible)` | 返回操作是否成功。用 `width`、`height` 读取实际尺寸，用 `focused`、`minimized`、`resized` 决定本帧的更新。 |
| `poll(w)`、`wait(w, timeoutMs)` | 每次调用开始该窗口的新一帧。`poll` 立即处理消息，`wait` 可先等待输入。超时本身不会结束循环。每个窗口分别调用一次。 |
| `requestClose`、`shouldClose`、`isOpen` | 系统关闭按钮和代码发出的关闭请求都会让消息循环返回 `false`。请求后仍可读取剩余事件，直到实际关闭。 |
| `nativeHandle(w)`、`close(w)` | 在创建线程借用 HWND，失效或跨线程访问返回 0。先释放依赖此 HWND 的资源，再显式调用 `close`。重复关闭安全，复制窗口值不会复制窗口。 |

窗口的原生调用还没有经过编译器验证的分配契约。用普通模式编译窗口循环，需要 `--no-alloc` 时可单独检查纯数学模块。

### 帧状态和事件

- 在 `poll` 或 `wait` 后查询新一帧。`keyDown` 和 `mouseDown` 表示当前按住。`keyPressed`、`keyReleased`、`mousePressed`、`mouseReleased` 仅在发生变化的帧为真。在一帧内按下再松开可以同时看到两个变化。失去焦点会清除按住状态。
- `keys()` 提供 Escape、Enter、空格、Tab、退格、方向键、Shift、Control、Alt 和 WASD 的小写字段。其他键可传 Win32 虚拟键码。`buttons()` 提供 `left`、`right`、`middle`、`x1`、`x2`。
- `mouseX`、`mouseY` 以客户区左上角为原点，向右和向下为正，拖动到窗口外可为负。`wheelX`、`wheelY` 为本帧累计值，每格 120 个单位。
- `nextEvent(w)` 每次取出一条事件，取空后返回 `null`。按 `event.kind` 区分 `close`、`resize`、`focus`、`keyDown`、`keyUp`、`text`、`mouseMove`、`mouseDown`、`mouseUp`、`wheel`、`overflow`。键盘自动重复由 `keyDown.repeat` 表示，输入文本读取 `text.codepoint`。
- 每个窗口的队列独立于帧状态，最多保留 512 条事件。溢出期间丢弃后续事件，读完已保留的事件后报告一次 `overflow`。仍可查询按键状态和关闭请求。需要完整事件流的程序应逐帧排空队列。

[完整循环](../examples/window.xts) · [Win32 消息测试](../bootstrap/windows/window_test.xts)

## D3D11 首帧

在 Windows x64 桌面会话中，从仓库根目录运行。使用 v108 自举包即可。第一条命令显示一个旋转的渐变三角形，空格暂停或继续，Esc 或关闭按钮退出。第二条使用 WARP 软件设备，在隐藏窗口中完成清屏、绘制、旋转和缩放后自动退出。

```powershell
xtsc run examples/d3d11/main.xts --release --link examples/d3d11/bridge.c
xtsc run examples/d3d11/main.xts --release --feature warp --feature smoke --link examples/d3d11/bridge.c
```

| 路径 | 行为 |
| --- | --- |
| 默认 | 首选硬件设备。仅在创建设备或交换链失败时尝试 WARP，输出实际选用的路径。 |
| `--feature warp` | 指定 WARP，适合没有独立 GPU 的环境。 |
| `--feature smoke` | 固定帧序列，禁止自动切换设备。可与 `warp` 组合。 |

[XTS 主程序](../examples/d3d11/main.xts) 负责窗口、按键、顶点、变换、清屏色和提交顺序。三个顶点分别含两个 `Vec3`，每顶点 24 字节。每帧把 64 字节的列主序 `Mat4` 写入常量缓冲区，顶点着色器执行 `mul(transform, float4(position, 1))`。以客户区短边为基准修正宽高比，横竖切换时保持三角形比例。

[C 桥接代码](../examples/d3d11/bridge.c) 只为该示例链接，运行时从系统目录加载 `d3d11.dll` 和 `d3dcompiler_47.dll`。要求 D3D 功能级别 11.0，使用双缓冲的 RGBA8 交换链和内嵌 HLSL。成功翻转后每帧重新绑定目标。尺寸变化时先解绑并释放旧视图，再调整交换链缓冲区并创建新视图。最小化或客户区为空时暂停绘制，退出时先释放图形资源，再关窗口。相关接口见微软的 [Present](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/nf-dxgi-idxgiswapchain-present) 和 [ResizeBuffers](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/nf-dxgi-idxgiswapchain-resizebuffers) 说明。

v109 的桥接代码每线程只支持一个窗口，设备丢失时报告错误并退出。[验收命令](../bootstrap/README.md#windows-v109-d3d11) · [硬件与 WARP 记录](../bootstrap/results/2027-01-01-windows-x64-v109-d3d11.json)

## XFrame 图形资源

按 [ADR 0010](adr/0010-xframe.md)，v110 的可复用 GPU 接口、示例和测试在独立的 XFrame 仓库中。普通程序和上面的三角形示例可以单独构建。框架内的示例用相对导入和 `--link` 保持 v108 兼容。v111.1 起，外部项目可执行 `xtsc add ../xframe`，再通过 `import * as gpu from "xframe/gpu";` 导入公开模块。编译器读取[包清单](packages.md#xframe-和原生链接)并按需链接原生后端。

在 **XFrame 仓库根目录** 运行以下命令。单击灯塔岛窗口切换昼夜，Esc 退出。加 `-Warp` 指定软件设备。

```powershell
./build.ps1 test
./build.ps1 run -Example island
```

XFrame 的 `src/gpu.xts` 提供顶点缓冲区、HLSL 着色器、RGBA8 纹理和深度测试。接口约定见该仓库的 `docs/gpu.md`。使用 `tests/verify_gpu.py` 可在同一自举包的 stage2 和 stage3 上检查硬件与 WARP，原始记录位于 `tests/results/2027-01-01-windows-x64-gpu.json`。设备丢失后的自动恢复尚未提供。

## XFrame 批量绘制

在 XFrame 仓库运行 `./build.ps1 run -Example tiles`。单击切换 GPU 实例化、逐个绘制与 CPU 合批，Esc 退出。示例使用 `gpu.createQuadBatch`、`gpu.createTexturedShader` 和 `gpu.fillInstances`，一张纹理驱动 2,560 个方块。也可以传入自定义网格和着色器。

v111 的独立基准使用 1024 × 1024 的规则网格，在 1 到 16,384 个对象下对照三条路径。先在硬件和 WARP 上逐像素回读并核对绘制次数、顶点数与上传量，再在硬件上单独计时。CPU 准备、提交与 GPU 时间戳区间分别报告。动态更新和静态常驻数据分开比较。完整基准同时检查整程序与分模块的 XTS 内存分配，使用 [v108-r1](../bootstrap/README.md#windows-v108-r1)。

```powershell
# 在与 xtsc 平级的 XFrame 仓库中运行
$bundle = (Resolve-Path ..\xtsc\dist\xtsc-windows-x64-v108-r1).Path
py -3 -B bench/batches.py --bundle $bundle --measure --runs 5 --visible --sanitize --output build/batches.json
py -3 -B bench/samples.py build/batches.json
```

在 Ryzen 9 9955HX 和 RTX 5070 Ti Laptop GPU 上，两批各 9,000 个样本。16,384 个动态方块使用实例化时，CPU 准备与提交的合计中位数分别为 279 和 328 微秒，较逐个绘制减少 72% 和 68%。静态方块复用已上传的网格时，合批的 GPU 区间更短。这里的计时排除了显示和等待，不能用来推算应用帧率。

在 v108-r1 上，同一组矩阵的回调填充与手写循环配对耗时相差约 1% 到 3%。分模块构建下，以直接填写记录字段替代逐项调用数学构造函数，16,384 个对象的填充时间减少约 32% 到 39%。整程序构建下两种写法接近。原始方法、P95 和样本见 XFrame 的 `docs/batches.md`。与 Godot 的现有对照仅涵盖 [CPU 工作负载](performance-v108-1.md)，MultiMesh 渲染对照另行验收。

## 跨模块构造成本

**可以保留 `math.scaling(math.vec3(...))` 和 `math.vec4(...)` 的写法。** 从 v111.1 起，分模块 Release 编译可把小型、纯数值或布尔记录的简单构造函数放到调用方供 Clang 内联。该优化也适用于用户包。Debug、取函数地址和导出 ABI 保留原入口。

复测使用 XFrame 原有的 `bench/fill.xts`，统一标准库路径、运行库和 Clang。每种构建轮换执行 10 个进程，每种规模有 1,200 组配对样本。表中是 16,384 个实例的 CPU 时间，单位为微秒。每次填充后校验矩阵字节，计时段内没有 GPU 指令或回读。

| 构建 | 构造函数中位数 | 构造函数 P95 | 直接填字段中位数 | 同一轮字段耗时 / 构造耗时的中位数 |
| --- | ---: | ---: | ---: | ---: |
| v108-r1 分模块 | 497.70 | 608.30 | 338.80 | 0.6802 |
| v111.1 分模块 | 323.45 | 384.80 | 321.60 | 1.0024 |
| 两版整程序，EXE 相同 | 252.10 | 283.10 | 252.65 | 1.0023 |

分模块下，构造函数写法的中位数缩短了约 35%。在 XFrame 的 `bench/compare_fill.py` 上独立复测，相同的三份程序得到 397.60 → 212.50 微秒，直接写字段为 212.70 微秒。两轮绝对耗时有波动，新版的字段与构造配对比值分别为 1.0024 和 0.9981。两轮分模块仍分别比整程序多用约 71 和 38 微秒，跨模块回调等成本需要单独测量。这些数字只描述矩阵填充，不能外推为整帧或 GPU 加速。[编译器专项及复现](../bootstrap/README.md#windows-v1111) · [本机记录](../bootstrap/results/2027-01-01-windows-x64-v111-1.json)
