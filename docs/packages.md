# 本地依赖包

Windows x64 自举编译器从 v111.1 开始支持本地 XTS 包。应用保存 `xts.json` 和可选的 `xts.lock`，编译时直接使用依赖目录里的源码。可以把库放在应用旁边，也可以放在应用的 `vendor/` 下。当前不需要包服务器或全局安装目录。

[GitHub 包提案](adr/0011-github-packages.md)讨论按提交锁定、SHA-256 校验、用户级共享存储及同一程序内多个版本。Windows v121 仍只接受本页的本地依赖声明。

## 先跑一个例子

在 xtsc 仓库根目录打开 PowerShell。下面的例子也随便携包分发，解压后可在包的 `sources` 目录执行，把第一行的路径换成 `..\stage2\xtsc.exe`。

```powershell
$xtsc = (Resolve-Path .\dist\xtsc-windows-x64-v121\stage2\xtsc.exe).Path
& $xtsc deps examples/packages/demo/main.xts
& $xtsc run examples/packages/demo/main.xts --locked --release --incremental --no-alloc
```

[应用](../examples/packages/demo/main.xts)打印 `42`。它只依赖库公开的名字，库可以自己安排文件位置。

```xts
import * as geo from "geometry/point";

fn main(): void {
  const p = geo.point(20, 22);
  std.println(p.x + p.y);
}
```

[库清单](../examples/packages/geometry/xts.json)把 `geometry/point` 指向[实现](../examples/packages/geometry/src/point.xts)。如需支持 `import { point } from "geometry"`，把 `"."` 也映射到同一文件。

```json
{
  "name": "geometry",
  "version": "1.0.0",
  "exports": { "./point": "./src/point.xts" }
}
```

## 排查旧版编译器

