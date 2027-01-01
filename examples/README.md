# XTS 示例

从仓库根目录执行。`xtsc` 指向本机已自举的编译器。

## 整数和字符串分派

Windows v116 的 [value-switch.xts](value-switch.xts) 用字符串常量匹配页面名称，再按函数返回的整数选择标题。每个分支都有独立的块。省略 `default` 时，未匹配的输入会继续执行后面的语句。下面的命令依次输出“歌词”“媒体”“主页”。

```powershell
xtsc run examples/value-switch.xts --release --no-alloc
```

## 原生字符串借用

Windows v115 的[示例入口](native-borrow/main.xts)把 10,000 个动态百分比字符串传给[同步包装](native-borrow/labels.xts)。[C 函数](native-borrow/reader.c)只读取长度。下列命令输出 `48890`，运行时报告的 `allocatedBytes` 与 `heapUsed` 均为 0。

```powershell
xtsc run examples/native-borrow/main.xts --release --metrics --link examples/native-borrow/reader.c
xtsc examples/native-borrow/main.xts --release --explain-alloc --json
```

原生端如需留存文本必须先复制。`borrow` 只约束参数寿命，调用仍需 `unsafe`。详见[原生字符串参数借用](../docs/spec.md#原生字符串参数借用)。

## 记录数组和静态表

`xtsc run examples/record-arrays.xts --release --no-alloc` 依次打印 `3` 和 `true`。[记录数组](record-arrays.xts) 演示静态记录表、只读切片、按表长创建可空槽位，以及取出、写回和清空槽位。

## 模块常量

`xtsc run examples/module-constants.xts --release --no-alloc` 依次打印 `Views`、`9` 和 `42`。[入口](module-constants.xts) 用 [视图模块](constants/views.xts) 的导出常量确定窗口数组长度。也可以用 `import { ViewCount } from "./constants/views";` 导入后写 `Array<i32, ViewCount>`。

## 条件编译和图形基础

Windows x64 v108 [安装与验证](../bootstrap/README.md#windows-v108) · [使用说明](../docs/graphics.md)

| 命令 | 预期结果 |
| --- | --- |
| `xtsc run examples/when.xts --feature trace` | Windows 调试构建打印 `windows` 和 `11`，加 `--release` 或去掉 `--feature trace` 时只打印 `11`。 |
| `xtsc run examples/graphics-math.xts --no-alloc` | `f32`、`Vec3`、`Mat4` 的大小分别为 4、12、64 字节。向量长度为 5，变换后坐标为 (12, 3, 0)。 |
| `xtsc run examples/window.xts` | 显示原生窗口，左键点击更新标题，调整大小打印客户区尺寸，按 Escape 或点击关闭按钮退出。 |
| `xtsc run examples/window.xts --feature smoke` | 在 Windows 桌面会话中创建隐藏窗口，打印 `window ok` 后自动关闭。 |
| `xtsc run examples/d3d11/main.xts --release --link examples/d3d11/bridge.c` | 显示[旋转的 D3D11 三角形](../docs/graphics.md#d3d11-首帧)。空格暂停或继续，Esc 退出。加 `--feature warp --feature smoke` 用软件设备运行隐藏窗口检查。 |

## 其他原生示例

按本机自举目录替换下面的示意路径。

```sh
xtsc=target/self-host/work-18-v66-candidate/stage2/xtsc
"$xtsc" run examples/main.xts
"$xtsc" run examples/composition.xts
"$xtsc" run examples/Counter.xts
"$xtsc" run examples/v-object.xts
"$xtsc" run examples/local-storage.xts
"$xtsc" run examples/Player.xts
"$xtsc" run examples/player-position.xts
"$xtsc" run examples/map.xts
"$xtsc" run examples/typed-map.xts
"$xtsc" run examples/set.xts
"$xtsc" run examples/non-null.xts
"$xtsc" run examples/json.xts
"$xtsc" run examples/time.xts
"$xtsc" run examples/fs.xts
"$xtsc" run examples/net-ipv6-loopback.xts
"$xtsc" run examples/net-loopback.xts
"$xtsc" run examples/net-udp-loopback.xts
"$xtsc" run examples/net-udp-ipv6-loopback.xts
"$xtsc" run examples/net-async-loopback.xts
"$xtsc" run examples/net-async-server.xts
"$xtsc" run examples/http-health-server.xts
"$xtsc" run examples/callbacks.xts
"$xtsc" run examples/closures.xts
```

| 示例 | 可以看到什么 |
| --- | --- |
| [main.xts](main.xts) 和 [core.xts](core.xts) | 从相对模块导入切片求和，使用 `std` 打印结果 |
| [inference.xts](inference.xts) | 局部类型推导。可加 `--check --json` 查看类型提示 |
| [value-copy.xts](value-copy.xts) | 构造一个坐标点，复制后移动副本，打印两个点验证值语义 |
| [Counter.xts](Counter.xts) | 原生引用类用构造器初始化字段，跨函数传递同一实例并修改，经别名读出 42，独立实例仍为 41 |
| [standard-library.xts](standard-library.xts) | 从 `"std"` 组合导入模块。用 `res.Result` 检查端口解析结果，用 `collect.Map` 生成 `{"port":8080}`。 |
| [bytes.xts](bytes.xts) | 将 `XTS 你好` 编码成 10 字节，拆开一个中文字符再拼回，验证单块解码失败、完整数据成功。 |
| [windows/list-directory.xts](windows/list-directory.xts) | Windows 自举版。`xtsc run examples/windows/list-directory.xts -- examples/windows` 按系统枚举顺序逐行打印名称。使用 `listing.names.forEach`，无需手动分配缓冲区。 |
| [windows/file-ops.xts](windows/file-ops.xts) | Windows 自举版。`xtsc run examples/windows/file-ops.xts -- "临时 目录"` 创建新目录，写入中文文件、打印字节数、重命名，再删除文件和目录。若目录已存在会直接退出。 |
| [windows/copy-bytes.xts](windows/copy-bytes.xts) | Windows 自举版。`xtsc run examples/windows/copy-bytes.xts -- "输入.bin" "副本.bin"` 逐字节复制文件。目标存在时替换，默认最多读 16 MiB。 |
| [windows/config-path.xts](windows/config-path.xts) | Windows 自举版。`xtsc run examples/windows/config-path.xts -- --check "项目 文件/配置.json"` 校验 JSON。用 `--copy "副本.json"` 替代 `--check` 会在校验后写入并读回目标文件。省略选项只打印路径。未指定输入时依次使用 `XTS_CONFIG`、工作目录下的 `config.json`。 |
| [v-object.xts](v-object.xts) | 动态对象共享身份，支持嵌套、自有属性、字符串键和受检类型转换，输出 `42 XTS 完成` |
| [local-storage.xts](local-storage.xts) | 局部类实例、数字字符串和拼接结果可使用作用域内的存储，函数返回的字符串在调用方仍可读取。输出 `local=42` 和 `saved=42`。 |
| [non-null.xts](non-null.xts) | 在已知存在的 Map 查询上使用 `!`，直接打印缺键查询和字面量 `null` |
| [nullable.xts](nullable.xts) | 可选参数可省略或显式传 `null`。空字符串和整数零保留自己的值。 |
| [set.xts](set.xts) | 集合按内容去重，打印大小和存在状态，通过别名删除元素 |
| [typed-map.xts](typed-map.xts) | 同一程序中使用字符串键、字符串值和布尔值；取出 0、空串、false 并区分缺键 |
| [map.xts](map.xts) | 原生整数 Map 区分零值与缺失，删除后经别名重新插入，扩容后读到 257 个键 |
| [json.xts](json.xts) | 将 OC 实例写成 `{"value":1}`，解析文本，再按键读取数值 |
| [Player.xts](Player.xts) | 将动态生成的名字保存在类字段中，打印两个玩家的 JSON，再通过别名修改第一个玩家的名字 |
| [player-position.xts](player-position.xts) | 构造器将坐标复制进玩家。通过玩家的别名移动时，原坐标和移动前的快照各自独立。输出 `{"position":{"x":7,"y":7}}`。 |
| [composition.xts](composition.xts) | 用嵌套记录组合移动状态，通过普通函数返回更新后的玩家 |
| [math.xts](math.xts)、[time.xts](time.xts) 和 [bitwise.xts](bitwise.xts) | 数学 API、UTC 日期换算、位运算和移位 |
| [io.xts](io.xts) 和 [fs.xts](fs.xts) | 使用 `fs` 读写文件、枚举和修改目录 |
| [net-loopback.xts](net-loopback.xts) | 在 `127.0.0.1` 用临时端口跑通 TCP 的双向收发、EOF 和关闭 |
| [net-ipv6-loopback.xts](net-ipv6-loopback.xts) | 在 `::1` 用 IPv6 TCP 完成双向收发、EOF 和关闭 |
| [net-udp-loopback.xts](net-udp-loopback.xts) | 在 `127.0.0.1` 发送 UDP 数据报，核对内容、发送方地址和端口 |
| [net-udp-ipv6-loopback.xts](net-udp-ipv6-loopback.xts) | 在 `::1` 发送 UDP 数据报，直接用接收结果的来源地址回包 |
| [net-async-loopback.xts](net-async-loopback.xts) | 在同一循环等待 TCP 和定时器，定时器触发后才发送第一条数据 |
| [net-async-server.xts](net-async-server.xts) | 两个 worker 各处理两条连接，启动时打印临时端口。一个客户端空闲时另一个仍可获得回包，发送字节 `42` 会收到 `43`。 |
| [http-health-server.xts](http-health-server.xts) | 启动后打印回环端口。`GET /health` 返回 200，`GET /hello` 返回中文正文，`POST /echo` 原样回显最多 16 KiB 的固定长度或分块上传正文。同一连接最多顺序处理 16 个请求。 |
| [http-typed-pipeline.xts](http-typed-pipeline.xts) | 启动后打印回环端口。向 `/count` POST `42` 得到 `201` 和 `accepted 42`。静态泛型 `pipe` 从解码函数和校验函数推导类型。HTTP 正文校验通过后交给接收 `Request<Count>` 的处理函数，解码或校验失败返回 `400`。 |
| [http-fetch-async.xts](http-fetch-async.xts) | 客户端等待 `http.fetch` 时，同一事件循环的回环对端处理连接并触发定时器，然后回包。 |
| [callbacks.xts](callbacks.xts) | 声明无捕获箭头，将具名函数和箭头传入同一个带类型的回调参数，输出 `callback`、`42`、`42` |
| [closures.xts](closures.xts) | 返回能修改外层局部的计数器，验证不同工厂调用各自计数，输出 `41`、`42`、`10` |
| [ffi.xts](ffi.xts) 和 [unsafe.xts](unsafe.xts) | 调用 libc、指针操作、volatile 访问和 `asm("nop")` |
| [api.xts](api.xts) 和 [abi.xts](abi.xts) | 导出 C ABI 和显式原生函数声明。用 `--emit=dylib` 或 `--emit=decl` 处理 `api.xts` |
| [codegen.xts](codegen.xts) | 固定数组和只读切片，程序退出码为 `42` |
| [bounds.xts](bounds.xts)、[runtime-bounds.xts](runtime-bounds.xts) 和 [overflow.xts](overflow.xts) | 常量越界在检查时失败，动态越界和整数溢出在运行时触发 trap |

## TypeScript 兼容性

[15 个 TypeScript 用例和复测命令](typescript-compatibility/README.md)覆盖当前可以直接迁移的语法和已知差异。另有三个实际运行对照，其中一个复用相对模块用例。

[hello.ts](typescript-compatibility/convert/hello.ts) 和 [main.ts](typescript-compatibility/convert/main.ts) 可通过 `ts2xts` 自动转换和原生运行。

[generics.ts](typescript-compatibility/convert/generics.ts) 演示泛型单态化、默认/重命名导入、再导出和命名空间类型。

[closures.ts](typescript-compatibility/convert/closures.ts) 演示返回闭包、共享可写捕获、函数参数及循环的逐次捕获。

[arrays.ts](typescript-compatibility/convert/arrays.ts) 演示数组别名、空洞、`map/reduce` 和字符串连接。

[project/tsconfig.json](typescript-compatibility/convert/project/tsconfig.json) 演示 JSONC 配置、继承、路径别名和项目入口发现。

```sh
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/main.ts \
  --compiler target/self-host/work-1-v49-http-health-candidate/stage2/xtsc
```