如果已经声明依赖，仍看到 `unknown package; use std, a registered standard module or a relative module path`，先在应用目录执行 `Get-Command xtsc -All` 和 `xtsc deps <入口文件>`。旧版编译器不支持 `deps`，可按[安装步骤](../bootstrap/README.md#windows-全局安装)更新全局命令。若只有 VS Code 报错，检查 `staticTs.compilerPath` 是否固定到了旧版，保存文件触发重新检查。

## 添加和移除

在应用目录执行。下面的例子假设依赖目录是相邻的 `geometry`，应用已有 `main.xts`。`xtsc init` 创建的项目同样适用。

```powershell
& $xtsc add ../geometry
& $xtsc lock
& $xtsc deps main.xts --json --release
& $xtsc run main.xts --release --locked
```

1. `add` 读取目标目录的 `xts.json`，要求有有效包名和至少一个公开入口。它在**当前目录**创建或更新[应用清单](../examples/packages/demo/xts.json)，记录相对路径和目标声明的版本。Windows 命令行允许反斜杠，写入清单时统一用 `/`。
2. 再次添加相同依赖保持内容不变。遇到已声明的其他路径或版本时会报错。要升级，修改应用清单中的路径或精确版本，或先 `remove geometry` 再重新添加。
3. `remove geometry` 只删除当前应用的声明，保留依赖目录。更新源码里的导入后重新执行 `lock`。清单编辑保留无关字段的原文，遇到非法清单会停止。
4. `add`、`remove` 和 `lock` 都只操作当前目录。编译、检查和 `deps` 从**入口文件所在目录**向上寻找最近的 `xts.json`，所以从仓库根目录运行子项目不需要切换目录。

## 解析规则

```json
{
  "name": "demo",
  "dependencies": {
    "geometry": { "path": "../geometry", "version": "1.0.0" },
    "palette": "./vendor/palette"
  }
}
```

- 清单采用 UTF-8 JSON。支持 `name`、`version`、`dependencies`、`exports`、`native`。应用可以省略包名和版本。未知字段、重复键、空字符串和错误类型都会产生定位到清单的诊断。
- 包名以小写英文字母开头，后面允许小写英文字母、数字、`-`、`_`。`std`、标准模块名及兼容名 `result` 保留。版本是精确标签，如 `1.0.0` 或 `0.2.0-dev`。短写的路径没有版本约束。每条路径都相对于**声明它的清单**。
- 每个包只能按名称导入自身和直接声明的依赖。应用若要使用某个传递依赖，需单独声明。图内同名包须解析到同一个目录。即使模块之间没有环，包之间的环也会报错。
- `exports` 只允许精确匹配，`"."` 代表包本身，`"./foo/bar"` 代表子入口。目标必须是包内的 `./...xts` 文件。未列出的私有模块仅供包内相对导入使用。包内相对导入不能越过包根或进入另一个含清单的子目录。
- 没有清单的程序保留原有的相对导入和标准模块行为。成员补全、定义跳转与常驻检查使用相同的解析规则。改清单后再次检查会读取最新内容。

## 锁文件与 CI

普通编译只跟随当前入口经 `when` 筛选后用到的依赖。`deps` 展示这次解析的包、直接依赖和原生链接输入。它支持 `--json`、`--release`、`-O0`、`--feature` 和 `--std`，不执行程序或链接。查看图后仍应使用 `--check --json` 做类型检查。

`xtsc lock` 遍历全部已声明依赖，包括未激活的分支。它生成[可提交的锁文件](../examples/packages/demo/xts.lock)，根包排在第一位，其余包和每个包的依赖按名称排序。相同的依赖关系在不同机器上使用同一组相对路径即可。没有名字的根包显示为 `$root`。

```powershell
& $xtsc lock --check
& $xtsc --check --json --locked main.xts
& $xtsc main.xts --locked --release -o app.exe
```

`lock --check` 和 `--locked` 只读检查，锁缺失、路径或版本变化、依赖无法解析时返回失败。普通构建及增删依赖都不会隐式改锁。锁记录包名、解析出的版本和依赖路径，允许继续编辑本地 XTS、C 源码、导出表和链接配置。需要精确复现源码时，还要用版本控制固定相关目录的内容。当前没有远程下载、版本区间求解、发布或安装脚本。

## XFrame 和原生链接

当应用和 XFrame 是相邻目录时，在应用中执行 `xtsc add ../xframe` 和 `xtsc lock`。按需导入 `xframe/window`、`xframe/graphics`、`xframe/gpu` 或 `xframe/win/overlay`。例如，只有窗口的应用不会额外链接绘图库。XFrame 的原生规则与其他包使用同一机制。

```json
{
  "name": "drawing",
  "exports": { "./canvas": "./src/canvas.xts" },
  "native": {
    "windows": {
      "./src/win/canvas.xts": ["./src/win/canvas.c", "lib:d2d1", "lib:dwrite", "lib:gdi32"]
    }
  }
}
```

- `native` 的第一层是 `windows`、`macos` 或 `linux`，第二层是实际加载的包内模块路径。通过包名导入后，只要当前平台选中了该模块，就会加入对应的链接项。可把规则挂在私有后端上，让 `when` 和实际导入图决定是否需要后端。
- 链接输入支持包内 `.c`、`.o`、`.obj`、`.a`、`.lib` 文件和 `lib:名称`。系统库转换为 `-l名称`，同一路径和库名去重。包不能提供任意编译器参数。只有可执行文件和动态库构建执行最终链接。原生代码拥有与程序相同的权限，只使用可信来源的依赖。
- 框架内部只使用相对导入的旧脚本仍可自行指定 `--link`。有原生链接项时不接受 `--no-gc` 或 `--no-alloc`，因为编译器无法验证该段外部实现的分配行为。
- 链接配置或 C 源码变化会在下次链接中生效，未变化的 XTS 模块仍可复用。`--emit=c` 和 `--emit=obj` 的调用方可用 `deps --json` 检查需要自行链接的输入。

在 Windows v116.1 及以上版本，开发构建可以使用 `xtsc src/main.xts --locked --release --incremental --cache-dir .xts-cache --verbose`。包声明和 `--link` 提供的 `.c` 每次都经过预处理。展开后的源文件、头文件和编译配置没有变化时，复用已校验的原生对象。只修改 XTS 函数时可以看到 `native C object cache hit`。外部目标文件、静态库和系统库也会影响最终产物。使用自己控制的缓存目录，将其加入版本控制忽略列表。用 `--no-cache` 可以绕过缓存核对构建结果。

从 [Windows v116.2](../bootstrap/README.md#windows-v1162) 起，分模块 EXE 构建还可以复用同一入口最近一次符合条件的链接产物。使用固定的随包工具链时，`executable cache hit` 表示当前对象、库和参数通过校验。v116.2-r1 还会在发布锁内逐字节核对已有 EXE，内容相同时保留原文件，缺失或内容不同时从缓存恢复。`miss` 会重新链接，成功后更新缓存。无法确认间接输入时报告 `unavailable` 并实际链接。DLL、整程序构建以及指定 `LIB` 或 `LIBRARY_PATH` 的构建保留常规链接。使用 MSVC 生成宿主库时，将其专用的 SDK 搜索路径限定在对应步骤，运行 xtsc 前恢复调用者原有的环境。

## 以二进制形式提供库

Windows v114 的源码包可以通过 `export const` 共享[只读记录表](spec.md#模块常量与定长数组)。从 `ui/views` 导入 `views` 后，可以用 `views.items.length` 确定本地数组的容量，也可以把表传给接受 `Slice<Item>` 的同步 XTS 函数。表和记录切片不进入生成的原生声明。需要向 C 调用方提供数据时，可显式导出受支持的标量查询函数。

库作者可用 `xtsc api.xts --emit=decl` 生成 `api.d.xts`，用 `xtsc api.xts --emit=obj --release` 生成 `api.obj`。把这两个文件放在库清单旁边，声明公开入口和对应的链接项。

```json
{
  "name": "numeric",
  "exports": { ".": "./api.d.xts" },
  "native": { "windows": { "./api.d.xts": ["./api.obj"] } }
}
```

调用方使用 `import { twice } from "numeric";`，调用原生声明时仍需 `unsafe`。如果把目标文件打成静态归档，替换链接项即可。Windows x64 的专项使用同一份声明依次验证了 LLVM-MinGW 生成的 `.obj`、`.lib` 和 `.a`。发布二进制时，应同时提供匹配的声明、目标架构及工具链信息。

Windows v115 起，`--emit=decl` 会保留编译器证明的[字符串借用](spec.md#原生字符串参数借用)。例如同步读取并且不保存输入的 `label` 会在生成声明中带上 `borrow text: string`。源码包也可以在原生模块的 `declare fn` 上逐参数标注。修改原生保留策略时需同步更新声明和二进制，调用方需要重新编译。原生符号和 C 头文件不会随借用标记变化。

[专项测试](../bootstrap/verify_packages.py) · [导入成本对照](../bench/packages.py) · [Windows 验收](../bootstrap/README.md#windows-v116)
