# XTS v0.1 技术规格

**状态** macOS arm64 与 Windows x64 已本机自举，正式发布待验收 · 2027-01-01

XTS 编译器已能从 `.xts` 模块经静态检查生成 C11，再交由 Clang 生成原生产物。macOS arm64 和 Windows x64 均使用各自的固定 Rust seed，两个宿主也可从各自已验证的 stage2 重建。`.xts` 统一承载实现和原生声明。当前验收与后续推进见[项目状态](status.md)。

## 1. 产品和交付范围

XTS 是面向系统编程的静态 TypeScript 方言。它保留 TypeScript 的语法和编辑器体验，将可验证的代码编译成机器码，输出可执行文件、目标文件和 C ABI 库。程序可以在安全代码里使用高级抽象，也可以在显式 `unsafe` 边界内操作指针、调用原生库和使用内联汇编。

XTS 的原生语义由本规格定义。语言特性以 `.xts` 程序在 `xtsc` 上的静态诊断和执行结果验收。当前阶段暂停 TypeScript 迁移开发。[语言路线图](roadmap.md#原生-xts-语言主线)

编译器可以依赖 Node.js 和 Clang。纯原生产物只携带所使用的项目运行库及正常的系统依赖。需要兼容旧 npm 包的程序显式启用 Node.js 兼容运行时。

| 阶段 | 交付范围 |
| --- | --- |
| v0.1 原生编译 | macOS arm64 宿主目标。静态子集、安全切片、跨模块泛型、可执行文件、`.o`、C ABI 导出和增量构建。 |
| v0.1 原生互操作 | 宿主指针和内联汇编、静态归档 `.a`、动态加载 `.dylib`。 |
| v0.1 npm 兼容 | 显式适配器、常驻 Node.js 子进程、CJS、ESM 和与目标匹配的 Node-API `.node`。 |
| 轻量 FaaS（设计中，尚未实现） | 先验证受信原生调用的上下文、挂起与清理，后续再验收共享调度和隔离。见 [FaaS 隔离 ADR](adr/0002-faas-runtime-isolation.md)。 |
| Windows x64 | LLVM-MinGW UCRT 宿主，支持整程序缓存、分模块增量构建、`.exe`、`.obj`、`.dll` 与 C ABI 导出。已验证通过包清单使用 `.lib` 和 `.a` 静态归档，DLL 导入库发布待验收。默认使用固定 seed 离线恢复。[Windows 自举](../bootstrap/README.md#windows-离线恢复) |
| 后续平台 | Linux `.so` 由目标宿主工具链与测试环境验收。 |
| 后续高级抽象 | 扩展引用类字段类型、动态接口分派和闭包，按需链接托管运行库。 |

`.ts` 适配层已支持泛型函数单态化、闭包转换和普通类。函数值使用代码编号、环境指针与身份编号，捕获绑定通过共享 cell 保留赋值和迭代语义。普通类通过实例指针共享字段，按身份编号比较。入口级分配区在正常结束时统一回收，长期运行的可达性回收与原生 XTS 的闭包和类语法继续推进。 [转换工具](../tools/typescript/README.md)

`.ts` 数组使用共享状态与按需分配的页，保留空洞、稀疏索引、`undefined`、长度与别名语义。基本类型、函数和嵌套数组支持常用回调方法及 `for-of`。兼容值附带定义标记，动态返回值使用标签联合，保留 `void` 函数的实际返回值和 JavaScript 的宽松/严格相等。数组 `join` 使用堆上的显式栈遍历，检测当前路径中的循环，线性收集片段并一次拷贝。遍历临时存储在连接完成后释放，结果由入口分配区管理。辅助 C 文件进入转换清单的 `links`，由运行入口自动链接。 [数组运行时](../tools/typescript/array-runtime.cjs) · [连接遍历](../tools/typescript/join-runtime.cjs) · [兼容值](../tools/typescript/dynamic-runtime.cjs)

`.ts` 项目入口自动查找最近 `tsconfig.json`，也可通过 `--project/-p` 指定配置。JSONC、继承、根文件选择、环境声明、`paths/baseUrl/rootDirs` 和 NodeNext 条件模块由 TypeScript Compiler API 处理，缺省开启 strict，配置指定的检查选项参与检查。全部配置根文件接受诊断，原生生成使用入口的导入图；同一真实文件的声明符号统一。配置与继承文件的摘要进入转换清单，多项目 `references` 构建待实现。 [项目配置](../tools/typescript/project.cjs)

`.ts` 模块有独立的初始化状态，ESM 先执行运行时依赖，CommonJS 在 TypeScript 发射的 require 位置执行依赖，共享模块只执行一次。导出变量、命名空间和再导出使用同一个共享 cell。默认表达式导出保存快照，显式默认再导出保留实时绑定。CommonJS 每条值 import 还保留独立就绪状态，声明位置前的读取或调用触发 ReferenceError，保护先于调用实参求值。类型导入、类型再导出及默认规则擦除的未使用导入保留依赖检查，初始化遵循 TypeScript 的导入擦除规则。`noCheck` 继续接受独立原生约束，包括类型值使用和导入绑定写入的拒绝。 [模块状态示例](../examples/typescript-compatibility/convert/module-state/main.ts)

NodeNext 的 ESM → CommonJS 具名与 namespace 导入保留合成命名空间快照。快照在首次 ESM 命名空间初始化时复制绑定，数组内容等共享状态继续共享，重新赋值 CommonJS 导出变量不会更新快照。ESM 默认导入 CommonJS 的 `module.exports` 对象尚待表示，使用时返回 `unsupported_import`。 [转换工具](../tools/typescript/README.md)

星号导出冲突按运行时绑定身份判定。CommonJS 合成绑定由模块和导出名确定，namespace 声明由所属模块和声明位置确定，具名再导出继承目标绑定。显式导出覆盖同名星号导出，未被访问的冲突导出允许模块初始化。具名导入冲突导出时报 `ambiguous_export`。当前对冲突 namespace 成员的读取同样报该诊断，其 JavaScript 缺失值读取语义待实现。 [模块适配](../tools/typescript/convert.cjs)

对象简写属性按实际值绑定检查，`import type` 的简写引用同样返回 `type_only_value`。跨实现文件使用脚本全局变量或函数需要显式导出与导入，缺少运行时模块绑定时返回 `unsupported_global`。相同物理文件经 symlink 加载仍按同一来源处理。 [转换工具](../tools/typescript/README.md)
| 实验轨道 | 裸机目标、板级启动、链接脚本、MMIO 和 QEMU 测试通过显式实验开关启用，独立验收。 |
| 自举轨道 | Rust seed 只负责可信引导和灾难恢复。XTS 编译器完成 stage1、stage2、stage3 自编验证后，常规构建不再需要 Rust。详见 `docs/adr/0001-self-hosting.md`。 |

## 2. 语言语义

### 2.1 静态子集和模块

- 接受 `const`、`let`、直接函数调用、分支、循环和显式返回。`break;` 退出最内层循环，`continue;` 开始最内层循环的下一次迭代。`for` 的 `continue;` 先执行更新表达式。两种语句限于循环体内，首版支持无标签形式。源码模块使用 `.xts`，语法基于 TypeScript。固定宽度整数、切片和原生操作使用编译器识别的类型和函数声明。
- `if` 可以写成 `if (condition) statement` 或 `if condition { ... }`。省略圆括号时，条件后必须有花括号块。`else if` 使用同样的规则，条件要求 `boolean`。`if const value = init; condition { ... }` 先求值一次并建立只读绑定。该绑定在条件、成功分支与 `else` 中可见，整条 `if` 结束后恢复外层作用域。初始化表达式和分号必填，条件之后须有花括号块。 [示例](../examples/if-initializer.xts)
- 未标注类型的 `let` 和 `const` 从初始化表达式单向推导类型，覆盖字面量、数组、函数调用、成员长度和索引结果。标注类型仍优先，并检查初始化表达式能否赋值给该类型。函数参数和返回类型保持显式。数值字面量在没有固定宽度上下文时推导为 `number`，需要原生整数时写显式注解。
- 同一个 `.xts` 模块可以混写函数实现、原生声明和记录。函数实现写作 `fn name(...): T { ... }`。原生声明写作 `declare fn name(...): T;`。两者都可加 `export` 供其他模块导入。可选的 `from "native_symbol"` 指定链接符号，省略时使用声明的函数名。调用本地或导入的原生声明都要求 `unsafe`。类和接口的方法仍用 `name(...): T`。
- 同名函数通过不同的参数个数或参数类型重载。调用先匹配参数个数，再按每个实参比较匹配程度，精确类型优于现有隐式转换。若多个候选中有唯一候选在所有参数位置均不劣于其他候选，且对每个其他候选至少有一处更优，即选定该签名。其他多解情形报告歧义并列出候选。返回类型只用于检查调用结果。未标注的整数形式字面量以 `number` 参与匹配。
- 普通导入可见同名函数中标记 `export` 的重载。`--emit=decl` 为每个导出的实现生成一条原生声明。同名的多个 XTS 实现使用带参数签名后缀的链接符号，新增首个重载时需要同步更新对应二进制和声明。多个 `declare fn` 重载可通过 `from` 绑定各自的原生符号，选定原生重载后按原生调用规则检查 `unsafe`。
- 编译入口和相对导入只读取 `.xts` 源文件。无扩展名的 `foo` 依次查找 `foo.xts` 和 `foo/index.xts`。显式路径必须使用 `.xts` 扩展名。
- `--emit=decl` 生成导出实现的原生 ABI 声明及签名所需的记录布局，无法跨 ABI 的签名会报错。默认输出 `<输入名>.d.xts`，也可用 `-o` 指定其他 `.xts` 路径。生成文件使用普通 `.xts` 语义，调用方导入声明并链接对应的原生产物。
- 原生模块使用可静态解析的相对导入、编译器内建模块和[本地依赖包](packages.md)。可导出函数、类型、[标量常量和只读表](#模块常量与定长数组)。npm 入口通过适配器显式绑定，由 Node.js 解析包内依赖。
- 自举驱动从入口文件向上查找最近的 `xts.json`。包名区分大小写，标准模块名保留。按名称访问自身或直接依赖时，`pkg` 与 `pkg/path` 分别精确匹配 `exports` 的 `.` 和 `./path`。相对导入限于所属包，不能进入嵌套包。每条依赖路径相对于声明它的清单，同名包须指向同一目录。显式版本必须精确匹配。
- 普通编译按条件选择后的导入解析包。通过包名导入时，`native` 按当前目标和实际加载的模块选取包内文件与系统库。`xtsc deps` 显示本次的解析和链接计划。`xtsc lock` 记录全部声明的依赖及传递依赖，`--locked` 要求 `xts.lock` 与解析结果一致。锁定范围为名称、相对路径、版本和依赖关系，源码仍可修改。
- 标准库根命名空间 `std` 默认可用，`std.println(1)` 和 `std.json.parse("{}")` 无需导入。裸函数名仍需导入。支持 `import { collect, fs, json, res } from "std"`，保留 `import * as std from "std"`、`import * as lib from "std"` 和独立模块导入。见[标准库入口与大小写](#标准库入口与大小写)。
- `std` 还导出 `abs`、`min`、`max`、`floor`、`ceil`、`round`、`trunc`、`sqrt`、`cbrt`、`pow`、`exp`、`log`、`log2`、`log10`、`sin`、`cos`、`tan`、`asin`、`acos`、`atan`、`atan2`、`hypot` 和 `fmod`，浮点函数沿用宿主 C 数学库的非有限值、定义域和舍入行为。`abs` 有 `number` 与 `i32` 重载，`i32` 的最小值 `-2147483648` 触发语言级整数溢出 trap，不调用 C 的未定义行为。相对模块也支持命名空间导入。可通过 `alias.function(...)` 调用导出的函数，通过 `alias.Type` 引用导出的类型，也可直接具名导入。标准库导入进入静态依赖图。基础运算、模板插值和基本类型的 `.toString()` 属于语言语义。
- `time` 提供 `unixMillis`、`monotonicNanos`、`utcFromUnixSeconds`、`utcFromUnixMillis`、`unixSecondsFromUtc`、`utcIso` 和 `formatUtc`。`unixSecondsFromUtc` 用 `UnixSecondsResult` 返回成功秒值或 1 到 5 的稳定字段错误码，多个字段同时非法时按 `1 > 5 > 2 > 3 > 4` 选择代码。`utcIso` 对 9999 年以后的扩展年份添加 ISO 8601 正号。格式化函数信任调用方提供的 `DateTime` 字段。`DateTime` 是用于注解和记录字段的类型，通过 UTC 工厂构造，不能作为函数直接调用。`std`、`time`、`os`、`fs` 的函数只在当前 XTS 编译单元内使用。
- 通过 `import * as fs from "fs"` 或具名导入使用文件和目录接口。`readFileInto(path: Slice<u8>, destination: MutSlice<u8>): FileReadResult` 最多写入目标长度字节，并在目标已满且文件仍有剩余内容时返回 `truncated: true`。`writeFile(path: Slice<u8>, data: Slice<u8>): FileWriteResult` 在目标父目录内创建 `0700` 的 `.xts-io.*` 暂存目录和 `publish.*` 文件，完成写入、刷新、权限恢复和文件同步后，以 `(st_dev, st_ino, 类型)` 核对暂存目录与文件，再用 `renameat` 原子发布。既有普通文件只复制完整权限位，发布后的 owner 和 group 是调用进程的 effective uid 和 gid，ACL、扩展属性与时间戳不保留。guard 描述符保持暂存 inode 到最终检查结束，暂存项缺失、变为符号链接或换成不同 inode 时返回码 12 并保留旧目标。成功后按名字清理自有暂存项只在父目录无 group/other 写权限或带 sticky 位时执行，其他可写父目录允许遗留空暂存目录，unowned 条目不会被删除。目标路径是有效符号链接且链接目标为普通文件，或是悬空符号链接时，替换链接本身而保留目标内容；链接目标为目录等非普通节点时返回码 4。`fileSize(path: Slice<u8>): FileSizeResult` 返回普通文件字节数。读取和大小查询以 `O_NONBLOCK|O_CLOEXEC` 打开路径一次，再对同一描述符执行 `fstat` 并核对普通文件类型，因此并发替换为 FIFO、设备或目录时返回码 4，不会阻塞等待或读取未验证的目标。路径是长度小于 1,024 字节的 UTF-8 字节切片，最大可接受 1,023 字节，拒绝空路径和嵌入 NUL，最终组件另受宿主文件系统名称上限约束。稳定错误码 1 到 8 分别表示无效路径、不存在、权限、普通文件检查拒绝的 FIFO、设备或目录、路径过长、空间不足、其他 I/O 失败和关闭失败，文件发布以 12 表示暂存身份变化。Unix socket 当前可能先在 `open` 返回 `ENXIO` 并映射为通用 I/O 错误 7，尚未纳入码 4 的非普通文件保证，后续需要明确契约。`0700` 暂存目录在完成打开后阻止其他 UID 替换 `publish.*`，但 group/other 可写且无 sticky 位的父目录不提供无条件跨 UID 隔离。同 euid 进程、root 和可获得暂存目录 ACL 权限的主体可以在最终检查与 `renameat` 之间替换源项，也可以竞争最终目标名。Darwin 没有 rename-from-fd，该窗口不能消除，`writeFile` 不提供最终名字独占所有权或 writer 串行化。
- 目录与文件系统变更沿用同一错误表，并新增 9 已存在、10 目录非空、11 跨设备重命名。`listDirectory(path: Slice<u8>, destination: Ptr<u8>, capacity: usize): DirEntryListResult` 以单个 `0x00` 分隔完整条目名，跳过 `.` 和 `..`，顺序为宿主目录顺序且不排序。POSIX 文件名不能包含 NUL，因此含换行或任意其他非 NUL 字节的名称都能无歧义恢复。条目要么完整写入，要么不写，`truncated` 表示至少还有一个条目放不下，成功结果同时返回 `bytesWritten` 与 `entryCount`。目标参数使用指针加容量，调用方必须在 `unsafe` 中承担可写存储与生存期责任；这是固定数组到 `MutSlice<T>` 的安全构造落实前的显式边界。`makeDirectory` 只创建一级目录，权限为 `0777` 经进程 umask 过滤；`removeFile` 先以 `O_DIRECTORY|O_CLOEXEC` 固定父目录，再对最终组件执行 `fstatat(AT_SYMLINK_NOFOLLOW)` 和 `unlinkat`，因此父路径符号链接在操作期间改向不会把删除重定向到另一个目录。它接受普通文件和任意目标的符号链接，目录及以 `/` 结尾的路径返回 4；最终名字仍受同目录内名字替换竞态影响，因为 Darwin 没有按 descriptor 删除名字的操作。`removeDirectory` 只删除空目录，否则返回 10；`renamePath` 在同一文件系统内原子替换目标，跨设备返回 11。Darwin arm64 按原生目录项布局读取名称长度与偏移，Windows 使用独立的 Win32 实现。查询条目属性见[文件元数据](#文件元数据)。不提供追加、流式或偏移读写、递归删除、元数据修改、符号链接创建或父目录同步；目标写入会改变 inode，不保留所有者、ACL、扩展属性或时间戳。
- `fs.readFileInto(path, destination: Ptr<u8>, capacity: usize)` 在 `unsafe` 中读取到调用方保证有效的存储。空指针仅与零容量组合，违规时返回码 1。`fs.writeFile(path, data, length)` 原子发布 `data` 的前 `length` 字节。`length` 大于切片长度时返回码 1，磁盘文件保持原样。零长度写入发布一个空文件。
- 进程执行接口属于 `os`。`runCommand(tokens: Slice<u8>): ProcessResult` 和 `runCommandCapture(tokens: Slice<u8>, output: Ptr<u8>, capacity: usize): ProcessCaptureResult` 接受以 NUL 分隔的 UTF-8 argv 字节切片，空段被忽略，不经过 shell 解析。参数在调用期间复制到固定栈存储，最多 16 个非空参数，复制内容与各自终止符合计最多 512 字节。超限返回码 6，空参数列表返回码 1，程序不存在返回码 2，权限拒绝返回码 3，其余启动、管道、读取或等待失败返回码 7。普通退出返回 0 到 255，信号退出返回 `128 + signal`。两个调用都阻塞到子进程结束，子进程继承标准输入、标准输出、标准错误、环境变量和当前工作目录。`runCommandCapture` 只把标准输出重定向到管道，调用方存储由指针和容量描述，NULL 只允许与零容量组合。达到容量后实现仍继续排空管道，`truncated` 表示丢弃过输出。当前实现只在 macOS arm64 验收，使用 `posix_spawnp`、`pipe`、`read` 和 `waitpid`，不提供 shell 展开、超时、进程组、信号转发、异步等待、独立标准错误捕获或显式环境覆盖。
- XTS 的静态导入图必须是有向无环图。函数和类型导入都计入该图，直接自导入和间接循环均在模块加载时报告编译错误。包依赖图同样禁止成环，即使涉及不同的公开入口。普通编译检查实际引用的包依赖，锁定时检查全部声明。同一模块内的函数可以递归或相互递归。
- 自举编译器支持具名引用类、`new`、单个构造器和直接实例方法。类按声明区分。每次构造独立实例，复制绑定、传参和返回共享同一实例。经 `const` 绑定的实例仍可更新其可写字段。字段支持 `string`、`boolean`、`number`、固定宽度或原生整数，以及叶子全部为数值或布尔值的具名记录。v21 的字符串字段保存不可变文本：动态名字可以跨构造函数和方法返回，别名对字段的重新赋值可见，先前读出的字符串仍保留原值。C 调用者借用的文本在保存到字段时获得足够长的存储寿命。记录继续按值复制。类实例的直接相等比较、继承、接口转换、类引用字段与自动克隆留待后续。装饰器仍会收到解析诊断。[类的别名示例](../examples/Counter.xts) · [字符串字段示例](../examples/Player.xts) · [具名组合 ADR](adr/0004-composition.md)
- 类的具名记录字段按声明类型内联，支持多层嵌套。整体赋值和读取都按值复制。通过实例别名写入 `player.position.x` 会直接更新同一玩家。构造器须先整体初始化记录字段，再读写子字段。`readonly position: Point` 限制重新绑定整个坐标，嵌套字段的写权限由该字段自身决定。类内字段或其子字段禁止取原生地址。JSON 保留具名层次，C ABI 可传递受支持的记录，类对象布局属于编译器内部。[可运行示例](../examples/player-position.xts)
- 构造实参自左向右各求值一次，字段初始化器按声明顺序执行，随后进入构造器体。构造器开头用直接的 `this.field = ...` 写入剩余必填字段，右侧可读取已经初始化的字段。所有字段就绪后才允许普通语句和传出 `this`。类的 `readonly` 字段可通过声明初始化器或构造器直接赋值初始化一次。之后的赋值、自增、自减和 `addressOf` 会报告 `readonly_field_assignment`，经实例别名访问时遵循同一规则。省略构造器时，所有字段需要声明初始化器。空类可直接 `new`。
- 具体方法通过编译期确定的函数和隐式接收者调用。C 后端可以把同模块内直接构造的小对象放在栈上。当前支持最多八个标量或可空标量字段，要求类的构造器和方法只通过 `this` 访问字段，实例绑定也只用于字段访问或直接方法调用。保存进类字段的动态文本具备入口寿命，可以在实例作用域结束后读取。其他实例由最外层原生入口的线程局部分配区持有，入口正常返回时统一释放。类引用可以经 XTS 源码模块传递，C ABI 只接受可表示的签名，托管对象及其字段的原生地址受借用检查限制。[局部存储示例](../examples/local-storage.xts) · [生命周期与 ABI 用例](../bootstrap/verify_classes.py)
- 命名记录使用 `type Point = { x: u32; y: u32; };` 声明，在参数、返回值和显式局部类型上下文中使用对象字面量构造。所有字段必须初始化，字段类型、重复字段和未知字段由前端检查。记录按值复制，`let` 绑定可更新字段，`const` 绑定与函数参数保持不可变。字段可用上下文关键字 `readonly` 修饰，例如 `readonly id: u32;`。只读字段必须通过记录字面量初始化，构造完成后对其直接赋值、自增、自减或 `addressOf` 使用稳定诊断 `readonly_field_assignment`。判别联合中的只读标签和 payload 字段使用同一诊断；非只读联合成员仍按整体替换规则报告 `invalid_assignment`。只读修饰只限制字段重绑定，读取或修改嵌套可变字段仍然允许；显式 `unsafe` 指针写入继续由调用方承担语义责任。支持嵌套记录、相对类型导入、`.xts` 接口中的记录声明和固定布局 C ABI。当前字段接受标量、指针和其他记录，递归布局仍受限制。原生 ABI 的记录字段接受数值、布尔、指针和同样受支持的嵌套记录。导出的 `.d.xts` 记录声明保留字段级 `readonly`。
- `interface Measured { distance: u32; travelled(): u32; }` 声明结构化组合契约。接口可用 `extends Base` 或 `extends Left, Right` 继承一个或多个接口。基列表按从左到右的深度优先顺序展开，父接口字段先于后续基接口字段，派生接口自身字段追加在最后。钻石继承中，同一字段名和完全相同的声明类型只保留一次；完全相同的继承方法签名也只保留一次。派生接口自身不得重新声明继承成员。非接口基、直接重复基、字段或方法冲突、继承环和超过 128 条 `extends` 边的继承链分别使用 `invalid_interface_base`、`duplicate_interface_base`、`interface_member_conflict`、`interface_inheritance_cycle` 和 `interface_inheritance_depth` 诊断。记录按字段名和完全相同的字段类型满足纯字段接口，允许额外字段。接口可以出现在参数、返回值、局部注解和记录字段中。进入接口类型时，值按解析后的规范字段布局复制，字段可重排，额外字段被丢弃。接口字段在接口静态类型上只读；声明可显式写 `readonly`，但不改变布局或继承去重。每个接口，包括基接口，在自身继承解析后必须至少有一个字段；只有方法而没有字段的接口会被拒绝。纯字段接口可用对象字面量构造，普通记录无法提供接口要求的方法签名。方法签名只用于静态见证，接口值的运行时布局仅包含字段；没有 vtable，调用接口值上的方法仍被拒绝。可选字段和 interface 方法上的显式 `this` 参数仍不支持。嵌套 interface 字段要求声明类型完全相同，`Ptr<Concrete>` 不会自动成为 `Ptr<Interface>`。向已有的 `Ptr<Interface>` 写入结构兼容值时，普通和 volatile 写入按接口字段投影。接口签名仅在 XTS 源码模块间通过隐藏原生符号链接。根模块的公开 C ABI 继续拒绝所有接口签名，包括继承后的接口，生成的 C 头和 `.d.xts` 省略依赖模块的隐藏接口函数。
- 判别联合使用 `type Value = { kind: "int"; value: u32; } | { kind: "none"; };` 声明，并可在首个变体前写 `|`。每个变体恰有一个字符串或布尔字面量字段。各变体沿用同一个判别字段名和字面量类别，标签值互异。构造时由参数、返回值、赋值或显式局部类型提供联合上下文，对象字面量以匹配的字面量选择变体，并完整初始化该变体的载荷。载荷表达式按源码顺序求值。
- `const` 和函数参数可以通过判别字段与标签的等号或不等号比较收窄，判别字段可放在比较任一侧。布尔标签还可直接写作 `if result.ok` 或 `if !result.ok` 并紧跟块。收窄适用于 `if` 分支、短路表达式及提前返回后的剩余路径，循环体也可以按已有条件规则收窄。只余一个变体时可以读取其载荷。可变绑定可整体替换，读取载荷前可复制到 `const`。联合按值复制，支持跨源码模块导入和嵌套记录。后端用整数标签和共用载荷存储，读取标签字符串使用静态数据，读取布尔标签使用整数比较。涉及联合的签名仅供 XTS 源码调用，生成 C 头时省略，`--emit=decl` 报错。首版泛型联合沿用该规则。递归布局与通用联合待实现。
- 标准库用 `T | null` 表示普通缺值，用布尔判别联合表示带失败原因的二态结果。TCP `ReadResult` 的 `eof`、JSON `LookupResult` 的 `missing` 和 JSON `Value` 的各类型保留各自的状态标签。
- [整数和字符串 `switch`](#整数和字符串-switch) 支持函数调用、普通字段和常量标签，选择表达式只求值一次。
- 判别联合支持按标签穷尽分支，例如 `switch (value.kind)` 或 `switch (result.ok)`。selector、case、`default`、payload 收窄、必然退出和稳定诊断的完整规则见下文“判别联合穷尽 switch”。
- `as` 是显式、受检的数值值转换。`u8`、`u32`、`i32` 到 `number` 无损，因为三种类型的完整取值均能由 binary64 精确表示。`usize` 到 `number` 仅接受不超过 `2^53` 的值，超过时触发带源位置的 `numeric conversion out of range` trap，避免静默舍入。所有整数类型之间可以转换，目标为无符号类型时源值不得为负，所有目标都检查上限。`number` 到整数要求输入有限、为整数并位于目标范围内；`number` 到 `number` 是恒等转换。布尔、字符串与数值之间，以及数值与原始指针之间不允许 `as`。数值字面量可由期望类型确定宽度。唯一的隐式数值扩宽是 `f32` 到 `number`，详见[数值和字符串](#22-数值和字符串)。原始指针之间的 `as` 转换要求显式 `unsafe`，调用方负责目标对齐、布局、寿命和有效性。编译器拒绝超出白名单的执行语义，包括 `eval`、动态属性访问、隐式 `any` 和诊断抑制。当前错误包含源文件位置与原因，稳定诊断编号仍在后续范围。
- 接口不参与浮点数转换或运行时类型测试。复制接口值等于复制其规范字段布局，额外字段不会泄漏到后续调用。方法契约变化会重新检查具体见证类型，但不改变接口值布局。

#### 复合赋值、条件表达式和整数进制

Windows x64 v117 支持以下写法。[可运行示例](../examples/expressions.xts) · [正反例和内存检查](../bootstrap/verify_expressions.py)

```ts
const Accent: u32 = 0xFF_80_40_20;
const Cover: u8 = 0b0001;

fn remaining(width: i32, flags: u8): i32 {
  let room = width;
  room -= (flags & Cover) != 0 ? 48 : 0;
  return room > 0 ? room : 0;
}
```

- 整数字面量接受 `0x`、`0X`、`0b` 和 `0B`。同一进制的两个数字之间可插入一个下划线。前缀后必须有数字，不能写小数部分。单个字面量的上限为 `2^53 - 1`，保证传入类型检查器的整数不丢位。无标注时仍推导为 `number`，目标类型另行检查范围。例如 `0x100` 不能写入 `u8`。
- 复合赋值可以用在语句和 `for` 更新位置。支持 `+=`、`-=`、`*=`、`/=`、`%=`、`&=`、`|=`、`^=`、`<<=` 和 `>>=`。目标必须已初始化且可写，运算结果须匹配目标类型。沿用对应二元运算的类型、溢出、除零和移位检查。字符串 `+=` 采用已有的拼接规则，可能分配内存。
- `rows[next()].flags |= mask()` 只求值一次接收者和下标，先检查边界并读取旧值，再调用 `mask()`，最后写回原位置。即使右侧改变同一位置，计算仍使用先前读取的值。
- `条件 ? 真分支 : 假分支` 低于 `||`，向右结合。条件必须为 `boolean`。两支都要通过类型检查，分别应用条件成立和不成立时的收窄。运行时条件只求值一次，只执行选中的分支。与 `when` 的区别见[条件编译](#when-条件编译)。
- 显式的变量、参数或返回类型为两支提供上下文。没有上下文时，使用相同类型或可按赋值规则统一的类型。一个有类型的值与适配的数值字面量组合时保留前者的类型，值与 `null` 可推导出可空类型。选择结果是一个值，不能作为赋值目标。当前拒绝 `void`、定长数组、切片、含借用存储的值、文件资源及任务句柄。
- 两支生成临时文本时，能证明只在当前作用域消费的结果可以共用一个分支外的存储槽。直接返回字符串也能转发调用方提供的目标。静态容量分析取两支长度上界中的较大值。局部槽内联上限仍为 64 个 UTF-16 码元，`--no-alloc` 要求两条路径都能证明无分配。

#### 模块常量与定长数组

Windows x64 v113 支持模块顶层的 `const` 和 `export const`。默认仅在当前模块可见。可以按名称导入，也可通过命名空间访问。

Windows x64 v117 起，反引号包围且不含插值的文本也属于字符串字面量，可用于导出常量、静态表和字符串分派标签。保留文本中的缩进和空行，CRLF 规范化为 LF。转义与模板相同。真正含有插值的模板仍只在运行时求值，模块常量使用它会报告 `invalid_constant`。

```ts
// views.xts
const slots: usize = 9;
export const ViewCount = slots;
export const Title = "Views";
```

```ts
// main.xts
import * as views from "./views";

fn main(): void {
  let windows: Array<usize, views.ViewCount>;
  const n = views.Title.length;
  let text: Array<u8, n>;
  std.println(windows.length);
  std.println(text.length);
}
```

- 模块常量必须初始化。接受标量字面量、带负号的数值字面量、已知常量引用、静态字符串和表的 `.length`。字符串长度按 UTF-16 码元计算，包含嵌入的零值。支持前向引用，循环依赖报告 `constant_cycle`。函数调用、普通运算、可变引用和缺少初值报告 `invalid_constant`。
- 支持 `boolean`、`string`、`number`、`f32`、`i32`、`u8`、`u32` 和 `usize`。无标注的数值字面量推导为 `number`，导入及别名保留声明类型。要用作 `i32` 等窄类型，直接在字面量声明处标注。`f32` 拓宽到 `number` 时保留单精度舍入。
- `Array<T, N>` 的 `N` 可以是正整数字面量、导入的常量、限定名或可静态求值的局部 `const`。局部定长数组字面量的 `.length` 也可用作长度。内层名字遮蔽外层名字。可变变量、运行时参数、直接使用 `f32`、非整数、非正数和按元素宽度计算后超出布局上限的常量会被拒绝。普通局部 `const` 仍可在运行时初始化。
- 常量在编译期求值。生成的原生头文件和 `.d.xts` 不包含常量符号。修改常量后，依赖方重新检查数组布局，分模块构建复用内容未变的对象文件。

Windows x64 v114 增加记录数组、只读表和可空槽位。下面的 `rows` 是只有两项的定长表，调用 `pageAt` 只传递指向元素的地址和元素数量。

```typescript
type Entry = { title: string; page: i32; };
export const rows: Array<Entry> = [
  { title: "设置", page: 0 },
  { title: "歌词", page: 1 },
];

fn pageAt(items: Slice<Entry>, index: usize): i32 {
  return items[index].page;
}

fn example(): i32 {
  let ids: Array<i32 | null, rows.length>;
  ids[0] = pageAt(rows, 1);
  const id = ids[0];
  if (id == null) { return -1; }
  return id;
}
```

- `Array<T>` 只在绑定自带非空数组字面量时推导长度。实际类型为 `Array<T, N>`。字面量末尾可保留逗号。无初值的 `let` 必须显式写出长度，`Array<T | null, N>` 的各项初始为 `null`。
- `let` 数组支持整项读写和可写字段更新。记录按值复制，`points[index()].x++` 只求一次索引。索引要求 `usize` 或可转换的数值字面量。定长数组的越界字面量在检查时报错，运行时越界触发 `index out of bounds`。
- 元素可为标量、嵌套值记录和它们的可空形式。布局包括字段对齐、尾部填充和可空标志。裸指针、引用类、函数、联合及借用切片等字段不进入记录数组。`Slice<T>` 可在同步 XTS 模块间只读传递，`MutSlice<Record>` 和原生 C 接口的记录切片尚未开放。
- 模块表只接受静态元素，包括字面量、标量模块常量和由这些值组成的记录。别名和导入共享一份只读数据。动态元素报告 `invalid_static_table`。包含字符串的记录数组在局部也要求 `const` 和静态元素，动态文本或可变存储报告 `array_text_lifetime`。现有标量 `Array<string, N>` 的规则不变。
- 读出可空项后先用 `const` 保存并判空。修改副本后要显式写回。置空只清除槽位，资源的关闭仍由调用方负责。

[常量示例](../examples/module-constants.xts) · [记录表示例](../examples/record-arrays.xts) · [常量验收](../bootstrap/verify_constants.py) · [数组验收](../bootstrap/verify_arrays.py) · [Windows 窗口槽位](../bootstrap/verify_window_slots.py)

#### 原生静态泛型与返回值

`type Box<T> = { readonly value: T; };` 声明具名泛型记录。判别联合使用相同的类型参数列表。类型参数只在声明体中可见，实例化写完整的类型实参，例如 `Box<u32>`。不同实参形成不同的名义类型，即使实参没有出现在字段中。每个实例按定义模块、声明和规范化类型实参复用。实例化按具体字段规则检查布局、只读和借用。仅使用到的实例进入 AOT 布局，判别联合仍以整数标签和载荷存储。泛型实例可跨 XTS 源码模块调用，在 C 头中省略相应签名，`declare fn` 和 `--emit=decl` 拒绝该签名。

普通缺值使用 `T | null`，可省略的尾部参数使用 `value?: T`。需要区分正常缺失与显式空值时，库可以使用 `Option<T>`。必须把失败原因交给调用方时，使用 `Result<T, E>`。通过 `res.Option` 和 `res.Result` 引用这两种类型，或从 `"res"` 具名导入。构造时使用有明确类型上下文的对象字面量。`Result` 用布尔 `ok` 收窄，`Option` 继续按 `kind` 收窄。标签和载荷字段都只读。

| 类型 | 变体 | 使用场景 |
| --- | --- | --- |
| `Option<T>` | `{ kind: "some", value: T }` 或 `{ kind: "none" }` | 查找等可能正常缺失的值。`{ kind: "some", value: 0 }` 仍有值，`T` 可空时也能区分有值的 `null` 与缺失。 |
| `Result<T, E>` | `{ ok: true, value: T }` 或 `{ ok: false, error: E }` | 可能失败的操作。错误值保留领域信息。 |

同时可能失败和缺失的操作可用 `Result<Option<T>, E>`。HTTP 状态码、TCP EOF 和 JSON 值类型保留各自的协议含义。`T | null` 与可省略的尾部函数参数仍使用原有规则。模式绑定、错误传播语法和省略对象字段尚待实现。当前 `Result` 的成功载荷要求有可存储的类型。类字段仍沿用已有的存储限制，不能直接保存判别联合。

原生 XTS 当前没有内建的 `Error` 类型，也没有 `throw`、`try/catch` 或 `finally` 语法。函数可通过 `Result<T, E>` 返回自定义错误值，调用方检查 `ok` 后处理或显式返回错误。部分标准库接口使用各自的结果记录和错误码。运行时越界、空值断言失败等检查触发不可捕获的 trap，报告位置并终止进程。

`if result.ok` 的成功分支可读 `result.value`，`else` 可读 `result.error`。也可写 `if const result = parseInt(text); result.ok { ... } else { ... }`。带初始化的 `if` 等价于在一个局部块中先声明绑定，再执行普通 `if`。整条语句结束时，绑定和块内的类型收窄都随作用域结束。

[标准类型](../stdlib/res.xts) · [运行示例](../examples/generic-results.xts) · [泛型验收](../bootstrap/verify_generics.py)

#### 静态泛型函数

同步顶层实现可声明 `fn identity<T>(value: T): T { return value; }`。用 `identity<i32>(42)` 显式指定完整类型实参，或者用带类型的调用实参推导。推导从参数位置收集约束，递归检查名义泛型的类型实参、可空类型和已知回调签名。数值字面量优先服从其他实参确定的类型，单独出现时沿用 `number` 推导。仅出现在返回类型的参数需要显式指定，多个实参要求不同具体类型时在调用处报错。给重载回调或字面量补足类型上下文后，仍按普通函数实参规则检查。

显式写法的 `<` 紧跟函数名或成员名，完整类型列表之后跟 `(`。带空格的 `a < b > (c)` 遵循比较语法。实例以定义和完整的有序类型实参为身份，同一实例只检查并发射一次。跨模块调用用 XTS 内部链接符号，生成 C 头和原生声明时省略模板。实例体按具体类型检查，已有的借用限制仍适用。首版支持同步顶层具名函数的直接调用，泛型重载、可选形参、单独特化为函数值和约束声明待推进。

HTTP 示例把 `Slice<u8>` 交给解码函数，用 `Result` 传递结果。`pipe` 检查解码阶段产出和校验阶段输入是否匹配，解码失败时直接返回错误。校验成功后，路由把正文交给处理 `Request<Count>` 的函数。 [用例](../examples/http-typed-pipeline.xts) · [专项](../bootstrap/verify_generic_functions.py)

#### 整数和字符串 switch

Windows x64 v116 支持按 `u8`、`u32`、`i32`、`usize` 或 `string` 值分派。括号里的表达式只求值一次，可以是可变变量、普通记录字段或函数调用。直接作为选择器的整数字面量按 `i32` 解释，其他宽度可显式标注。普通 `number`、`f32`、`boolean` 和未收窄的可空值不适用。

```ts
const Lyrics = "歌词";

fn page(key: string): i32 {
  switch (key) {
    case Lyrics: { return 2; }
    case "媒体": { return 1; }
  }
  return 0;
}
```

每个 `case` 接受同类型的编译期常量。可使用范围内的整数字面量、字符串字面量、本地不可变常量、模块常量、导入常量及可静态确定的表长或字符串长度。数值字面量按选择器宽度检查。已确定类型的变量不隐式换宽。调用、运行时参数和可变变量不能作标签。重复值按常量解析结果判定，`-0` 与 `0` 相同。字符串按完整 UTF-16 码元比较，保留内嵌零并区分大小写。

每个分支使用独立的块，执行后离开 `switch`。只允许一个末尾的 `default`。省略它时，未命中的路径继续执行后面的语句。仅当存在 `default` 且所有分支都退出时，普通值分派才保证退出。循环中的 `break` 和 `continue` 作用于所在循环。异步函数可在分支块内挂起，恢复时从挂起点继续执行。

原生后端用整数 `switch` 分派，字符串先按 UTF-16 长度分组，再逐个比较等长内容。长度表只在编译时构建。选择器临时文本在进入分支前释放。参见[示例](../examples/value-switch.xts)和[专项验收](../bootstrap/verify_value_switch.py)。

#### 判别联合穷尽 switch

按字符串或布尔标签分派判别联合时，selector 必须是不可变联合局部或函数参数的判别字段，也就是该联合所有变体共用的标签字段。此形式继续检查穷尽性和分支收窄。

```ts
type Result =
  | { kind: "ok"; value: u32; }
  | { kind: "error"; message: string; };

fn describe(result: Result): string {
  switch (result.kind) {
    case "ok": {
      return result.value.toString();
    }
    case "error": {
      return result.message;
    }
  }
}
```

语句形态为：

```text
switch-statement ::= "switch" "(" selector ")" "{" switch-arm* "}"
switch-arm       ::= "case" constant-expression ":" block
                   | "default" ":" block
```

判别联合的 case 标签必须是与 selector 类别相同的字符串或布尔字面量，并且匹配联合的一个变体。字面量类别不匹配时报告 `invalid_switch_case`，标签找不到变体时报告 `unknown_union_tag`，同一变体重复出现时报告 `duplicate_switch_case`。

每个 case 或 `default` 后必须紧跟独立块。执行完当前块后直接结束该分支，不存在 fallthrough，也没有用于退出 `switch` 的 `break`。`break` 和 `continue` 继续只属于循环。case 块的局部作用域在块结束时撤销。

无 `default` 时，case 必须覆盖全部变体，否则报告 `non_exhaustive_switch`。`default` 可以省略，出现时最多一个且必须是最后一个分支。前面的 case 已覆盖全部变体时，末尾 `default` 报告 `unreachable_switch_default`。`default` 不在最后或出现多次时报告 `invalid_switch_default`。

每个 case 把 selector 的联合值收窄到对应变体，因此只能访问该 case 标签对应的 payload。`default` 将联合收窄到前面 case 未列出的变体。所有 switch 分支都保证退出时，整个 `switch` 也保证退出，因此可用于满足函数的返回检查。

稳定诊断如下：

| 数字 | code | 条件 |
| --- | --- | --- |
| 28 | `unknown_union_tag` | case 字符串字面量不是联合中的标签 |
| 79 | `invalid_switch_selector` | 不支持的选择器类型或不合法的判别联合标签访问 |
| 80、122 | `invalid_switch_case` | case 标签与判别字段的字面量类别不匹配 |
| 170 | `invalid_switch_case` | 普通值标签不可静态求值、类型不符或越界 |
| 81 | `duplicate_switch_case` | 多个 case 对应同一个常量值或同一联合变体 |
| 82 | `non_exhaustive_switch` | 无 `default` 且未覆盖全部变体 |
| 83 | `unreachable_switch_default` | 全部变体已被 case 覆盖后仍出现 `default` |
| 84 | `invalid_switch_default` | `default` 重复或不在最后 |

interface 方法仍然只做静态见证，`switch` 不提供基于运行时类型或方法表的动态分派。

#### when 条件编译

`when (条件) { ... } else when (条件) { ... } else { ... }` 在编译期从左到右选择第一个成立的分支。`else when` 可重复，`else` 可省略。条件的圆括号与各分支的花括号必需。模块层允许导入、声明和导出，选中项并入所在模块。函数内允许语句，选中分支有独立块作用域。两处都可以嵌套。普通函数调用 `when(value);` 仍然有效。

```typescript
when (target.windows && target.x64) {
  fn backend(): u32 { return 11; }
} else {
  fn backend(): u32 { return 0; }
}

fn main(): void {
  when (feature.trace && !build.release) { std.println(backend()); }
}
```

| 条件来源 | 可用名字 | 取值 |
| --- | --- | --- |
| 原生目标 | `target.windows`、`target.macos`、`target.linux`、`target.x64`、`target.arm64`、`target.wasm32` | 由当前编译器的目标决定。Windows 和 Linux 为 x64，macOS 为 arm64。当前三个原生目标的 `wasm32` 均为假。 |
| 构建方式 | `build.debug`、`build.release`、`build.noGc`、`build.noAlloc` | 缺省为调试模式。`--release` 或 `-O2` 选择发布模式，`-O0` 恢复调试模式，后指定者有效。`--no-alloc` 同时启用 `noGc`。 |
| 用户开关 | `feature.name` | 用可重复的 `--feature name` 启用。名字匹配 `[A-Za-z_][A-Za-z0-9_]*`，区分大小写。重复启用等同于一次，未启用时为假。 |

允许 `true`、`false`、括号以及按优先级从高到低排列的 `!`、`&&`、`||`。条件不能调用函数、访问运行时变量或读取环境。即使前一项已经决定结果，仍检查后续条件和所有分支的语法。未知目标或构建名字报错。未选中分支的导入不会被加载，声明不参与绑定、类型检查、效果分析及代码生成。格式化保留所有分支。

同一编译配置作用于入口及其依赖。`--` 后的参数只传给被运行的程序。`--check --json` 成功时可返回入口文件的 `inactive` 数组，每项的 `start` 和 `end` 是从 0 开始、左闭右开的 UTF-8 字节偏移。检查服务在启动时确定配置，改变选项需要新会话。[原生示例](../examples/when.xts) · [编辑器配置](../editors/vscode/README.md#compile-time-selection-and-graphics)

#### 标准库入口与大小写

原生 XTS 的 `std` 是编译时命名空间。调用 `std.json.parse`、从 `"std"` 导入 `json` 再调用 `json.parse`、直接从 `"json"` 导入 `parse` 都绑定同一份声明。仅使用 JSON 时，编译入口模块和 `json.xts` 即可。编译器按真实文件路径合并依赖，各模块沿用既有的函数裁剪规则。

| 用途 | 规则 | 示例 |
| --- | --- | --- |
| 标准模块名和文件名 | 小写 ASCII，后续可带数字 | `std`、`fs`、`json`、`net.xts` |
| 函数、方法、字段、形参和局部变量 | lowerCamelCase | `readFileInto`、`forEach`、`timeoutMs` |
| 类型、类、接口和类型参数 | PascalCase | `Map`、`Result<T, E>`、`TcpStream` |
| 缩写和版本号 | 缩写按一个单词处理，数字紧跟其后 | `jsonResponse`、`decodeUtf8`、`JwtError`、`Ipv6Endpoint` |
| 语言原生标量、协议字面量与外部链接名 | 沿用语言、协议或宿主约定的拼写 | `i32`、`HS256`、`open` |

v108 自举版提供 16 个子命名空间 `bytes`、`collect`、`fs`、`http`、`json`、`jwt`、`math`、`net`、`os`、`path`、`prof`、`res`、`strings`、`task`、`time`、`window`。从 `"std"` 组合导入时使用小写模块名。`print`、`println` 和数学函数仍可在根入口调用或具名导入。

```ts
import { collect, res, strings } from "std";

fn main(): void {
  const result: res.Result<i32, u8> = strings.parseInt("8080");
  if (!result.ok) { return; }
  const ports = new collect.Map<string, i32>();
  ports.set("http", result.value);
  std.println(ports.get("http"));
}
```

`Map`、`Set` 属于 `collect`，`Result`、`Option` 属于 `res`。原先从 `"std"` 直接导入这四个名字的代码需要迁移到模块限定名，或改用 `import { Map, Set } from "collect";` 和 `import { Result, Option } from "res";`。旧包路径 `"result"` 兼容直接导入，两种路径指向同一份 `res.xts`。使用旧版 `--std` 目录时，缺少 `res.xts` 才会查找 `result.xts`。

局部变量可以命名为 `result`。若作用域中已有 `res` 或 `collect`，可直接使用 `std.res.Result`、`new std.collect.Map<string, i32>()`，也可以用 `import * as lib from "std";` 后写 `lib.res.Result`。限定名可用于类型注解、泛型实参和构造器。编译器只允许访问目标模块已导出的声明。

工作区 Rust 引导编译器的子模块限 `fs`、`os`、`time`，已归档的 seed 保持原能力。

标识符与包名区分大小写，Windows 也遵循这一规则。用户已有的局部变量、声明和显式导入优先于隐式 `std`。同一作用域内重复的显式导入仍然报错。标准 `net` 的四个旧类型名保留具名导入兼容，`IPv4Endpoint`、`IPv6Endpoint`、`IPv6Address`、`IPv6SocketAddress` 分别绑定到相应的 `Ipv` 拼写。两种拼写共享同一类型身份，补全和新示例统一使用新名称。

[组合导入示例](../examples/standard-library.xts) · [标准库命名和用例检查](../bootstrap/test_standard_library.py)

#### 运行时统计 prof

自举驱动支持 `std.prof`、`import { prof } from "std";` 和 `import * as prof from "prof";`。三个采样函数都返回按值复制的只读记录，字段类型均为 `usize`。可以在事件循环里跨 `await` 保留采样结果。采样本身不分配 XTS 堆对象、不输出、不触发 GC。

| 函数和返回值 | 字段 | 统计范围 |
| --- | --- | --- |
| `memory(): MemoryStats` | `rss`、`peakRss` | 进程当前和历史峰值驻留字节数。macOS 读 Mach 任务信息，Windows 读工作集。系统查询失败时二者均为 0。 |
| 同上 | `heapUsed`、`heapCapacity` | 当前线程仍持有的托管块已用字节与有效容量。对象区已用量包含对齐填充，字符串按 UTF-16 存储单元计，含 Buffer 的尾部补齐。集合与动态对象的外置表按整张表大小计入两者。文件读取缓冲区移交给协程帧后，已用量计入偶数字节补齐，容量计入实际预留字节。 |
| 同上 | `allocatedBytes` | 该线程累计申请的对象、字符串存储和外置表字节。对象对齐、空闲容量和分配器元数据不计。扩容计整张新表。释放不会减少累计值。 |
| 同上 | `objectAllocations` | 对象分配器成功分配的累计次数。栈上值、内联字符串与字节缓冲、集合扩容均不计。按块保守回收无法精确推断存活对象数。 |
| `gc(): GcStats` | `cycles`、`reclaimedBytes`、`pauseNanos` | 当前线程完成的收集次数、GC 释放的有效容量、累计停顿纳秒。同步入口未启动收集器时为零。局部释放和退出清理不计入 GC。 |
| `resources(): ResourceStats` | `openFiles`、`openSockets`、`pendingFileTransfers` | 扫描当前入口注册表，统计文件流、套接字以及仍被传输占用的文件流。文件别名与流视图共享一项。监听、连接中、已连接的 TCP 和 UDP 都计入套接字。 |

同一原生程序内各编译单元共享线程本地累计值。主线程不合并工作线程的累计值。托管堆不含尚未交付的原生 I/O 临时缓冲、系统分配器开销、任务帧和线程栈。局部集合的桶、已交付的文件缓冲区和超出内联容量的局部 Buffer 计入累计分配，作用域退出只扣减当前占用和容量。当前占用可能含尚未回收的空间。查看累计分配量时应在业务代码前后采样并相减，字符串插值和格式化本身也可能产生分配。

`--metrics` 支持原生 `run`、可执行构建和有 `main` 的 `--emit=c`。正常返回时在用户作用域清理后、入口句柄兜底清理前写一行 JSON 到 stderr。顶层键为 `memory`、`gc`、`resources`，字段与上述记录相同。保留 stdout、退出状态及 `--` 后的参数。发生 trap、直接调用进程退出函数或进程被终止时不保证报告。开关参与整程序与增量构建缓存身份。仅使用采样函数时不自动打印。未生成任何采样函数且未指定开关时，预处理阶段移除计数、计时和统计字段。

[标准库](../stdlib/prof.xts) · [示例](../examples/prof.xts) · [验证](../bootstrap/verify_prof.py)

#### 路径与进程信息

`path` 只处理字符串，不访问文件系统、展开环境变量或查询当前目录。两种 `join` 重载分别接受两个或三个字符串。macOS 使用斜杠分隔路径，反斜杠是普通字符。以斜杠开头的路径是绝对路径。下表中的盘符、反斜杠和 UNC 规则只适用于 Windows x64。

| 调用 | 行为 |
| --- | --- |
| `path.join(left, right)`、`path.join(left, middle, right)` | 忽略空段，插入分隔符后统一规范化。全部为空时返回 `.`。有根路径应放在第一段，后续段不会替换先前路径。 |
| `path.normalize(input)` | 接受 `/` 和 `\`，输出 `\`。合并连续分隔符及 `.`，消去可抵消的 `..`，保留相对路径开头无法抵消的 `..`。`..` 不能越过盘符根或 UNC 共享根。保留末尾分隔符，空输入返回 `.`。 |
| `path.dirname(input)`、`path.basename(input)` | 分别取目录和最后一段，保留选中部分的原始拼写。普通单文件名的目录为 `.`。 |
| `path.extname(input)` | 取末段最后一个扩展名，含前导点。`.env` 返回空串，`.env.local` 返回 `.local`。 |
| `path.isAbsolute(input)` | 返回布尔值。`C:\data`、`\data` 和 `\\host\share` 为真，`C:data` 和空串为假。 |

macOS 和 Windows 上的进程信息可以通过 `import { os, path } from "std";` 或 `std.os`、`std.path` 使用。

| 调用 | 返回值 |
| --- | --- |
| `os.platform()` | macOS 返回 `"darwin"`，Windows 返回 `"windows"`。 |
| `os.argCount()`、`os.arg(index)` | 数量是 `usize`，包含索引 0 的程序名。索引类型为 `usize`，结果为 `string \| null`。越界返回 `null`，显式空参数保留为空串。 |
| `os.env(name)` | 按宿主的大小写规则读取环境变量。macOS 区分大小写，Windows 不区分，结果为 `string \| null`。空值保留为空串。缺失、读取失败、空名称或名称含 `NUL`、`=` 时返回 `null`。 |
| `os.cwd()` | 读出当前工作目录字符串。系统调用失败时触发运行时错误。 |

[配置路径示例](../examples/windows/config-path.xts) 优先使用显式输入路径，其次是 `XTS_CONFIG`，最后是工作目录下的 `config.json`。示例拒绝空串和 `C:file` 这类依赖每个盘符当前目录的输入。默认只打印路径，`--check` 读取并校验 JSON，`--copy 目标文件` 校验后复制原文并读回核对。

#### 文件与目录的字符串路径

macOS 与 Windows 自举版为下列 `fs` 操作提供 `string` 路径重载。原有 `Slice<u8>` 路径重载仍可使用。同一宿主的两种写法共用底层文件操作和错误码。路径不得为空或含 NUL，必须能表示为有效 UTF-8，编码后最多为 1023 字节。路径无效返回 1，过长返回 5。字符串路径的调用无需手工编码或构造字节数组。

| 调用 | 行为 |
| --- | --- |
| `fs.fileSize(path)` | 返回 `FileSizeResult`。成功时 `size` 是普通文件的字节数，文件缺失返回错误码 2，目录返回 4。 |
| `fs.makeDirectory(path)` | 创建一级目录。已存在时返回 9，不自动创建父目录。 |
| `fs.removeFile(path)`、`fs.removeDirectory(path)` | 分别删除文件和空目录。删除非空目录返回 10，不递归删除。 |
| `fs.renamePath(source, target)` | 移动或重命名文件和目录。两个参数都用字符串或都用字节切片。目标为已存在的文件时可能替换它。 |
| `fs.listDirectory(path: string)`、`fs.listDirectory(path: string, maxEntries: usize)` | 返回 `DirectoryResult`。成功时 `names` 为 `collect.Set<string>`，失败时 `code` 为 `u8`。默认上限 65,536 项。 |
| `fs.listDirectory(path, destination, capacity)` | 输出是调用方提供的可写缓冲区，指针操作需要 `unsafe`。条目以 NUL 分隔，容量不足时设置 `truncated`，不写入半个名称。 |

创建、删除和重命名均返回 `FsResult`，失败时读取 `code`。[示例](../examples/windows/file-ops.xts) 只在本次成功创建的目录中操作。[两种路径接口的回归测试](../bootstrap/verify_fs_paths.py)

#### 文件元数据

自举版提供同步的 `fs.stat(path: string): StatResult`，沿用字符串路径的校验规则。结果为只读判别联合。成功后直接用布尔字段分支，失败后可读取 `code: u8`。

```xts
if const info = std.fs.stat("config.json"); info.ok {
  if (info.isFile) { std.println(info.size); }
} else {
  std.println(info.code);
}
```

| 成功字段 | 含义 |
| --- | --- |
| `isFile`、`isDirectory`、`isLink` | 三个布尔值至多一个为真，其他类型全部为假。Windows 将所有重解析点归入 `isLink`，包括目录联接。 |
| `size: usize` | 普通文件的字节数，其他条目为 0。 |
| `modifiedMs: number` | 条目自身的最后写入时间，按 Unix 毫秒向下取整。早于 1970 年的值可为负。 |

末段链接不跟随，因而可以查询断链。尾部分隔符不改变目录或链接的分类，普通文件加尾部分隔符返回 4。父路径仍按宿主规则解析。目录枚举与查询是两次独立操作，文件被移走时查询可能返回 2。打开或修改文件时仍须检查相应操作的结果。

[遍历示例](../examples/fs-stat.xts) · [元数据验收](../bootstrap/verify_fs_stat.py)

#### 安全目录枚举

`fs.listDirectory` 同步读取一级目录中的文件和子目录名称，跳过 `.` 和 `..`。名称不带父路径，按系统发现顺序加入集合，不排序。同名条目按集合规则去重，每个读到的条目都计入上限。名称由运行库持有，关闭搜索句柄、重命名或删除文件后仍可使用。枚举期间其他进程的修改可能影响结果。

`maxEntries` 为零时只有空目录会成功。普通文件返回 4，名称编码无效返回 13，超过上限返回 14。失败时没有部分集合。需要自行处理截断或复用缓冲区时可使用三参数重载。

```xts
import { fs } from "std";

fn main(): void {
  const listing = fs.listDirectory(".", 1024);
  if (!listing.ok) {
    std.println(listing.code);
    return;
  }
  listing.names.forEach((name) => { std.println(name); });
}
```

自举编译器允许判别联合用 `readonly` 字段保存非空的标准 `Set` 和 `Map` 引用。字段不能重新赋值，集合内容仍能通过集合方法修改。读取 `names` 前必须通过 `ok` 缩窄类型。包含这类引用的结果不能传入原生声明或作为裸指针元素。[完整示例](../examples/windows/list-directory.xts) · [回归测试](../bootstrap/verify_fs_directory.py)

#### 字节缓冲区与文本文件

`bytes.Buffer` 是拥有自身存储的只读字节序列。`length` 和下标以字节为单位。将它传给其他同步函数无需手动释放内存。切片和拼接会复制数据。`storage` 是实现使用的只读存储字段，可能含有任意二进制数据。请通过模块函数创建和解码，手工拼出的无效存储长度或尾部填充会触发运行时检查。异步函数可以在帧中保存文件读取结果及其 `Buffer` 局部变量。

| 调用 | 行为 |
| --- | --- |
| `bytes.from(data)` | 复制 `Slice<u8>`，保留零字节和非文本数据。 |
| `bytes.fromUtf8(text)` | 编码为 UTF-8。成功时从 `EncodeResult.value` 取得缓冲区。未配对的 UTF-16 代理项导致 `ok` 为假。 |
| `bytes.toUtf8(buffer)` | 严格解码。成功时从 `DecodeResult.text` 取得字符串。非法或不完整的 UTF-8 导致 `ok` 为假。 |
| `bytes.at(buffer, index)` | 下标为 `usize`，从零开始。返回 `u8`，越界返回 `null`。 |
| `bytes.slice(buffer, start, end)` | 复制字节区间 `[start, end)`，上界最多到缓冲区末尾。起点越界或区间倒置时得到空缓冲区。 |
| `bytes.concat(left, right)` | 按顺序拼接两个缓冲区。可以先拼接分块的多字节字符，再解码。 |

##### Buffer 的借用与返回

同步具名 XTS 函数可以跨模块接收和返回 `bytes.Buffer`。编译器逐个参数证明被调方不会保留输入。只读取长度、通过不可变别名访问，或者传入同样只借用的形参时，原存储可在调用后继续使用。把输入原样返回、保存到外层、通过函数值传递或捕获时，编译器保留较长的存储寿命。

当 `bytes.from`、`fromUtf8`、`slice` 或 `concat` 的新结果只在局部使用时，调用方可以提供存储。最多 128 字节可内联，更大的结果在作用域退出时释放。挂起中的局部绑定由协程帧持有，等待写入完成后才能回收。返回值转交只改变底层存储，没有新增移动语法或失效状态。Buffer 仍然是只读值。直接带有 Buffer 的原生导出签名会被拒绝。[示例](../examples/buffer-return.xts) · [设计与限制](adr/0009-static-ownership-and-string-returns.md#v85-跨函数-buffer-借用与返回) · [验收](../bootstrap/verify_buffer_return.py)

两个自举宿主都提供同步文本文件接口。三个入口共用严格 UTF-8 编解码，保留 BOM、内嵌 NUL 和原换行符，不自动添加 BOM 或末尾换行。

| 调用 | 行为 |
| --- | --- |
| `fs.readText(path)`、`fs.readText(path, maxBytes)` | 读取整个普通文件。默认上限 16 MiB，可用 `usize` 指定原始字节上限，恰好达到上限仍成功。上限为零时只接受空文件。成功时读取 `TextReadResult.text`，失败时读取 `code`，不返回截断内容。 |
| `fs.writeText(path, text)` | 先验证并编码完整字符串，再沿用 `writeFile` 的同目录临时文件和原子替换。成功时 `FileWriteResult.bytesWritten` 是实际写入的 UTF-8 字节数。写入空串会发布空文件。 |

路径类型均为 `string`。路径为空、含 NUL 或无效 UTF-16 时返回错误码 1，UTF-8 路径达到 1024 字节时返回 5。文件缺失返回 2。错误码 12 保留给已有的文件发布冲突。文本内容编码无效返回 13，读取超出上限返回 14。需要按固定容量读入已有缓冲区时仍可使用 `fs.readFileInto`。

下面的文本示例先解析 JSON，再保存原文。

```ts
import { fs, json } from "std";

fn main(): i32 {
  const input = fs.readText("配置.json", 1048576);
  if (!input.ok) { return 1; }
  if (!json.parse(input.text).ok) { return 2; }
  const output = fs.writeText("配置副本.json", input.text);
  if (!output.ok) { return 3; }
  std.println(output.bytesWritten);
  return 0;
}
```

[字节示例](../examples/bytes.xts) · [字节验收](../bootstrap/verify_bytes.py) · [文件验收](../bootstrap/verify_fs_text.py)

#### 二进制文件

`fs.readBytes(path: string)` 和 `fs.readBytes(path: string, maxBytes: usize)` 返回 `fs.BytesReadResult`。当 `ok` 为真时，`data` 是独立持有的只读 `bytes.Buffer`，`data.length` 为实际文件大小。覆盖源文件不会影响已读出的内容。默认上限 16 MiB，恰好达到上限可以读取。超限返回错误码 14，不返回部分数据。零上限只允许空文件。

`fs.writeBytes(path: string, data: bytes.Buffer)` 返回 `fs.FileWriteResult`。成功时 `bytesWritten` 等于 `data.length`，即使长度为奇数也不会写出存储的补齐字节。使用与 `writeText` 相同的路径限制和原子替换过程，空缓冲区写出空文件。缓冲区长度或填充无效时返回错误码 1，保留目标文件。文件内容不做文字解码，不增减 BOM 或转换换行，允许零字节及任意非法 UTF-8 序列。

```ts
import { fs } from "std";

fn copy(source: string, destination: string): i32 {
  const input = fs.readBytes(source);
  if (!input.ok) { return 1; }
  const output = fs.writeBytes(destination, input.data);
  if (!output.ok) { return 2; }
  return 0;
}
```

[命令行复制示例](../examples/windows/copy-bytes.xts) · [二进制读写验收](../bootstrap/verify_fs_bytes.py)

#### 文件流

v81 通过 `fs.open(path, mode)` 取得文件，或通过三个工厂取得独立的流。检查 `.ok` 后再取 `.file` 或 `.stream`。失败分支通过 `.code` 返回错误码。打开、关闭和提交同步执行，方法形式的传输通过 `await` 等待。Windows x64 尚待原生复验。

| 文件入口 | 流入口 | 生效方式 |
| --- | --- | --- |
| `fs.open(path, "r")` | `fs.createReadableStream(path)` | 只读已有的普通文件。 |
| `fs.open(path, "w")` | `fs.createWritableStream(path)` | 写入目标同目录的空暂存文件。仅在显式提交后替换目标，未提交则放弃。 |
| `fs.open(path, "rw")` | `fs.createReadWriteStream(path)` | 从已有文件位置 0 开始，原地更新，不创建、不截断。失败或关闭不能回滚已写入的部分。 |

迁移时将 v80 的 `fs.openRead` 和 `fs.openWrite` 分别替换为前两个工厂。没有同名别名。`openStream` 是库内部实现。

```ts
import { fs } from "std";

async fn main(): Promise<i32> {
  const opened = fs.open("input.bin", "r");
  if (!opened.ok) { return 1; }
  const file = opened.file;
  const header = await file.read(4);
  if (!header.ok || header.data.length != 4) { return 2; }
  const rest = await file.stream.readAll();
  if (!rest.ok) { return 3; }
  return 0;
}
```

文件方法和借用的 `file.stream` 编译到同一套传输操作，共用一个句柄、文件位置和在途状态。上例的第二次读取从第 5 个字节开始。`fs.open` 返回 `FileOpenResult`，尚不能直接写 `fs.open(...).read()`。工厂返回 `OpenResult`，其 `.stream` 持有资源。

| 调用 | 成功结果 | 行为 |
| --- | --- | --- |
| `await file.read(maxBytes?)` | `BytesReadResult.data` | 返回独立的 `bytes.Buffer`，单次至多 64 KiB，可指定更小的上限。短读合法，空缓冲区表示 EOF。 |
| `await file.readAll(maxBytes?)` | `BytesReadResult.data` | 从当前位置读到 EOF，默认上限 16 MiB。超限返回 14，探测超限时多消费 1 字节。两种读取的上限都必须大于 0。 |
| `await stream.readInto(buffer)` | `ChunkResult.bytesRead` | 目标为当前帧的可写定长字节数组。只有前 `bytesRead` 个字节有效。成功读到 0 表示 EOF。 |
| `await stream.write(data)`、`await stream.writeAll(data)` | `FileWriteResult.bytesWritten` | 接受独立的 `Buffer` 或本地定长字节数组。普通文件均写完才成功，失败返回错误码，暂存写入仍需提交。 |
| `owner.commit()`、`owner.close()` | `FsResult` | 持有者可提前关闭。只有暂存写入可以提交。通过 `file.stream` 的借用不能消费文件。 |

`const chunk = await file.read()` 和 `readAll()` 的成功结果可以直接接收 I/O 线程分配的缓冲区。编译器验证所有用途，包括检查 `.ok`、`.code`、读取 `.data.length`、局部 `const` 别名、已验证不会保留输入的 `bytes` 操作，以及等待流写入完成。连续读取不会覆盖仍在使用的旧块。挂起期间保留旧块，离开绑定作用域时释放，包括 `return`、`break` 和 `continue`。丢弃读取结果仍执行 I/O。

外层赋值、捕获、可变别名、直接访问底层存储或无法证明的调用保留原有分配区路径。切片与拼接产生独立副本，编译器分别检查这些新结果的生命周期。[文件复制](../examples/file.xts) · [生命周期验收](../bootstrap/verify_scoped_storage.py)

复用固定数组时仍可用 `fs.readInto(stream, buffer)`、`await fs.readAsync(stream, buffer)`、`fs.write(stream, data, length?)` 和 `await fs.writeAsync(stream, data, length?)`。同步读取接受 `MutSlice<u8>` 或局部 `let` 字节数组，同步写入接受 `Slice<u8>` 或定长字节数组。异步数组操作要求当前帧中的具名数组。可选写入长度指定从开头写出的字节数，允许 0，不能超过容量。独立流也可用 `fs.commit(stream)` 或 `fs.close(stream)`。

##### 文件资源释放

- 成功打开文件的局部绑定离开词法作用域时，按创建的逆序释放。覆盖提前返回、循环跳转和正常离块。临时结果在完整表达式结束后回收。复制到局部别名不会多一份关闭责任。返回本函数创建的文件、流或打开结果时把责任转给调用者。
- 挂起时关闭责任保存在协程帧。工作任务借用文件流时，必须在同一块直接等待任务，并在这之前避免任何可能离块的跳转。异步文件操作使用独立 I/O 线程。异常退出时仍由原生入口兜底清理。
- 编译器拒绝直接返回或消费借来的文件、重赋值、直接存入用户记录、闭包捕获和未等待的文件任务。字面量模式下会检查方法的读写权限。动态模式、间接调用和显式关闭后的别名仍依赖运行时校验。首版没有面向任意用户类型的析构协议。
- 模式串无效返回 1，句柄失效或操作与模式不符返回 15。每个句柄只允许一项在途传输，冲突操作返回 16，原操作继续。显式关闭或提交消费句柄后，自动清理跳过该句柄。自动关闭失败写入标准错误，调用者如需处理关闭失败应显式关闭并检查结果。
- 写入超长或底层写入失败后，提交会丢弃暂存内容并失败。原子替换不保证断电后目录项已持久化。macOS 暂存写入拒绝末段非普通文件，也拒绝组或其他用户可写且未启用 sticky bit 的父目录。新文件权限为 `0600`，替换文件保留原有的普通权限位。

[文件方法示例](../examples/file.xts) · [同步分块复制](../examples/fs-stream.xts) · [异步复制](../examples/task-io.xts) · [文件流验收](../bootstrap/verify_fs_stream.py) · [生命周期验收](../bootstrap/verify_file_lifetime.py)


### 2.2 数值和字符串

- `number` 使用 binary64。支持的浮点运算保留 JavaScript 对 NaN、无穷、负零和求值顺序的语义。生成 C 时关闭会改变这些结果的浮点优化和隐式浮点乘加融合。
- `f32` 使用 IEEE 754 binary32，占 4 字节，原生 ABI 对应 C 的 `float`。无类型上下文的浮点字面量仍为 `number`。`const dt: f32 = 1 / 60;` 和 `math.vec2(1, 2)` 中的字面量按期望的 `f32` 类型参与计算。超出单精度有限范围的字面量报错。以 `f32` 运算时每步按单精度舍入，例如 `const n: f32 = 16777216 + 1 - 16777216;` 的结果为 0。
- `f32` 可以无损传给 `number` 形参、赋给 `number` 或作为 `number` 返回。重载优先匹配实参类型。两个已定型的数值操作数类型不同时需要显式转换。整数和 `number` 用 `as f32` 舍入，有限值超出范围触发 `numeric conversion out of range`。从 `f32` 转整数也要检查有限性、整数性和范围。字符串转换、打印和 JSON 按无损扩宽后的 `number` 格式化，所以 `0.1 as f32` 会输出 `0.10000000149011612`。
- [图形数学和窗口](graphics.md)通过 `import { math, window } from "std";` 使用。向量和矩阵使用按值记录和列向量约定。`window` 在 Windows x64 上提供原生窗口、消息循环和键鼠输入，须由创建线程显式关闭。
- `u8`、`u32` 和 `usize` 是无符号原生整数，`i32` 是有符号的 32 位整数。macOS arm64 上 `usize` 为 64 位。整数缩窄时检查范围，从 `number` 转换时还检查有限性和整数性。加减乘和有符号除法检查溢出，除法检查零除数，移位检查位移范围。需要模运算回绕时使用显式回绕操作。
- `string` 是不可变的 UTF-16 值，`.length` 返回码元数。无参数 `.toString()` 支持 `string`、`boolean`、`number`、`f32`、`u8`、`u32`、`i32` 和 `usize`。整数转成十进制，布尔值转成 `true` 或 `false`，`number` 使用最短往返十进制表示，采用 JavaScript 的指数显示阈值和特殊值拼写。
- 自举编译器对两个 `string` 的 `==` 和 `===` 逐个比较 UTF-16 码元，`!=` 和 `!==` 取反。区分大小写，不做 Unicode 规范化，内嵌 `\0` 也参与比较。左右操作数按从左到右的顺序各求值一次。`"1" == 1` 和字符串的 `<`、`>=` 等排序比较报 `invalid_operator`。可空字符串需要先排除 `null`。判别联合的标签匹配和 `v_value` 的严格相等沿用各自规则。[示例](../examples/string-equality.xts)
- 当 `+` 的任一操作数是 `string`，另一操作数必须支持基本类型转换，结果是字符串。模板字面量支持多行、嵌套和 `${表达式}`，各表达式从左到右各求值一次，并使用同一转换规则。模板文本沿用引号字符串的转义，另支持转义反引号、美元符号和行续接。模板最多嵌套 128 层。
- `std.print(value)` 将值按 `.toString()` 的规则写为 UTF-8 到标准输出。`std.println(value)` 追加一个换行，`std.println()` 只写换行。基本类型输出使用固定栈缓冲区完成格式化和转码。编译器只在依赖图包含 `std` 时生成标准输出实现。
- 动态字符串默认使用最外层原生入口的线程局部分配区。只用于读取 `.length`、再次拼接、经验证的标准输出或集合方法的局部绑定可以使用更短的寿命。局部数字转文本使用栈缓冲区。局部拼接结果不超过 64 个 UTF-16 码元时内联保存，超过时使用独立的分配区，离开作用域即释放。[局部字符串实现](../src/runtime/strings.c)
- 对同步具名函数的直接调用，若调用方能证明结果只在当前作用域消费，可为返回表达式提供存储。适用于模板、字符串加法、数值 `.toString()` 和直接转发，也识别紧邻 `return` 的未捕获 `const` 绑定。每次调用有独立存储。对象字段、闭包、未知调用和其他可能逃逸的值保留原寿命。被调函数的其他分配不受影响。异步入口可以同步读取 `render(i).length`，临时缓冲区不会跨挂起点。异步局部类型限制不变。[示例](../examples/string-return.xts) · [ADR 0009](adr/0009-static-ownership-and-string-returns.md)
- 同步具名 XTS 函数可逐个借用 `string` 形参。编译器沿不可变局部别名、括号和已证明的同步直接调用追踪 `.length` 读取和字符串相等比较。只要有一次用途无法证明安全，该形参就不提供借用保证。调用方也必须检查同一值的其他用途。跨模块调用和已实例化的静态泛型使用相同规则。保留实参求值顺序和调用约定，无需借用标注。[示例](../examples/string-borrow.xts) · [分析范围](adr/0009-static-ownership-and-string-returns.md#v92-跨函数字符串借用)
- 比较本身无需分配。两边的临时文本可各用一个独立的局部目标，超出内联容量时仍可能分配。仅用于比较的记录返回值字符串字段也可使用局部存储。有其他逃逸用途时保留原寿命。`--no-alloc` 仍要求编译器能静态证明各个操作的上界。[存储与边界测试](../bootstrap/verify_string_equality.py)
- 允许 XTS 模块间导出和导入返回 `string` 的函数。内部实现和函数值适配器可使用隐藏的结果参数，XTS 源码中的类型和公开 C ABI 保持不变。托管字符串仍不可作为 C ABI 返回类型。原生调用方需要长期保留传入的字符串时须复制内容。通过 `MutSlice<string>` 写入原生缓冲区需要 `unsafe`，写入者负责保证内容寿命。

#### 记录和判别联合的返回字段

同步具名函数直接返回记录字面量时，编译器可以将新建的字符串或 Buffer 写入调用方的局部存储。普通记录和 `Result<T, E>` 等已实例化的联合均可使用这一优化。字段分别判断。读取长度、不可变别名或将字符串及 Buffer 传给已证明只借用对应参数的函数可以保持短寿命。字段被外部保存时保留该字段的原始寿命。整个记录逃逸时保留全部字段的原始寿命。

该优化不改变求值顺序、返回类型或字段的共享语义。每个调用独立保存结果。当前只分析声明顺序前八个顶层位置，联合的标签和不同分支都占位置。超出上限、通过回调返回联合、被保存的引用和异步函数体等未证明的情况保守回退。可通过 XTS 内部模块传递含字符串或 Buffer 的记录，导出 C 接口仍受原生 ABI 限制。[示例](../examples/record-return.xts) · [边界与测量](adr/0009-static-ownership-and-string-returns.md#v86-记录与判别联合的返回字段)

#### 同步回调返回值

通过函数值调用同步函数时，调用方可为字符串和普通记录的顶层字符串字段提供独立存储。同一签名的具名函数、表达式箭头和块体箭头接受相同的内部参数。签名决定这个参数是否存在，实际返回路径决定是否写入。直接返回参数、缓存或常量时仍引用原数据。这个选择和闭包本身是否需要长期保存相互独立。

编译器识别唯一返回语句中把参数或参数的某个字段直接放入新记录的包装函数。位置按输入和输出各自的字段声明顺序对应，实参仍从左到右各求值一次。转发字符串若还被保存、重复引用或通过其他路径逃逸，就保留原寿命。编译器不能证明调用方的用途时，目标位置为空。普通记录仍只分析前八个顶层位置。通过函数值传递 Buffer 或联合的结果暂不使用这种转移。

HTTP 的同步编码函数在返回前已将正文写入独立的字节缓冲区。编译器校验标准库函数体和原生调用，只有已证明的短期读取才允许提前释放该字符串。网络写入时继续保留要发送的字节。请求结束不会强制运行 GC。[回调返回示例](../examples/callback-return.xts) · [验收用例](../bootstrap/verify_callback_return.py) · [设计和实测](adr/0009-static-ownership-and-string-returns.md#v89-跨同步调用的返回值存储)

### 2.3 内存、借用和检查

- 值类型可以位于栈、静态区或调用者提供的存储。编译器维护布局、大小和对齐。热路径通过固定布局和无分配 API 表达。全程序无追踪 GC（`--no-gc`）和严格无动态分配（`--no-alloc`）检查已提供。前者允许作用域内确定性释放，后者拒绝当前存储规划可能进行的动态分配。
- `Slice<T>` 是由编译器或可信运行库构造的只读有界借用，`MutSlice<T>` 是独占写借用。两者的长度在借用期间固定。首版只支持词法作用域内的借用。切片可以传给已验证的原生函数作为参数，返回切片、将其保存到作用域外或从安全代码构造任意地址的切片都会报错。存储在借用结束前保持有效。
- 具名记录可用 `readonly body: Slice<u8>` 等字段把只读借用与其他参数一起传给同步 XTS 函数。调用端写 `item({ head, body })`，其中 `{ head, body }` 等同于 `{ head: head, body: body }`。简写也适用于普通记录，可与显式字段混用，仍需提供全部必需字段。借用记录可作为形参转交给另一同步函数，在 C 中只复制切片描述符。记录本身限于同步参数，编译器拒绝局部保存、返回、闭包捕获、异步形参、嵌套记录和 C ABI 导出。[示例](../examples/borrowed-request.xts)
- 当前 `MutSlice<T>` 从原生调用方提供的缓冲区进入 XTS。XTS 自举编译器将局部绑定视为重借用，原绑定在该作用域结束前不可访问。作为函数参数传递时，重借用在进入被调用函数时生效，到返回时结束。同一个切片不能传给同一次调用的多个可写参数。固定数组到切片的通用隐式转换只支持 `Slice<T>`。标准库 `fs.readInto` 另允许在调用期间独占借用可写的局部定长字节数组。
- 下标和地址计算必须在有效范围内。后端先完成边界与溢出检查，再计算并解引用地址。只有在证明长度、索引、寿命和别名条件均满足时才能省去对应检查。
- 所有构建配置共用检查语义及求值顺序。不可恢复的运行时检查失败触发带错误类别和位置的 trap。外部调用失败通过声明的错误结果返回。默认安全保证适用于受检查代码，并以编译器、运行库与可信 `unsafe` 实现正确为前提。
- C 后端对二元表达式的两个操作数都为普通局部变量或标量字面量时直接生成运算，其余情形用临时变量固定求值顺序。多个函数实参也按从左到右求值。索引目标只求值一次，赋值先取得目标地址，再求右侧值。指针写入先取得指针，再求写入值。运行时检查共用各源文件的路径常量，并保留各自的行号。
- 导出函数的 `Slice<T>`、`MutSlice<T>` 和 `string` 参数在进入函数体前检查非空长度对应的非空存储、元素大小乘法范围和指针对齐。检查失败触发带源位置的 trap。
- 托管引用与 `Ptr<T>` 分属不同类型。后续对象运行库首选单线程非移动标记清扫，按需链接。跨 C ABI 首版使用寿命明确的原生缓冲区、复制或显式句柄。

### 2.4 引用对象的显式克隆（设计，待实现）

标准库入口定名为 `std.clone(p)`。对支持克隆的引用类型 `T`，传入非空 `T` 返回具有独立身份的 `T` 实例。传入 `T | null` 时，结果类型为 `T | null`；输入为 `null` 时直接返回 `null`，无需调用实例方法。普通引用对象的赋值仍共享同一实例。嵌套引用的复制策略由具体类型的克隆语义决定。

### 2.5 JSON 标准模块

通过 `import * as json from "json";` 使用模块，也可具名导入。调用 `json.stringify(value)` 时，编译器依据实参的静态类型选择编码器。记录和原生类按声明顺序编码字段，实参只求值一次。布尔和数值写为 JSON 标量，非有限浮点数写为 `null`，字符串按 JSON 规则转义。元素为标量的定长数组和切片写为 JSON 数组。裸指针及含不可编码字段的静态类型在编译时报告错误。

`json.stringify` 将原生 `Map<string, V>` 编码为 JSON 对象，支持下节列出的八种值类型。成员按键首次插入的顺序写出，包括看起来像整数的字符串键。覆盖值保留位置，删除再插入排到末尾。空表写作 `{}`，可空 Map 的空值写作 `null`。键与字符串值使用相同的转义规则。整数键 Map 和 Set 会在检查时报告 `unsupported_json_type`。[示例](../examples/map-json.xts) · [测试](../bootstrap/verify_json.py)

`json.parse(text)` 读取一份完整的 JSON 文本。成功得到 `{ ok: true, value: Value }`，失败得到 `{ ok: false, offset: usize }`，偏移从 0 开始，以 UTF-16 码元计。嵌套容器最多 256 层，读出的 number 使用 binary64。根据 `Value.kind` 区分 null、boolean、number、string、array、object。解析对象后，应用可校验所需字段并显式调用类构造器。

`get(obj, key)`、`at(array, index)` 和 `keyAt(obj, index)` 返回 `ok`、`missing` 或 `error`。存在且为 null 的字段得到 `ok`，其值的 `kind` 是 `"null"`。按键查找重复键取最后一项，枚举按源码顺序保留重复项。容器保留已验证的文本，每次查找扫描该容器。序列化动态容器会再次验证其标签和文本，压紧字符串外部的空白并保留成员顺序及数字原拼写。例如回写解析得到的整个 `[1e400]` 仍得到 `[1e400]`；单独读取第 0 项得到浮点正无穷，回写该数值得到 `null`。手工构造的非法容器在序列化时触发 trap。[可运行示例](../examples/json.xts) · [模块接口](../stdlib/json.xts)

### 2.6 原生 Map 与具体类特化

用 `new std.collect.Map<string, i32>()` 直接创建，也可在 `import { collect } from "std";` 后写 `new collect.Map<string, i32>()`。下文使用 `import { Map } from "collect";` 的简写。赋值和传参共享同一实例，扩容后原有别名继续有效。

标准模块名固定为 `collect`。早期草案中的 `collections` 已移除，导入该名称会报告 `unknown_package`，不提供别名或迁移兼容层。

| 类型参数 | 支持的类型 |
| --- | --- |
| 键 `K` | `string`、`i32`、`u32`、`u8`、`usize` |
| 值 `V` | 上述五种类型，以及 `boolean`、`number`、`f32` |

| 成员 | 语义 |
| --- | --- |
| `set(key: K, value: V): void` | 插入键值或覆盖已有值。覆盖时大小保持不变。 |
| `get(key: K): V \| null` | 命中返回保存的值，缺键返回 `null`。检查 `v != null` 后可直接使用该值。 |
| `has(key: K): boolean` | 返回键是否存在。 |
| `delete(key: K): boolean` | 删除键，返回本次调用是否删除了元素。 |
| `forEach(visit: (value: V, key: K) => void): void` | 按插入顺序同步调用，先传值再传键。 |
| `readonly size: usize` | 当前键的数量。 |

字符串键按完整的 UTF-16 码元序列比较，空串、内嵌 NUL 和代理码元都参与比较。编译器按项目中实际使用的键值组合实例化，多个实例类型可在同一模块中共存。普通用户可以声明具体类，例如 `class Pair<i32, string> { ... }`，同名类以完整的具体参数列表区分。用户可声明泛型记录和判别联合。泛型类仍保留显式特化的用法。

哈希表在扩容时释放旧桶。Map 把最多四个 UTF-16 码元的键与长度直接保存在槽位，较长键的码元按集合的寿命保存。删除或覆盖后，先前取得的字符串值在当前原生入口期间可继续读取。最外层原生入口结束时回收由入口持有的桶和字符串。字符串键 Map 可编码为 JSON 对象。C ABI 仍不接收 Map。[多种键值的示例](../examples/typed-map.xts) · [标准库](../stdlib/collect.xts) · [集合设计](adr/0005-collections.md)

#### 原生 Set

通过 `new std.collect.Set<string>()` 创建空集合，也可以在 `import { Set } from "collect";` 后写 `new Set<string>()`。元素支持 `string`、`i32`、`u32`、`u8` 和 `usize`。

| 成员 | 语义 |
| --- | --- |
| `add(key: K): void` | 加入元素。重复加入保持集合大小。 |
| `has(key: K): boolean` | 查询元素是否存在。 |
| `delete(key: K): boolean` | 删除元素并返回本次是否删除成功。 |
| `forEach(visit: (value: K) => void): void` | 按插入顺序同步传入每个元素。 |
| `readonly size: usize` | 当前元素数量。 |

`Set<u8>` 有 256 种键。程序中没有发射 `Set<u8>.forEach` 时，所有模块的该类型都使用四个 64 位字组成的内联位图。第 `k` 个键对应第 `k >> 6` 个字的第 `k & 63` 位，键 `0` 和 `255` 与其他键使用相同的规则。32 字节只计成员位图，大小字段和对象布局另计。重复加入或删除缺失的键不改变 `size`。

同步、局部且不逃逸的字节集合可以完全留在栈上，插入无需扩容。[字节去重示例](../examples/byte-set.xts)可通过 `--no-alloc`。`--explain-alloc` 将该构造和写入报告为 `allocation: none`。跨函数返回或被捕获的集合仍可能分配对象，引用和别名语义不变。

布局按最终程序的具体集合类型统一选择。任何模块发射 `Set<u8>.forEach` 时，全部 `Set<u8>` 都使用原有有序哈希表，保留插入顺序与遍历期间的修改检查。此时不能依赖位图带来的无分配保证。遍历 `Set<u32>` 或 Map 不会触发该回退。增量构建须在引入和移除字节集合遍历时同步更新依赖旧布局的模块。[布局与缓存验收](../bootstrap/verify_byte_set.py)

`Set<i32>`、`Set<u32>` 和需要遍历的 `Set<u8>` 在每个 32 位桶内保存完整键，单独记录零值是否存在。`Set<usize>`、字符串 Set 和 Map 使用连续哈希区及单独的载荷区。字符串按完整 UTF-16 内容匹配，保存的键在集合可访问期间有效。赋值和传参共享同一个 Set，扩容后原有别名继续有效。[原生示例](../examples/set.xts)

#### Map 与 Set 的有序遍历

`forEach` 接收同步具名函数或箭头函数，空集合不调用回调。扩容和覆盖已有键保留原顺序，删除后重新插入排到末尾。允许嵌套遍历、重复加入已有元素、删除不存在的键和覆盖 Map 的已有值。尚未访问的键会读到更新后的值。

遍历期间新增键或成功删除元素会使当前遍历失效，包括通过别名修改、删后立即重插和最后一次回调中的修改。回调返回后，运行库先检查是否失效，再读取下一个槽位。失效时在调用处报告 `collection modified during forEach` 并终止程序。若需增删，可先记录待处理的键，等遍历结束后统一修改。[遍历示例](../examples/collection-order.xts) · [类型与运行时回归](../bootstrap/verify_collection_order.py)

C 后端可以让原生字符串 Set 和 Map 的转发方法在调用期间借用作为直接实参的数字 `toString()` 结果。插入时保存的字符串按其使用范围取得稳定存储。在同步函数中，直接构造的 `const` Map 和 Set 可以有多层不可变局部别名。所有引用都仅用于读取 `size` 或调用经验证的原生转发方法时，原始绑定在作用域退出时统一释放桶和键。字符串值 Map 通过任意别名调用 `get()` 或 `forEach()` 时，值沿用原生入口的分配策略。任一引用返回、被捕获或传给未知函数时，整组保留原路径。[集合示例](../examples/scoped-collections.xts) · [存储设计](adr/0005-collections.md#集合的局部存储)

### 2.7 原生空值与可选参数

原生 XTS 只定义一种空值 `null`。可空类型写作 `T | null`，语言中没有内建的 `undefined` 值或类型。对不可变局部 `v: T | null` 检查 `v != null` 后，在成立的分支中按 `T` 使用。`0`、`false` 和空字符串均为有效值。

可空注解支持标量、具名记录、判别联合、接口和引用类。裸指针、切片、定长数组和 `void` 作为可空载荷会收到编译诊断。可空值目前仅用于 XTS 内部调用，跨 C ABI 的签名需使用已有的 ABI 类型。

对于可空值，后缀断言 `expr!` 只求值一次。值存在时结果类型为 `T`，引用类保留实例身份。值为 `null` 时，程序在感叹号所在文件和行触发运行时错误，优化构建也保留检查。数值零、布尔假和空字符串均可通过断言。前缀 `!flag` 继续表示逻辑取反。

`std.println(null)` 输出文本 `null` 并换行；传入可打印标量的可空值时，存在则沿用该标量的打印格式，缺失则输出 `null`。`std.println("")` 和无参 `std.println()` 只输出换行。[可运行示例](../examples/non-null.xts)

参数 `value: string | null` 必须传入实参，可以显式传 `null`。参数 `value?: string` 可以省略，在函数体中其类型为 `string | null`。对这一签名，省略实参和显式传 `null` 都让函数收到 `null`。

`Map<K, V>.get(key)` 的返回类型为 `V | null`，缺键返回 `null`。当前允许存入的八种值类型均为非空类型。[可选参数示例](../examples/nullable.xts) · [Map 查询示例](../examples/map.xts)

### 2.8 原生 TCP 标准模块

通过 `import * as net from "net"` 或具名导入使用。macOS arm64 已验收同步阻塞的 IPv4 和 IPv6 TCP。`net.ipv4(a, b, c, d, port)` 以四个字节和一个端口构造 IPv4 地址。`net.ipv6(address, port, scopeId?)` 以 IPv6 数值地址文本构造 `Ipv6Endpoint`，`scopeId` 默认为 `0`。监听允许端口 `0`，系统选择的实际端口可从 `listener.port` 读取。连接使用 `1..65535` 的端口。

| 接口 | 行为 |
| --- | --- |
| `listen(endpoint, backlog?)` | 绑定并监听。省略 backlog 时使用 128。成功返回监听句柄。 |
| `connect(endpoint)`、`accept(listener)` | 返回已连接的流。 |
| `await connectAsync(endpoint)`、`await connectAsync(endpoint, timeoutMs)` | 异步连接 IPv4 或 IPv6 数字地址，绑定 `StreamResult`。详见 [2.12](#212-异步-tcp-收发)。 |
| `readInto(stream, MutSlice<u8>)`、`read(stream, Ptr<u8>, capacity)` | 读取当前可交付的字节并返回数量。对正容量读到流末尾时返回 `eof`，零容量成功返回 0。裸指针版本在 `unsafe` 中使用，调用方保证缓冲区可写。 |
| `write(stream, Slice<u8>, offset?)` | 从偏移处写入并返回实际字节数，调用方可按返回值继续写剩余数据。省略偏移时从 0 开始。 |
| `close(listener)`、`close(stream)` | 关闭句柄。复制的句柄共享同一套接字，关闭同时使旧副本失效。 |

`listen` 和 `connect` 按端点类型选用地址族，返回同样的监听和流类型。IPv6 套接字启用 `IPV6_V6ONLY`。传给 IPv6 监听或连接的地址必须是有效的 IPv6 数值文本，例如 `"::1"`。无效地址、含 NUL 的文本、IPv4 映射地址和带 `%` 区域后缀的文本返回错误码 1。需要指定区域时可传数字 `scopeId`。[IPv6 回环](../examples/net-ipv6-loopback.xts) · [IPv6 专项](../bootstrap/verify_ipv6.py)

连接句柄由同一运行库实例的当前线程入口持有。嵌套调用共享该入口的句柄，入口正常返回会关闭仍打开的套接字。运行库使用槽位编号和代数识别句柄，失效句柄与错误的句柄类型返回错误码 9。读写可重试 `EINTR`，连接中断后关闭该次尝试的套接字。发送使用 `MSG_NOSIGNAL`，对端断开以结果报告。首版验收覆盖默认与 Release 构建、分模块缓存、对端重置、C 调用者缓冲区和同线程回调重入。[回环示例](../examples/net-loopback.xts) · [专项验收](../bootstrap/verify_net.py)

Darwin 上创建或接受套接字后再设置 `FD_CLOEXEC`。多线程宿主若同时启动允许继承描述符的子进程，需在宿主协调启动与套接字创建。

二态接口失败时返回 `{ ok: false, code: u8 }`。TCP `ReadResult` 的错误变体使用 `{ kind: "error", code: u8 }`。稳定编号依次为 1 参数无效，2 权限不足，3 地址占用，4 地址不可用或不可达，5 连接被拒绝，6 连接已断开，7 超时，8 操作会阻塞，9 句柄已关闭或无效，10 资源耗尽，11 调用中断，12 其他 I/O 错误。

### 2.9 原生函数值

函数可作为带静态签名的值赋给局部变量、传入函数或从函数返回。用 `(value: i32) => i32` 声明类型。参数名用于阅读，类型匹配以参数的顺序、类型和返回类型为准。具名函数可直接用作值，有多个重载时由期望的函数类型选出签名完全匹配的一项。调用函数值时，先求值被调用的表达式，再从左到右求值实参。

`type Save = (key: string, value: string) => boolean;` 为同步函数类型命名。别名可导出、导入和转发，类型检查按展开后的签名匹配。循环别名和展开后重复的重载在编译时报错。

具名值记录可以定义 `readonly save: Save`，用具名函数或闭包初始化，经 `store.save(key, value)` 调用。记录按值复制，副本中的闭包保留其捕获环境。成员调用先求值接收者并取得函数值，再按从左到右的顺序求值实参。记录可在 XTS 模块间传递，公开 C ABI 拒绝含函数字段的签名。[可运行示例](../examples/callable-records.xts) · [KV 工厂](../examples/http-kv-server.xts)

```xts
fn apply(callback: (value: i32) => i32, value: i32): i32 {
  return callback(value);
}

fn main(): i32 {
  const cb = () => {};
  cb();
  return apply(value => value + 1, 41);
}
```

箭头支持表达式体和花括号块。参数可显式标注或从期望签名推导。表达式体可推导返回类型，含返回值的块可通过返回类型注解或期望签名确定类型。块体箭头参与重载选择时根据签名匹配，遇到歧义可标注参数类型。箭头可以使用模块级函数和导入。函数值可跨 XTS 源模块传递，原生声明、公开 C ABI 和 JSON 编码暂未开放函数值。[回调示例](../examples/callbacks.xts)

同步回调可以直接接收只读 `Slice<T>` 参数。借用只在该调用期间有效，切片不可作为回调的返回值或被闭包捕获。同步函数值可以作为异步参数或局部变量跨挂起点保存。

箭头捕获当时可见的外层局部变量或参数。外层代码和各闭包共享同一个绑定。`let` 的写入互相可见，`const` 和参数保持不可重新赋值。嵌套箭头可继续捕获祖先绑定。每次执行声明产生独立存储，因此两次调用工厂以及循环体内各轮声明互相独立。`for` 初始化器中的声明执行一次，同一次循环的各轮共享该头部绑定。裸指针、切片、固定数组、含裸指针的记录与 `this` 暂不可捕获。

有捕获的函数值由代码和环境组成。项目没有捕获时，函数值沿用带签名的 C 函数指针。无捕获箭头本身不分配环境。[闭包示例](../examples/closures.xts) · [函数值验收](../bootstrap/verify_functions.py)

编译器分别决定环境和捕获绑定的存储位置。同步箭头只在局部调用时，可以在当前作用域的栈上保存环境。允许经括号及未被捕获的 `const` 别名链调用。返回函数值、存入字段或可变绑定、被其他箭头捕获及未证明的用途都保留原存储。当前单个栈环境最多容纳 32 个指针。这个实现上限不限制源程序的捕获个数。

基本类型的共享绑定只有在所有相关环境均使用栈存储、且没有显式取地址时才能放在栈上。这包括字符串的值描述符，字符串内容仍按自身的寿命管理。若读闭包被返回，修改同一变量的局部闭包仍可在栈上保存环境，二者共同指向入口分配区中的同一个变量。嵌套捕获也遵守此规则。异步入口会从活动栈、寄存器和协程帧追踪可达的分配块，入口正常返回时释放其余分配。[局部闭包示例](../examples/local-closure.xts) · [存储专项](../bootstrap/verify_local_closure.py)

### 同步回调借用

对直接调用的同步 XTS 函数，编译器按形参检查回调的所有使用点。允许直接调用、通过未被捕获的 `const` 别名调用、转交给已证明只借用该回调的同步形参。泛型按具体实例判断。同一函数可以借用一个回调并返回另一个。经过函数值间接调用、进入异步函数、传入原生函数、被捕获或无法证明时，继续使用原来的存储路径。最多迭代八轮，未证明的调用链保守回退。借用结论不改变签名或调用约定。[示例](../examples/borrowed-callback.xts) · [专项](../bootstrap/verify_callback_borrow.py)

### 缓冲区的最后使用点

对于已有局部所有权的 `const` Buffer、编码结果和异步文件读取块，编译器跟踪全部已证明的不可变别名。在声明块中，包含最后一次使用的整条语句完成后，就可以释放独立的动态存储。外层变量在分支汇合、循环结束或写入恢复后释放。提前返回、跳出、继续循环和运行失败仍由原有清理路径兜底。作用域末尾继续使用原有退出清理。此优化不会提前提交或关闭文件，也不会消费调用者传入的借用值。

[示例](../examples/last-use.xts)依次打印使用前的堆占用 4096、别名指向的数据长度 4096 和最后使用后的堆占用 0。其他程序应以同线程的基线差值判断释放结果。统计中的累计分配量不会随释放减少，进程 RSS 也可能受系统分配器的缓存影响。

普通和分模块构建让异步入口内的模块共用同一个回收器。调用方持有的短期字符串在作用域结束时清理，长结果仍会计入累计分配量。入口分配区的对象块、字符串块和集合桶分配计入回收预算，首次触发阈值为 4 MiB。作用域持有的文件缓冲区、集合桶及其登记不消耗这项预算。局部集合仍登记为根，以保留表中引用的托管字符串。回收以块为单位，同一块中的其他分配会随仍可达的值保留。同步入口在作用域退出或入口返回时释放分配。启用 AddressSanitizer 的假栈时沿用入口分配区，开启真实栈模式可同时验证 ASan、UBSan 和回收。[回收专项](../bootstrap/verify_gc.py)

### 2.10 原生 UDP 数据报

`net` 在 macOS arm64 提供同步 IPv4 和 IPv6 UDP。`bindUdp(endpoint)` 根据 `net.ipv4` 或 `net.ipv6` 生成的端点类型，返回 `UdpSocket` 或 `Udp6Socket`。两者都可绑定端口 `0`，实际端口从 `socket.localPort` 读取。IPv6 句柄另带只读 `family` 字段，值为 `6`，对应仅接受 IPv6 的套接字。

`sendTo(socket, data, endpoint)` 发送一条数据报，支持空切片，并在成功时返回整条数据报的字节数。目标端口为 `1..65535`。IPv4 和普通 IPv6 UDP 数据报的负载上界分别为 65,507 和 65,527 字节。超过上界或宿主拒绝消息过长时返回错误码 1。

`receiveFromInto(socket, destination)` 将一条数据报读入缓冲区。需要向裸指针写入时，在 `unsafe` 中调用 `receiveFrom(socket, pointer, capacity)`。返回实际写入的 `bytesRead`、发送者 `sender` 和 `truncated`。缓冲区不足时，报文尾部被丢弃，下一次接收读取下一条数据报。空报文成功返回 0 字节和发送者。零容量接收也消费一条数据报，收到非空报文时 `truncated` 为 `true`。

IPv4 的 `sender` 为 `Ipv4Endpoint`。IPv6 的 `sender` 为 `Ipv6SocketAddress`，包含 `port`、`scopeId` 和 128 位的 `address`。`address.word0` 到 `address.word3` 依次为每四个网络字节解码成的 `u32`，例如 `::1` 对应 `(0, 0, 0, 1)`。来源地址按值返回，接收无需分配字符串。IPv6 的 `sendTo` 同时接受 `net.ipv6` 构造的文本端点和收到的 `sender`，因此可直接回包。IPv6 文本区域、IPv4 映射地址的校验沿用 TCP 规则。

`close` 按 `UdpSocket` 和 `Udp6Socket` 重载。运行库分别校验 TCP 监听、TCP 流、IPv4 UDP 和 IPv6 UDP 的句柄，入口正常退出时关闭仍持有的套接字。其他系统错误沿用 TCP 的稳定编号。[IPv4 回环](../examples/net-udp-loopback.xts) · [IPv6 回环](../examples/net-udp-ipv6-loopback.xts) · [IPv6 专项](../bootstrap/verify_udp_ipv6.py)

### 2.11 原生异步入口与定时器

```ts
import * as os from "os";

async fn main(): Promise<i32> {
  const result = await delayed(23);
  return result;
}

async fn delayed(value: i32): Promise<i32> {
  await os.sleep(10);
  return value;
}
```

- 可执行程序可用无参数、无导出的 `async fn main()`。返回类型为 `Promise<void>` 或 `Promise<i32>`，`i32` 作为进程退出状态。具名异步辅助函数支持必填的布尔、数值、`net.TcpStream`、`net.TcpListener`、`net.Ipv4Endpoint`、`net.Ipv6Endpoint` 参数，结果可为 `void`、布尔或数值，以 `Promise<T>` 标注。`export async fn` 允许 XTS 源码模块调用，C ABI 导出仍只接受同步函数。
- 异步函数可在函数体、普通块、`if`、`switch` 分支以及 `while` 和 `for` 循环体中写 `await child(...)`、`let` 或 `const` 的直接 `await` 初始化，以及 `return await child(...)`。恢复后从同一分支继续，循环条件、更新、`break` 和 `continue` 维持原有语义。实参按源码顺序各求值一次。调用方挂起，子函数完成后把结果写入调用方帧，再将调用方放入就绪队列。`Promise<T>` 当前是返回注解。可保存的 Promise、复合表达式、循环头和 `switch` 选择器内的挂起点留待扩展。
- `os.sleep(milliseconds: u32)` 由 `await` 直接调用。定时器使用单调时钟，`0` 毫秒也经过调度器。定时器登记、任务帧分配或事件循环失败时，程序输出错误并以状态 70 退出。同步等待使用 `os.sleepMillis(milliseconds: usize)`，会阻塞当前线程，遇到 `EINTR` 时继续等待剩余时长。
- 异步函数的挂起作用域可保存布尔、数值、固定字节数组，以及 `net` 的 IPv4 和 IPv6 端点、TCP 句柄和监听、连接、读写结果。跨挂起点访问的变量保存在协程帧里。编译器可以将不跨挂起点的局部数值和布尔值留在当前恢复调用的栈上。同一帧内类型相同且活跃区间不重叠的固定字节数组可共用一个字段，每次执行声明仍按原语义初始化。传输中的数组在 I/O 恢复前保持有效。分析会考虑循环条件、更新表达式和 `continue` 回边。普通同步子块沿用原有局部变量规则。异步函数体内的 `unsafe` 和箭头函数会报错。普通及增量可执行构建均支持此语法。纯同步项目按需省略异步运行时。

`xtsc run examples/async-functions.xts` 等待异步函数并打印 `42`。 [原生示例](../examples/async-functions.xts) · [异步专项](../bootstrap/verify_async.py) · [运行时 ADR](adr/0006-native-async-runtime.md)

#### 提交并行计算任务

```xts
import * as task from "task";

fn double(value: i32): i32 { return value * 2; }

async fn main(): Promise<i32> {
  const pending = task.spawn(double, 21);
  const answer = await pending;
  if answer != 42 { return 1; }
  return 0;
}
```

- `task.spawn(worker, ...args)` 在调用方从左到右求值参数，将值拷贝进任务帧，并把帧提交给线程池。任务可在调用方执行后续语句时运行。`await pending` 等待结果，期间事件循环可处理其他就绪工作。
- `worker` 须为具名 XTS 函数，签名具体且无重载歧义。参数必填，结果为标量或 `void`。支持 `boolean`、`number`、`u8`、`u32`、`i32` 和 `usize`。同步工作函数只接收标量，在整个调用期间占用一条线程。
- 具名异步工作函数用 `Promise<T>` 标注返回值，还可接收已打开的 `TcpStream` 和 `FileStream`。局部允许标量、定长字节数组、流和传输结果。挂起点包括 `os.sleep`、`net.readAsync`、`net.writeAsync`、`fs.readAsync` 和 `fs.writeAsync`。文件工作任务也可用 `stream.readInto`、`stream.write` 和 `stream.writeAll` 传输本地数组。返回独立缓冲区的读取和传输 `Buffer` 暂限普通协程。等待期间线程可运行其他任务，完成后任一空闲线程可恢复同一帧。普通 `await worker(...)` 仍在原事件循环中运行。
- 调用方先打开流，文件由创建作用域自动释放。借用文件的工作任务必须绑定并在同一块内直接等待。请在任务完成后再关闭或提交。TCP 复用事件循环和原有截止时间，关闭会唤醒在途等待。文件读写交给每个入口按需启动的一条专用线程。工作任务不支持直接调用同步 `fs` 和 `net` 操作、连接、接入、提交子任务或外部取消。其他同步阻塞调用仍占用计算线程。
- 在 `async fn` 中，提交写成独立语句或直接初始化 `const`。编译器推导 `Task<T>`，局部句柄只用于 `await`，同一句柄可在作用域内重复等待并得到同一结果。编译器在最后一次等待复制结果、相应语句结束后即可释放调用方的句柄。等待位于分支或循环内时，外层句柄保留到整个分支或循环语句结束。作用域退出仍负责清理。未使用的句柄和独立提交可以在提交后立即放弃调用方的引用，任务继续执行。调度器在完成通知后交还任务帧的所有权，两方都释放后回收帧和结果。入口退出时等待已提交任务完成。
- 第一次提交时启动线程池。默认线程数为在线 CPU 数量，上限为 8。`XTS_TASK_WORKERS` 可设为 1 到 64。无效配置及任务运行时初始化、提交或等待失败会报告错误并以状态 70 退出。

[同步示例](../examples/task-spawn.xts) · [异步定时器示例](../examples/task-async.xts) · [TCP 回环](../examples/task-tcp.xts) · [文件复制](../examples/task-io.xts) · [调度专项](../bootstrap/verify_task_spawn.py) · [I/O 专项](../bootstrap/verify_task_io.py)

### 2.12 异步 TCP 收发

macOS arm64 和 Windows x64 已验证 `const result = await net.connectAsync(endpoint)` 和 `const result = await net.connectAsync(endpoint, timeoutMs)`。两种形式均接受 `Ipv4Endpoint` 或 `Ipv6Endpoint`，复用同步连接的地址校验和错误码。参数从左到右各求值一次。调用方必须绑定 `StreamResult`。成功后通过 `result.stream` 收发并负责关闭。省略 `await` 会报 `async_call_requires_await`，直接丢弃结果会报 `async_connect_requires_binding`。连接操作在入口事件循环中执行。打开后的流可传给工作任务，支持范围见[提交并行计算任务](#提交并行计算任务)。

`timeoutMs` 是 `u32` 毫秒数。省略时遵循系统连接超时。传入 0 仍会尝试一次非阻塞连接，需要等待时立即返回 7。无效端点返回 1，拒绝连接返回 5。等待期间若截止时间与就绪同时到达，超时优先。失败和超时由运行库关闭套接字，成功后沿用 `TcpStream` 的关闭规则。仅接受数字地址。[回环示例](../examples/net-async-connect.xts) · [验收脚本](../bootstrap/verify_async_connect.py)

在已建立的 IPv4 或 IPv6 `TcpStream` 上可直接等待 `net.readAsync(stream, buffer)` 与 `net.writeAsync(stream, buffer)`。同步监听和主动连接见 2.8 节，异步接受连接见 2.13 节。`buffer` 必须是当前异步函数的固定 `Array<u8, N>` 局部变量，读取要求 `let`，写入可用 `let` 或 `const`。编译器把缓冲区放在所属协程帧，等待期间地址稳定。

读、写分别返回与同步 API 一样的 `ReadResult` 和 `WriteResult`。一次调用返回实际完成的字节数，可能小于缓冲区长度。`await net.writeAsync(stream, buffer, offset)` 从 `usize` 偏移发送剩余数据，调用方将 `bytesWritten` 加到偏移后可继续发送。偏移等于缓冲区长度时成功返回 0，超过长度返回错误码 1。正容量读在对端关闭写入且数据读完后返回 `eof`。本端关闭会唤醒等待该套接字的任务，操作返回错误码 9。TCP 就绪等待与 `os.sleep()` 共用单线程事件循环。

`await net.writeAsync(stream, buffer, offset, timeoutMs)` 为本次写入设置单调时钟截止时间，`timeoutMs` 为 `u32`。等待写就绪的重试沿用同一截止时间和偏移。`0` 只做一次立即尝试，若必须等待则返回超时错误码 7。有效句柄等待超时返回 7，本端关闭返回 9。截止和就绪同时被事件循环发现时不再发送。需要限制多次短写的总时长时，调用方可每次传入同一绝对截止时间的剩余毫秒数。[异步 TCP 专项](../bootstrap/verify_async_tcp.py)

`await os.join(first(...), second(...))` 等到两个具名的 `Promise<void>` 异步函数完成，再恢复调用方。两个调用的实参从左到右各求值一次，随后分别排队。回环示例先挂起读取的一端，另一端等定时器到期才发送，因而 `timer fired` 必须先于 `received ping`。[回环示例](../examples/net-async-loopback.xts) · [专项](../bootstrap/verify_async_tcp.py)

### 2.13 异步 TCP 服务端

`const accepted = await net.acceptAsync(listener)` 等待由 `net.listen` 建立的 IPv4 或 IPv6 监听器，返回 `StreamResult`。调用方必须绑定结果，并负责关闭成功接受的流。关闭监听器会唤醒还在等待的任务，并返回错误码 9。

`await net.readAsync(stream, buffer, timeoutMs)` 为一次读取设置单调时钟截止时间。等待重试共用同一截止时间。`0` 执行一次即时读取。有效句柄上的读取超时返回错误码 7，显式关闭返回错误码 9。超时与就绪同时被循环发现时按超时处理，保留尚未读取的数据。应用可在超时后调用 `net.close(stream)`。

`await os.workers(count, serve(listener))` 以同一组参数启动 `count` 个具名 `Promise<void>` 异步任务，全部结束后恢复调用方。实参按源码顺序各求值一次。`count` 是 `u32`，范围为 1 到 1024，越界以退出状态 70 报错。每个 worker 循环接受并处理一条连接，关闭后再接受下一条，由此限制应用持有的活跃连接数。满载时新连接等待在系统监听队列中。[服务端示例](../examples/net-async-server.xts) · [多客户端验收](../bootstrap/verify_async_server.py)

<a id="214-http11-健康端点"></a>

### 2.14 HTTP/1.1 路由和正文

`http.parseRequestHead(data, length)` 解析第一个 HTTP/1.1 请求头。状态 `0` 表示需要更多输入，`200` 表示首部有效。有效结果提供方法、原始请求目标和首部终点的字节偏移、`Content-Length` 的存在标记和值，以及 `hasChunked` 和 `connectionClose`。重复的 `Connection` 字段按逗号列表读取，任一大小写形式的 `close` 都会设置该标记。首部上限为 4 KiB，超过上限返回 `431`。接受 origin-form 目标、一个非空 ASCII `Host` 名称或 IPv4 地址及可选数字端口。`Transfer-Encoding` 仅接受一个 `chunked` 编码，忽略大小写及首尾空白。重复或畸形的长度字段、其他传输编码、同时声明两种正文分帧方式均返回 `400`。超过整数表示范围的纯十进制长度返回 `413`。`healthStatus` 对包含非零长度或分块正文的请求返回 `400`。[HTTP/1.1 消息主体长度](https://www.rfc-editor.org/rfc/rfc9112.html#section-6.3)

示例用 `methodEquals` 和 `targetEquals` 匹配原始字节。`GET /health` 返回空正文，`GET /hello` 返回 16 字节 UTF-8 文本。`POST /echo` 接受 `Content-Length` 或 `Transfer-Encoding: chunked`，最多接收 16 KiB 解码正文并逐字节回显。两种方式都支持空正文。读取先消费最终首部片段中的剩余字节，再等待后续输入。缺少分帧头返回 `411`，正文超限返回 `413`，正文提前结束返回 `400`，有 `Expect` 请求头时立即返回 `417`。[示例](../examples/http-health-server.xts)

分块请求使用十六进制块长度和严格 `CRLF`。零长度块后的空行结束整个正文，之后的字节留给持久连接的下一条请求。校验后丢弃块扩展和普通尾部字段。尾部出现 `Content-Length`、`Transfer-Encoding`、`Host` 或 `Connection` 返回 `400`。每条分帧行含 `CRLF` 最多 4 KiB，单次请求的长度行、块间分隔符和尾部字段合计最多 128 KiB，超过任一限制返回 `400`。响应仍带固定 `Content-Length`。[分块传输规范](https://www.rfc-editor.org/rfc/rfc9112.html#section-7.1) · [回环验收](../bootstrap/verify_http_health.py)

示例在 `127.0.0.1` 的临时端口启动两个 worker。每条连接按请求顺序返回响应，上一条请求后的未消费字节留给下一条。成功响应默认发送 `Connection: keep-alive`。显式请求关闭、错误响应或第 16 个响应使用 `Connection: close` 并终止复用。响应使用按字节计数的 `Content-Length`，响应头和正文分别按实际 `bytesWritten` 推进。[HTTP/1.1 持久连接](https://www.rfc-editor.org/rfc/rfc9112.html#section-9.3)

首次接入和每次成功回包后各启动一次两秒读取预算，首部和正文共享这次预算。首次或收到部分请求后超时返回 `408`。已成功回包但两秒内未收到新请求字节时，连接直接关闭。[回环验收](../bootstrap/verify_http_health.py)

发送每条响应前启动独立的两秒写入预算，响应头和正文的所有短写共用这次预算。对端持续不读取而使发送阻塞时，超时关闭连接并释放 worker。若已经发送了部分响应，客户端会看到响应提前结束。[回环验收](../bootstrap/verify_http_health.py)

#### HTTP 应用路由

官方 `http` 模块提供 `http.router()`、`http.route(app, method, pattern, handler)` 和 `await http.serveRoutes(listener, workers, app)`。注册返回加入新路由的函数值，启动前固定。同步处理函数接收 `(data: Slice<u8>, head: RequestHead, body: Slice<u8>, param: PathParam) => Response`。首部与正文按 HTTP 服务端的规则借用。`http.param(data, param)` 将匹配到的字节复制为字符串。`http.bodyText(body)` 解码正文，非法 UTF-8 通过 `.ok` 报告。`http.text(body, status?)` 和 `http.jsonResponse(encoded, status?)` 默认返回 `200`，`http.empty(status)` 返回空正文。JSON 响应的 `encoded` 由调用方用 `json.stringify` 等方式编码。[路由示例](../examples/http-router-server.xts)

路由处理函数也可接收一个 `req: Request<Slice<u8>>`。它包装同一份只读 `req.data`、`req.head`、`req.body` 和 `req.param`，借用在同步处理函数返回时结束。`Request<T>` 的 `T` 是正文类型，应用可在同步转换中把已解码的正文传给接收 `Request<Body>` 的函数。验证由解码或校验函数显式完成。读取原始正文可直接写 `http.bodyText(req.body)`。[请求对象用例](../examples/http-router-server.xts)

#### HTTP 字段借用和请求区

`http.headerView(req, name, visit)` 和 `http.queryView(req, name, visit)` 接受 `Request<T>` 和同步回调 `(value: Slice<u8>) => void`。唯一匹配时调用一次并返回 `true`，空值的长度为 0。请求头范围无效、字段缺失或重复时返回 `false` 且不调用。切片只在回调内借用，不可保存或跨挂起使用。[示例](../examples/http-views.xts)

Header 名按 ASCII 忽略大小写，值去除两端空格和制表符。Query 按解码后的键匹配和判重，值保留原始字节。例如 `?%71=a+b%2Bc` 按 `q` 查到 7 字节，文本接口返回 `a b+c`。请求目标在取范围前检查百分号编码。视图保留编码后的原始字节，需要 UTF-8 文本时使用下面的解码接口。

`http.paramView(req, visit)` 借用路由匹配的最后一个非空路径段，保留原始转义。没有匹配、范围越界、跨段、进入 Query 或未覆盖完整末段都返回 `false`，不调用回调。三个视图都只提供同步只读借用，允许用已验证的具名函数、箭头或带有 `nogc` 契约的访问者通过 `--no-gc`。普通模式仍接受普通函数值。全程序 `--no-alloc` 继续拒绝间接调用。

**直接读取十进制字段**

`http.headerInt(req, name)`、`http.queryInt(req, name)` 和 `http.paramInt(req)` 返回 `Result<i32, u8>`。它们复用相应视图的匹配和判重规则，在字节上直接解析，省去中间字符串。Header 去除两端空格和制表符，路径段不解码。Query 按表单规则逐字节解码一次，`%2B7` 为正 7，`+7` 因开头是空格而失败。接受可选的单个正负号及十进制 ASCII 数字，范围为 −2147483648 到 2147483647。解析遇到第一个错误即返回。

| `.error` | 含义 |
| --- | --- |
| 1 | 字段为空或只有正负号 |
| 2 | 遇到非十进制字符，包括未去除的空白 |
| 3 | 数值超出 `i32` 范围 |
| 4 | 缺失、重复、请求头或路径范围无效，无法选出唯一字段 |

[示例](../examples/http-numbers.xts) · [字节边界和回环验证](../bootstrap/verify_http_fields.py) · [对照基准](../bench/http_fields.py)

服务端同步准备响应时建立 4096 字节栈上请求区。编译器证明不会逃逸的局部文本和 Buffer 优先使用各自内联槽（64 个 UTF-16 码元或 128 字节），超出后按 2 字节对齐从请求区顺序取用，空间不足回退到局部作用域分配。编码结束或提前返回时恢复外层请求区，异步发送使用独立缓冲。托管分配、跨挂起的帧和长期保留值沿用原生命周期。该容量不限制请求体大小，也不改变 `--no-alloc` 的内联容量检查。

`http.header(req, name)` 和 `http.query(req, name)` 适用于 `Request<T>`，返回 `string | null`。查到一个有效的值时，返回独立于请求缓冲区的 UTF-8 解码字符串。值为空时返回 `""`。所查项缺失、重复或无法解码时返回 `null`。查找按需执行，范围受首部的 4 KiB 上限约束。

- `header` 按 ASCII 大小写无关规则匹配字段名，移除字段值两端的空格和制表符。重复字段按无效值处理，适合读取必须唯一的凭据或参数。 [HTTP 字段规则](https://www.rfc-editor.org/rfc/rfc9110.html#name-fields)
- `query` 按原始 `&` 和每项首个 `=` 切分，随后解码 `%HH`，把原始 `+` 转成空格。解码后的键区分大小写，无等号的键取空值。重复项按解码后的键判断。 [表单查询解码](https://url.spec.whatwg.org/#urlencoded-parsing)

类型管道示例用同步 `guard(req)` 检查单值请求头并返回 `Result<Principal, InputError>`。守卫通过后校验查询参数，再解码和验证正文，最后调用接收 `Request<Count>` 的处理函数。失败阶段直接返回响应。路由调用前，服务端已按现有读取预算接收并分帧正文。 [端到端示例](../examples/http-typed-pipeline.xts) · [回环验收](../bootstrap/verify_http_request_pipeline.py)

`http.bearerToken(authorization)` 从请求头值解析单个 Bearer 凭据。方案名按 ASCII 大小写无关规则匹配，方案名后允许一个或多个空格，格式无效返回 `null`。`http.bearerUnauthorized(false)` 返回带 `WWW-Authenticate: Bearer` 的 `401`，传入 `true` 时附带 `error="invalid_token"`。`http.bearerForbidden()` 返回带 `error="insufficient_scope"` 的 `403`。直接构造 `Response` 记录时，普通响应设置 `challenge: 0`。 [Bearer 规范](https://www.rfc-editor.org/rfc/rfc6750.html#section-3) · [JWT 路由示例](../examples/http-jwt-server.xts)

路由模式是最长 1 KiB 的 ASCII 原始路径，区分大小写。模式可用末尾的 `/:name` 捕获单个非空路径段。请求的查询串不参与匹配，参数保留 `%HH` 原拼写。相同方法下，匹配的最后一次注册优先。`HEAD` 先查显式路由，再查 `GET`，并只发响应首部。路径无匹配返回 `404`，路径匹配而方法不支持时返回 `405`，`Allow` 由匹配的 `GET`、`HEAD`、`POST`、`PUT`、`PATCH`、`DELETE`、`OPTIONS` 生成。非这七种方法的注册或无效路径模式会使 `serveRoutes` 返回 `false`，并且不会接受连接。路由闭包按注册顺序逆序匹配，比较直接读取请求字节，不为路径匹配创建字符串。[路由验收](../bootstrap/verify_http_router.py)

#### 流式 HTTP 请求体

`await http.serveStream(listener, workers, maxBodyBytes, open)` 支持定长和 chunked 上传。`maxBodyBytes: usize` 限制**解码后的正文字节数**，传 `0` 只接受空正文。`Content-Length` 超限时直接返回 `413`，不调用 `open`。分块上传在读到超出剩余额度的块长度时拒绝该块。请求头上限为 4 KiB，分帧行含 `CRLF` 最多 4 KiB，分帧元数据累计最多 128 KiB。

```xts
// 每次请求调用一次 open，返回该请求专用的同步消费者。
open: (data: Slice<u8>, head: RequestHead) => BodyConsumer
BodyConsumer = (event: BodyEvent, chunk: Slice<u8>) => BodyAction
```

`data` 只覆盖有效的请求头。消费者可在闭包里保存计数器等独立状态。首部切片和每次回调的 `chunk` 都只在本次同步调用内有效，不允许保存、捕获或跨 `await` 使用。需要保留的字节应在回调内复制。正文直接借用 512 字节的网络读缓冲，单次交付边界与发送端的 HTTP 块、UTF-8 字符或应用记录边界无关。

| `event.kind` | 字段与交付规则 | 返回动作 |
| --- | --- | --- |
| `start` | 首部校验通过后一次，空正文也会触发 | 继续、暂停或提前响应 |
| `data` | 零到多次。`offset` 是这批数据在解码正文中的起始字节偏移，只有此事件的切片非空 | 继续、暂停或提前响应 |
| `end` | 正文和尾部字段均已消费，`length` 为总字节数 | 必须返回 `http.bodyRespond(response)`，否则返回 `500` |
| `abort` | `length` 为已交付字节数，`status` 为响应状态，传输失败且无响应时为 `0` | 返回动作被忽略 |

`http.bodyNext()` 继续读取。`http.bodyPause(milliseconds)` 在本次回调结束后暂停该连接的新读取和已缓冲数据的交付，其他连接仍可运行。两秒读取预算从开始等候本次请求头起算，包含正文和暂停时间。暂停最长为剩余预算，不重置计时。断连可能在恢复后的下一次 I/O 才被检测到。回调自身同步执行，耗时工作仍会阻塞事件循环。

每个已启动的消费者恰好收到 `end` 或 `abort` 之一。超限、读取超时、坏帧或正文提前结束分别对应 `413`、`408`、`400`、`400`。在 `start` 或 `data` 提前返回 `http.bodyRespond(response)` 会以实际响应状态触发 `abort` 并关闭连接。只有完整消费后才允许按原规则复用连接，保留下一条请求已到达的字节，每条连接最多 16 次请求。

响应沿用 16 KiB 缓冲和独立的两秒写入预算。流式入口不提供原始 `echo` 或流式响应。`serve`、`serveRoutes` 和 `createServerWithBody` 的缓冲正文上限仍为 16 KiB。

[上传示例](../examples/http-stream-server.xts) · [回环与生命周期验收](../bootstrap/verify_http_stream.py) · [分配与 RSS 测量](../bench/http_stream.py)

#### HTTP 服务端与客户端入口

`await http.createServer(listener, workers, handler)` 在已经打开的 TCP 监听器上运行固定数量的 worker。同步 `handler` 接收只读首部缓冲和 `RequestHead`。有效输入到 `head.headerEnd` 为止，缓冲区尾部清零。返回的 `ServerResponse` 指定 `status`、`text`、`echo` 和 `allowPost`。文本按 UTF-8 编码并限制为 16 KiB，`echo` 交给服务端读取并原样回显固定长度或分块上传的二进制正文。动态字符串继续使用 XTS 的入口分配区。示例把监听建立和路由留给调用方。[服务端示例](../examples/http-health-server.xts)

`await http.createServerWithBody(listener, workers, handler)` 在首部和正文均读完后调用同步处理函数。回调接收 `(data: Slice<u8>, head: RequestHead, body: Slice<u8>) => ServerResponse`，两段切片只在调用期间借用。`body.length` 是实际解码的字节数，空正文得到长度为零的切片。`head.contentLength` 保留首部声明的长度，分块请求中为零。固定长度和分块正文共用首部的两秒读取预算，解码上限为 16 KiB。首部或正文无效、读取未完成或超时时，服务端在调用处理函数前终止请求。返回 `echo: true` 时沿用回显约束，要求状态为 `200`、`text` 为空串、请求声明正文分帧方式且方法为非 `HEAD`。服务端会将正文后的字节留给同一连接的下一条请求。[内存键值服务示例](../examples/http-kv-server.xts)

键值示例在传入 `--snapshot` 时从当前目录的 `kv.json` 恢复状态。文件缺失时从空表启动。文件存在时要求根值为 JSON 对象，键沿用路由的 ASCII 规则，拒绝重复键和非字符串值。上限为 64 个键、每个值 16 KiB UTF-8、整个快照 256 KiB，包含末尾换行。已有文件读取或校验失败会在监听前退出。每次 `PUT` 用 `forEach` 复制当前 Map，在副本上修改并调用 `json.stringify`。`fs.writeFile` 同步原子替换文件成功后才切换内存中的 Map 并返回 `204`。保存超限或文件写入失败时返回 `500`，原有内存值和磁盘快照保留。每个快照目录由单个服务进程使用。同步文件写入期间事件循环会等待，恢复保证覆盖进程重启。[键值示例](../examples/http-kv-server.xts) · [失败及重启专项](../bootstrap/verify_http_kv_snapshot.py)

`await http.fetch(url)` 或 `await http.fetch(url, timeoutMs)` 异步执行 HTTP 或 HTTPS GET，得到 `{ ok: true, status, body }` 或 `{ ok: false, code }`。在 `async fn` 中直接等待，或用 `const`、`let` 绑定等待结果。macOS 上由系统 libcurl multi 将网络就绪和超时交给 XTS 事件循环，同一循环可在等待响应时继续处理定时器、套接字和其他请求。[客户端示例](../examples/http-fetch-async.xts) · [libcurl multi](https://curl.se/libcurl/c/libcurl-multi.html)

默认超时为 5000 毫秒，响应正文上限为 1 MiB。每个事件循环最多同时处理 64 个请求，超出的请求立即返回错误。接收有转义的 ASCII URL，限制协议为 HTTP/HTTPS，并校验 TLS 证书和主机名。重定向的状态与正文直接返回。UTF-8 正文按 XTS 字符串寿命保留在入口分配区。错误码依次为 1 无效地址或参数，2 超时，3 正文过大，4 无效 UTF-8，5 传输或 TLS 失败，6 系统库不可用，7 循环内并发请求达到上限。[客户端验收](../bootstrap/verify_http_fetch.py)

### 2.15 strings 标准模块

通过 `import * as strings from "strings";` 使用文本工具，也可具名导入。字符串参数的位置和长度以 UTF-16 码元计数，与 `string.length` 一致。`indexOf(text, part)` 返回 `part` 第一次出现的起始下标，找不到时返回 `-1`，空 `part` 在包括空串在内的任何文本中都返回 `0`。`startsWith`、`endsWith` 和 `includes` 返回 `boolean`，空 `part` 分别匹配空串、文本开头或文本结尾。

`substring(text, start, end)` 先把两个边界钳制到 `[0, text.length]`，负值按 `0` 处理，`start` 大于 `end` 时交换，再返回选中的码元。越界边界返回空串或整段文本，不触发运行时错误。`trim`、`trimStart` 和 `trimEnd` 删除两端的 ECMAScript 空白，包括 ASCII 空白、`U+00A0`、`U+1680`、`U+2000` 到 `U+200A`、`U+2028`、`U+2029`、`U+202F`、`U+205F`、`U+3000` 和 `U+FEFF`。返回文本使用入口分配区，调用方不需要复制。

`parseInt(text)` 返回 `Result<i32, u8>`。输入只接受可选的正负号和十进制数字，必须消费全部输入。前后空白、进制前缀、小数点和尾随字符都算非法输入。成功得到 `{ ok: true, value: i32 }`。失败得到 `{ ok: false, error: u8 }`，`error` 为 `1` 表示没有数字，`2` 表示包含非法字符，`3` 表示超出 `i32` 范围。`-2147483648` 和 `2147483647` 都在范围内。

`decodeUtf8(data)` 解码完整的 `Slice<u8>`，`decodeUtf8(data, start, end)` 解码半开字节区间 `[start, end)`。成功得到 `{ ok: true, text: string }`。空区间得到空串，内嵌 NUL 保留。非法 UTF-8 或无效范围返回 `{ ok: false }`。解码结果持有自己的字符串数据，可在输入切片的借用结束后继续使用。[模块接口](../stdlib/strings.xts) · [验收脚本](../bootstrap/verify_strings.py)

`encodeUtf8Into(text, destination: Ptr<u8>, capacity: usize, offset: usize)` 在 `unsafe` 中将 UTF-8 写到缓冲区的字节偏移处，保留内嵌 NUL，成功返回实际写入的 `bytesWritten`。调用方提供 `capacity` 个可写字节，空指针仅与零容量组合。非法 UTF-16、无效偏移或空间不足时返回 `{ ok: false }`，缓冲区内容保持原样。

`matchesAscii(text, data, start, end)` 逐字节比较 ASCII 字符串和切片的半开字节区间，区分大小写。范围无效或字符串含非 ASCII 码元时返回 `false`。

本版不提供 `split`。该接口需要可增长数组，待数组能力落地后再加入；当前可先用 `indexOf` 循环定位分隔符。[可运行示例](../examples/strings.xts) · [模块接口](../stdlib/strings.xts) · [运行库](../src/runtime/text.c) · [验收脚本](../bootstrap/verify_strings.py)

### 2.16 原生动态对象

`v_object` 是带身份的可变引用。同步 XTS 函数可接收、传递和返回该引用。以下代码的 `alias` 和 `obj` 指向同一对象。

```ts
const obj: v_object = { count: 1, detail: { ready: true }, pending: undefined };
const alias = obj;
alias["count"] = 2;
const count = obj.count as number;
const present = Object.hasOwn(obj, "pending");
```

- 字面量在 `v_object` 或 `v_value` 类型上下文中构造动态对象。字段可以用标识符或简写，重复字段按求值顺序覆盖。支持点号和字符串下标读写。索引赋值依次求值接收者、键和右侧表达式。
- 动态属性读取得到 `v_value`。它可以保存 `undefined`、`null`、布尔、数值、字符串和对象引用。写入时自动装箱，`u8`、`u32` 和 `i32` 无损装箱为 `number`。装箱 `usize` 或 `f32` 需要先用 `as number` 转换。用 `as number`、`as string`、`as boolean` 或 `as v_object` 取出值，标签不匹配时触发带位置的 trap。
- 缺失的属性读出来是 `undefined`。`Object.hasOwn(obj, key)` 可以区分缺失与存有 `undefined` 的自有属性。`===` 和 `!==` 按标签比较，字符串与字符串键按 UTF-16 内容匹配，对象按身份比较。
- 编译器按需链接对象运行时。四个自有字段内联保存，扩容后用哈希索引定位属性。键和字符串值由运行时保留。动态对象沿用现有分配区。在异步入口运行的同步代码中，对象和循环引用由现有 GC 管理。动态对象和动态值的直接 C ABI、可空存储及跨 `await` 保存均超出本版范围。
- 对象字面量的标识符键与点号访问可直接使用静态 UTF-16 键及编译期哈希。在同步代码中，如果 `const` 字面量含 1–4 个不同字段，且所有使用都只通过点号访问已有字段，编译器可将对象替换为各字段的局部 `v_value`，保留求值顺序、受检转换和字符串寿命。引用会逃逸、通过下标访问或新增字段时，编译器生成常规动态对象操作。[性能语料](../bootstrap/bench_v_object.py)
- 后续 ECMAScript 能力包括删除与键枚举、属性描述符、原型、Symbol 键、动态数组和函数属性，以及与 JS/npm 的互操作。[可运行示例](../examples/v-object.xts) · [运行库](../src/runtime/v_object.c) · [专项验收](../bootstrap/verify_v_object.py)

### 2.17 JWT 验证

`jwt.verifyHs256(token: string, key: Slice<u8>, policy: VerifyPolicy)` 返回 `Result<VerifiedClaims, JwtError>`。`policy` 提供期望的 `issuer`、`audience` 和 Unix 秒数 `now`，校验成功后可从 `result.value.claims` 读取 `json.Value` 对象。调用方提供 32 到 1,024 字节的高熵密钥。在 macOS arm64 上，验证调用系统 `CCHmac`，用 `timingsafe_bcmp` 比较摘要，再由 `memset_s` 清除密钥副本。 [模块实现](../stdlib/jwt.xts) · [HS256 规范](https://www.rfc-editor.org/rfc/rfc7518.html#section-3.2)

输入上限为 4,096 字节，使用三段规范、无填充的 Base64url。MAC 覆盖原始编码的 `header.payload`。JOSE 首部只接受 `alg: "HS256"` 和可选的 JWT `typ`，`typ` 匹配 `JWT` 或 `application/jwt` 时忽略 ASCII 大小写。首部和声明对象的重复字段按解码后的名称检测。签名通过后才解析声明并检查策略。 [JWS 紧凑序列化](https://www.rfc-editor.org/rfc/rfc7515.html#section-3.1) · [JWT 最佳实践](https://www.rfc-editor.org/rfc/rfc8725.html#section-3)

访问令牌要求匹配 `iss` 和 `aud`，并提供 `exp`。`aud` 可为单字符串或字符串数组。顶层声明和受众数组上限各为 64 项。`now < exp` 时令牌未过期。若提供 `nbf`，要求 `now >= nbf`。`iat`、`sub` 和 `jti` 若提供则校验类型。日期使用有限的 `number` 秒数，允许小数，并限制在 `±(2^53 - 1)`。 [JWT 声明](https://www.rfc-editor.org/rfc/rfc7519.html#section-4.1)

失败时 `result.error.code` 依次表示 1 编码无效，2 密钥长度无效，3 校验策略无效，4 JOSE 首部无效，5 MAC 不匹配，6 声明无效，7 发行者不匹配，8 受众不匹配，9 已过期，10 尚未生效。HTTP 示例把这些失败统一映射成 `401`，通过验签且具备 `items:read` 权限时返回 `200`。 [HTTP 示例](../examples/http-jwt-server.xts) · [专项验收](../bootstrap/verify_jwt.py)

## 3. 编译器和构建

```text
.ts 模块 → TypeScript Compiler API 适配层 → .xts 入口
.xts 模块（实现与原生声明）
  → XTS lexer/parser，固定 Rust seed 用于引导与恢复
  → 原生子集校验与模块解析
  → 有类型的控制流 IR
  → C11 与 Clang 扩展
  → 目标文件 → 系统链接器 → 可执行文件或库
```

`.ts` 适配层锁定 TypeScript 6.0.3，按项目选项提供语法树、符号、返回类型推断和常规诊断，缺省开启 strict，再输出原生子集 `.xts`。相对导入和再导出图按符号合并，生成内部函数与唯一类型名。默认/重命名导入导出、命名空间类型及类型依赖参与同一图解析，包含类型边的模块环直接报错。泛型函数按调用类型单态化，闭包和函数值转换为提升后的函数、环境与静态分派。捕获保留共享写入、TDZ 和 `for (let ...)` 的迭代环境，结构回调按字段投影。原生入口初始化模块图，保留模块副作用、共享导出绑定与默认快照，闭包分配区在正常结束时统一释放。普通类保留共享引用写入和实例身份。对象字面量的共享写入仍待实现。支持范围和命令见[转换工具](../tools/typescript/README.md)。原生校验器判定可执行子集、布局与借用约束。IR 保存源位置、求值顺序、检查、原生类型、指针操作和汇编约束。C 后端使用显式规则处理浮点、整数操作、访存对齐和别名。若测得 C 解析或工具链启动占主导，或 C 难以表达所需的机器语义，再用同一语料评估直接生成 LLVM IR。 [TypeScript Compiler API](https://github.com/microsoft/TypeScript/wiki/Using-the-Compiler-API) · [Clang 用户手册](https://clang.llvm.org/docs/UsersManual.html)

### 3.1 命令行

```sh
xtsc main.xts -o app
xtsc run main.xts --release -- arg1 "arg with spaces"
xtsc run examples/when.xts --feature trace
xtsc run examples/graphics-math.xts --no-alloc
xtsc run examples/window.xts --feature smoke
xtsc run examples/prof.xts --metrics
xtsc examples/explain-alloc.xts --explain-alloc
xtsc examples/explain-alloc.xts --explain-alloc --json
xtsc examples/no-gc.xts --no-gc --check --json
xtsc run examples/no-gc.xts --no-gc --release --metrics
xtsc examples/no-alloc.xts --no-alloc --check --json
xtsc run examples/no-alloc.xts --no-alloc --release --metrics
xtsc -c core.xts -o core.o
xtsc api.xts --emit=dylib -o libapi.dylib
xtsc api.xts --emit=decl -o libapi.d.xts
xtsc main.xts --emit=import-header --import-prefix app_ -o host.imports.h
xtsc main.xts --emit=c -o main.c
xtsc main.xts --release -o app
xtsc main.xts --check --json
xtsc check-server
xtsc main.xts --lex --json
xtsc main.xts --complete <byte-offset> --json < editor-buffer.xts
xtsc main.xts --definition <byte-offset> --json < editor-buffer.xts
xtsc fmt main.xts
xtsc fmt --check main.xts
xtsc fmt --stdin < editor-buffer.xts
xtsc lint --json main.xts
xtsc init [directory]
xtsc --source=ts app.ts -o app
xtsc run --source=ts app.ts --release -- arg1
xtsc --source=ts app.ts --check --json
```

自举驱动默认按 `.xts` 处理输入。显式给出 `--source=ts` 后，驱动启动 PATH 中的 `ts2xts`，并把自身的绝对路径传给它。适配器读取 `.ts` 和项目配置，生成原生 `fn` 声明，再交回同一份驱动检查、构建或运行。`--project/-p` 可选指定配置，`--out-dir` 可保留中间文件。TypeScript 程序从顶层语句开始执行。源代码检查失败时，TypeScript 诊断指向原始文件，XTS 检查产生的诊断和提示则指向生成的代码。

`xtsc init [directory]` 用于创建最小可运行项目。省略目录时初始化当前目录；目标不存在时创建单层目录，父目录必须已存在；目标存在时必须是空目录。非空目录、普通文件或无法创建的目标返回 1 且不修改已有内容。命令以独占创建方式写入 `main.xts`、`README.md` 和 `.gitignore`，不覆盖任何已有文件；任一步失败时删除本次创建的文件，若目标目录也是本次创建且已空则一并删除。成功时输出 `Initialized XTS project in <target>`。未知选项、空路径和多个目录参数返回 2。

可执行文件入口为根模块的无参数 `main` 函数。返回 `void` 时退出码为 0，返回 `i32` 时交由宿主解释。编译器生成宿主入口。`-c` 输出可重定位目标文件。带 C ABI 导出的原生产物会同时生成供 C 导入的 `.h`。`--emit=decl` 生成供 XTS 导入的原生声明。链接驱动负责传递所需运行库和系统库，C 调用方可用相同输入直接链接。静态归档使用目标平台工具生成。

`xtsc run` 复用可执行文件构建流程和缓存，将产物放进本次运行的临时目录。子进程继承工作目录、环境和标准输入输出，接收 `--` 后的全部参数。CLI 返回程序的退出码，Unix 子进程被信号终止时返回 `128 + 信号编号`。构建和运行结束后清理本次临时产物。持久产物通过常规构建命令生成。

`--check` 只执行加载、词法、语法和静态检查，不生成 C，不启动 Clang，也不写原生产物。与 `--json` 组合时 stdout 输出单个 JSON 对象：

```json
{
  "version": 1,
  "success": true,
  "diagnostics": [],
  "hints": [
    {"path": "/project/main.xts", "line": 2, "column": 12, "label": ": u32"}
  ]
}
```

诊断字段包括 1-based `path`、`line`、`column`、`endLine`、`endColumn` 和 `message`。`hints` 只列出省略注解的本地变量推导结果。失败时进程返回 1，成功返回 0；参数错误返回 2。VS Code 扩展只消费该协议，不复制类型规则。

`xtsc check-server` 为编辑器提供跨请求复用的检查会话。启动后 stdout 第一行是 `XTS-CHECK-SERVER 2`。随后每个请求是一行 `<check|lint> <请求ID> <UTF-8路径的十六进制>`，每个响应是 `<请求ID> <JSON字节长度>`、换行、对应长度的 JSON 和末尾换行。请求 ID 用于拒绝错配响应，路径使用十六进制以免空格和换行改变帧边界。协议版本变化时提升握手版本，避免旧客户端静默解释新格式。

服务端按规范化模块路径和精确源码文本复用 lex/parse 结果。缓存 AST 时同时校验模块的 `source_id`，模块顺序变化会使受影响项重新解析。函数级类型检查复用还要求编辑器接口摘要逐字节一致，函数声明范围的源码完全一致，函数声明位置也完全一致。接口摘要覆盖模块导入及绑定、类型声明与布局、导出标志、函数和重载签名、外部符号和符号表；任一接口变化都会使该次请求放弃函数复用。函数正文不变但其前方注释导致声明下移时，也必须重新检查并更新提示坐标。依赖文件内容、导入拓扑、类型布局、签名、导出可见性或函数位移因此不会返回旧诊断。

Rust 检查结果 JSON 的结束位置使用按源文件预计算的行起点，再二分定位并只计算所在行的字符列，不逐条重扫整个文件。该优化必须保持与 `span_end_position` 完全相同的 1-based 行列语义，Unicode、CRLF、空行和文件末尾位置由差分测试覆盖。当前 Rust 工作区构建与两端 XTS 自举驱动均提供 v2 协议。固定恢复种子和旧自举包缺少协议时，客户端回退到 `--check --json` 或 `lint --json`。

XTS 自举驱动每次重新解析导入路径并读取源码。只保留最近一次检查成功的模块图。所有模块路径、内容、顺序、导入边和标准库身份一致时可重发完整 JSON。发生编辑后，只对声明、节点索引及位置稳定、函数源码未变且需要恢复的类型编号为内建类型的普通同步函数复用检查结果。泛型特化、集合和任务等项目采取保守重查。失败检查和 lint 不替换成功缓存。客户端的请求时限覆盖写请求、读取响应头、正文及末尾换行。[Windows 验收](../bootstrap/README.md#windows-常驻检查服务)

`xtsc fmt <file>` 先完成词法和语法校验，再把结果写回原文件。格式器按花括号层级使用每层两个空格缩进，行首连续的闭合花括号各自回到对应层级，把同一行内二元运算符和赋值号两侧的纯空白间隔规范为一个空格，统一使用 LF，保留至多一个连续空行，删除受保护文本之外的尾随空白，并让非空文件以一个换行结束。连续的 `<<` 和 `>>` 作为一个运算符处理，类型泛型的尖括号、一元运算符、字符串、模板和注释中的内容不参与间距改写。语法错误时不写文件。需要改写时，新内容先写入同目录临时文件，完整刷新后恢复原权限位并原子替换目标；失败或进程在发布前退出时，不截断原文件。`--check` 在需要改写时返回 1 且不写文件，`--stdin` 从标准输入读取未保存缓冲区并把结果写到标准输出，二者不能同时使用，也不能再附带输入文件。

同一行内的逗号和冒号采用 `Map<i32, number>`、`value: i32` 的间距，可选参数采用 `value?: i32`。函数签名、控制流块和箭头体按相邻标点补齐花括号前的空格，行内花括号按 `{ value }` 和 `{}` 处理。格式器只编辑同一物理行上的纯空白间隔，行内注释或模板文本的保护范围由词法分析决定。语义、类型和 ABI 诊断由 `xtsc --check` 提供。

`xtsc lint <file>` 检查格式器拥有的风格规则，包括 `lint/indentation`、`lint/operator-spacing`、`lint/punctuation-spacing`、`lint/trailing-whitespace`、`lint/blank-line`、`lint/final-newline` 和 `lint/line-ending`。存在警告时返回 1。空文件保持干净。`--json` 复用检查协议的外层结构，并为每条诊断增加 `severity: "warning"` 和上述稳定的 `code`。词法或语法错误以 `severity: "error"`、`code: "parse"` 返回；格式化或 lint 的临时状态分配失败以 `code: "internal"`、`message: "cannot allocate lint state"` 返回，仍保持 `version: 1`、`success: false` 和空 `hints`。

```json
{
  "version": 1,
  "success": false,
  "diagnostics": [
    {
      "path": "/project/main.xts",
      "line": 2,
      "column": 1,
      "endLine": 2,
      "endColumn": 14,
      "severity": "warning",
      "code": "lint/indentation",
      "message": "use two spaces per block indentation level"
    }
  ],
  "hints": []
}
```

Rust CLI 与 XTS 自举驱动均提供 `fmt` 和 `lint`，使用同一 JSON 协议和稳定规则代码。两者文件入口遵循 `.xts` 解析规则，省略后缀时先查同名 `.xts`，再查目录的 `index.xts`。语法错误的具体文案可随编译器实现变化。

`--lex --json` 输出自举差分协议，字段包括 `version`、`success`、`tokens` 和 `diagnostics`。每个 token 保存 kind、值、UTF-8 字节 start/end 与 1-based line/column。它独立于编辑器协议。宿主入口提供 `argumentCount()` 与 unsafe `argument(index)`，后者返回 NUL 结尾的 `Ptr<u8>`，越界返回空指针。`nullPtr()` 和指针形成/转换要求 unsafe。`sizeOf(value)` 依据实参的静态类型返回目标布局大小。实参仅用于类型检查，运行时不求值。

`--complete <byte-offset> --json` 从 stdin 读取编辑器缓冲区，以传入的文件路径解析相对导入。偏移量从 0 开始，以 UTF-8 字节计。光标位于导入命名空间的成员位置时，输出 `{ "version": 1, "items": [{ "name": "print", "signatures": [...] }] }`，每个导出函数一项。成员补全接受未写完的调用，无需代码生成或链接。

`--definition <byte-offset> --json` 以已存在的 `.xts` 路径为入口，从 stdin 读取当前缓冲区，以磁盘上的依赖文件解析相对导入。光标落在已绑定的函数调用名称内时，返回 `{ "version": 1, "definitions": [{ "path": "/absolute/file.xts", "start": 20, "end": 25 }] }`。范围指向匹配重载的声明名称，以 UTF-8 字节计，包含 `start` 且排除 `end`。在 `await os.sleep(10)` 中查询 `sleep` 会定位到标准库 `os.xts` 的声明。未找到目标时返回空数组。查询无需生成代码或链接。

#### nogc 函数与回调契约

```xts
nogc fn increment(value: i32): i32 {
  return value + 1;
}

nogc fn apply(value: i32, visit: nogc (item: i32) => i32): i32 {
  return visit(value);
}

fn main(): void {
  const first = apply(40, increment);
  std.println(apply(first, (value) => value + 1));
}
```

[可运行示例](../examples/nogc-contract.xts) 输出 `42`。[专项](../bootstrap/verify_nogc_contract.py)覆盖正反例、重载、静态泛型、模块缓存和编辑器检查。

- `nogc` 是上下文关键字。同步顶层函数可写作 `nogc fn` 或 `export nogc fn`，函数类型可写作 `nogc (x: T) => R` 或取类型别名。暂不接受异步函数、类方法或用户原生声明自行标注。导出给原生调用方的声明不携带可重新导入的效果证明。
- 在普通检查、构建和整程序严格检查时，显式声明均建立独立的检查入口。即使没有 `main` 或从未调用，非泛型函数也要通过验证。泛型按实际激活的静态实例验证。直接调用普通 helper 时递归检查其实现。递归组按调用图处理，不会无限展开。
- 需要 `nogc` 的参数、绑定或返回值可以接收普通同步具名函数，前提是编译器能定位并验证具体实现。来源可以跨模块，也可以经过多层括号和没有类型标注的局部 `const` 别名。内联箭头从期望类型取得契约，已知的局部箭头也能单独验证。创建闭包所需的捕获、装箱及存储仍归创建方检查。
- 推导只在需要保证时生效。普通声明和其未标注别名的类型提示保持原签名。普通实现优先匹配普通重载，显式 `nogc` 实现优先匹配 `nogc` 重载。只有选中的候选会要求证明，不能根据函数体是否安全重新选择重载。参数及结果内嵌的函数类型仍须相同。
- 把函数赋给显式普通类型会丢失保证。普通函数值形参、普通返回值、字段和可变 `let` 也不能用初始实现推导保证。需要穿过这些边界时应声明 `nogc` 类型。不能用 `as` 强制添加保证。
- 作用域内能确定释放的动态分配仍合法。若结果在调用方不提供目标存储时可能落入托管区，则不能提供无条件契约。没有目标保证的已知别名间接调用也遵循此规则。未验证原生调用、无法追溯且无契约的间接调用和其他可能进入托管区的路径均被拒绝。
- `xtsc input.xts --check --json` 对含契约的模块图复用实际发射的存储决策，向空设备写入，不启动 Clang。无契约的普通检查仍走原类型检查路径。
- 函数体违规返回 `no_gc_violation`，调用链从最近的检查入口开始。参数或赋值不匹配保留 `argument_type` 或 `type_mismatch`，诊断中的 `expected` 和 `actual` 区分效果。普通模式下其他函数仍可使用托管内存。通过函数契约不能替代整程序 `--no-gc`，也不能证明间接调用满足 `--no-alloc`。

[推导示例](../examples/nogc-inference.xts)把未标注的 `increment` 和箭头函数分别传给要求 `nogc` 的静态泛型 `apply<i32>`。两次调用把 40 变成 42。可用 `xtsc run examples/nogc-inference.xts --no-gc --release` 复现。

**按调用点验证同步借用**

对于同步具名 XTS 函数，编译器可以把最后一个必填普通回调形参的调用要求交给每个直接调用点验证。前提是该形参仅被同步借用，并且实际被调用或转交给同样受检查的形参。仅接收而未调用的回调不产生执行要求，创建闭包仍单独检查。转发允许经过带括号的标识符和未标注类型的局部 `const` 别名。无法确定实现的返回值、可变别名和擦除了保证的普通类型不能提供证明。

同一静态泛型实例接收不同回调时，逐条检查每个可达调用点。一个安全实参无法替其他调用点背书。这个规则不改变签名和重载排名。显式或上下文要求的 `nogc` 函数必须独立满足契约，不能借用特定调用方的保证。需要无条件执行回调时，在参数类型上声明 `nogc`。[回调示例](../examples/borrowed-callback.xts) · [推导回归](../bootstrap/verify_nogc_inference.py)

**常驻检查的摘要复用**

`check-server` 保留最后一次成功检查的解析结果、响应和独立的函数摘要。模块、导入、声明、位置与节点编号符合复用条件后，仍须核对函数源码和直接调用目标。首版只跳过无存储依赖的同步标量函数体发射。摘要以声明和有序调用点记录依赖。每次编辑都重新绑定类型、登记检查入口、重放有效调用边并验证可达性，依赖的私有实现变化也会生效。泛型实例、闭包、原生调用和需要存储规划的函数仍重新分析。失败请求不替换上次成功的快照。设置 `XTSC_EFFECT_DEBUG=1` 可在标准错误查看复用和重新检查的函数数。完全相同的成功响应可直接命中，不产生这行统计。详见[专项](../bootstrap/verify_nogc_inference.py)。

#### 无追踪 GC 检查

`--no-gc` 要求原生 XTS 程序从 `main` 出发的可达调用不依赖追踪回收。检查通过时，整程序和分模块构建都省去 `XTS_GC_COLLECTOR`、`runtime/gc.c` 和入口的 `xts_gc_begin/end`。普通构建沿用原有策略。作用域结束时确定释放的长字符串、Buffer、集合桶，以及由运行时管理生命周期的任务和定时器仍可动态分配。该选项不能保证零分配。

- `xtsc entry.xts --no-gc --check [--json]` 返回版本 1 的 JSON。检查复用类型检查和 C 发射时的存储选择，向系统空设备写入 C，不启动 Clang、不写构建缓存。成功保留常规诊断、类型提示与调用信息。
- 构建可执行文件、`run` 和 `--emit=c` 时须再次显式传入 `--no-gc`。允许 `--metrics` 和增量构建。缓存区分普通和受检模式。检查失败不覆盖已有产物或写入成功缓存。
- 要求有合法的 `main`，包括仅发射 C 的情况。不能与 TypeScript 输入、`--link`、库、原生对象、头文件、声明输出、补全、定义跳转或 `--explain-alloc` 组合。参数冲突返回 2，入口或类型错误保留原诊断。

编译器对重载选择和泛型实例化后的直接调用建图，包含跨模块函数、方法、构造器和已知的异步调用。从 main、显式契约和按需验证的回调实现广度优先遍历，每个函数体只访问一次。其他不可达普通函数仍须通过类型检查。带已验证契约的回调可间接调用。若间接调用的具体实现能通过不可变绑定确定，也可直接沿调用边验证该实现。函数内不按实参和条件值排除分支。可能进入托管区的返回值、字段和捕获，无法解析的间接调用，未经验证的原生调用和部分 I/O 操作均保守拒绝。

首次发现违规时返回 1。诊断 `code` 为 `no_gc_violation`，主位置指向违规表达式，`message` 给出原因。`callChain` 按入口到违规函数的顺序列出调用点，每项含 `path` 和源码范围。违规直接出现在入口时数组为空。VS Code 的 **XTS: Check No GC** 对已保存入口手动运行此检查，问题面板可跳到每个调用点。保存时的普通检查也会验证显式契约。

可用下面两个输入观察不同的拒绝原因。

```sh
xtsc examples/explain-alloc.xts --no-gc --check --json
xtsc compiler/driver.xts --no-gc --check --json
```

第一条定位到 [`label(42)`](../examples/explain-alloc.xts#L8)，其返回值可能使用托管存储。另行用 `--explain-alloc` 可查看哪个用途阻止了局部存储。第二条从 [`main` 调用 `cBytes`](../compiler/driver.xts#L583) 到 [`strlen`](../compiler/loader.xts#L25)。当前没有为该原生调用登记分配契约，因此编译器自身也会被拒绝。诊断表达的是缺少静态保证。

[可运行示例](../examples/no-gc.xts) · [实现决策](adr/0009-static-ownership-and-string-returns.md#v93-无追踪-gc-检查) · [专项](../bootstrap/verify_no_gc.py)

##### 动态长度文本的调用方存储

普通构建和 `--no-gc` 共用文本目标选择。编译器验证 `strings.substring`、`trim`、`trimStart`、`trimEnd` 的原生输入和输出流向。同步具名函数直接返回结果，或将结果绑定到 `const` 后立即原样返回时，可逐层转发调用方的同一个目标，无须为每层复制字符。调用点仍需证明结果仅供局部使用。输入长度可以由运行时决定。

每个已证明的局部目标内联容纳 64 个 UTF-16 码元。空结果无需分配。超出槽容量时运行库向该目标的独立作用域申请存储，在拥有者退出作用域时释放，包括循环的下一轮、提前退出和返回。累计分配量可以增长，当前存活量应随作用域回落。`--explain-alloc` 用 `string-result` 的 `caller` 和 `local` 分别表示返回转发与局部持有，`conditional` 表示运行时长度决定是否需要动态分配。

`bytes.toUtf8` 的局部不可变解码结果可使用独立目标，分配报告的类型为 `decode-result`。通过 `.ok` 后可直接打印 `.text` 或读取其长度。解码失败保留原有失败分支。此规则不保证任意联合返回值可以跨函数转移。未能证明安全的逃逸在普通模式保留原有托管寿命，在 `--no-gc` 中拒绝。此规则也不新增跨 `await` 的局部文本存储。[示例](../examples/owned-text.xts)

##### 可变局部字符串

Windows x64 v119 会为符合条件的同步局部 `let` 字符串选择独立的存储槽。普通重赋值、`+=`、模板插值和能写入调用方目标的函数都可使用它。每个字符串值仍按内容读取。重新给变量赋值时，赋值前保存的字符串必须保持原值。

```typescript
let label = "Track ";
label += 3;
label = "[" + label + "/" + label + "]";  // [Track 3/Track 3]
const saved = label;
label += "!";
std.println(saved);                        // [Track 3/Track 3]
```

上例的 `saved` 保留旧值，当前分析会保守地让整个 `label` 使用托管存储。若仅同步读取长度、比较、拼接、输出或传给已证明借用的函数，可在局部持有结果。返回该变量、保存别名、取地址、捕获或交给可能保留实参的原生函数都会阻止复用。参数、字段、数组元素和异步恢复帧沿用各自的存储规则。使用 `--explain-alloc --json` 查看 `string-join` 的 `storage`。当分析找到阻止复用的引用时，`unprovenUse` 会给出位置。

从 Windows v121 起，`let caption = family` 可以借用同一作用域中寿命足够的不可变字符串，前提是 `caption` 没有独立的动态结果槽且没有逃逸。对已有独立槽的两个可变局部字符串，直接赋值 `sub = text` 可以把内容复制到接收方的槽中。此时 `--explain-alloc` 显示 `string-snapshot`。接收方必须能独立证明局部使用，不能借助这次赋值循环推导安全性。保存旧值的 `const` 别名、分支表达式中的跨槽引用以及真实逃逸仍沿用保守处理。

写入先按原有顺序求出所有操作数。右侧可以多次引用旧值，或选择直接保留它。局部槽内联容纳 64 个 UTF-16 码元，超出容量时使用作用域存储。写入新的拼接结果前，若旧块容量合适且没有操作数读取它，可以复用这块存储。其余情况在新结果就绪后再释放旧块。作用域正常结束、跳出循环或提前返回都会清理局部槽。同步 HTTP 请求区中的数据仍按请求区的寿命释放。

在[可运行示例](../examples/mutable-text.xts)中，`--explain-alloc` 报告两次 `string-join -> local (conditional)`。`conditional` 描述这种存储策略在超过容量时的行为。单独运行 `--no-alloc --check` 会进一步检查入口可达的长度上界，本例的两次拼接都能证明放得下。

复用底层块时，`prof.memory().allocatedBytes` 仍累计每次申请的有效载荷，`heapUsed` 只包括当前持有的存储。两者都不等于进程峰值工作集。[生命周期与容量回归](../bootstrap/verify_mutable_text.py)

#### 无动态分配检查

`--no-alloc` 是 `--no-gc` 的严格模式，隐含不启用追踪回收器。它从 `main` 沿直接调用检查：只有当前 C 发射器能证明不需要动态堆分配的操作才通过。通过后整程序和分模块构建同样省去 `XTS_GC_COLLECTOR`、`runtime/gc.c` 与入口的 `xts_gc_begin/end`。

这里的动态分配指 XTS 编译器、发射代码和运行库主动申请的堆存储，包括字符串拼接或长字符串块、Buffer、动态对象与闭包环境、Map/Set 扩容、JSON、文件与网络缓冲区，以及任务帧、协程帧和定时器队列。原生契约依赖随包受信运行库，自定义 `--std` 或 `--runtime-dir` 不自动获得这些契约。C 库、操作系统启动和内部缓冲的实现不属于该证明范围。Windows 的 `--no-alloc` 入口跳过需要分配的 UTF-8 `argv` 转换，直接使用 CRT 参数。

检查复用 `--no-gc` 的入口可达图与发射时的实际存储决策。所有实际存储决策仍标为 `conditional`、`dynamic` 或 `unknown` 的位置默认拒绝。仅用于解释报告的库调用提示本身不是分配点，调用图仍会检查其实现或原生契约。当前可接受的典型操作包括标量运算、固定数组、局部标量记录、递归和直接函数调用；显式登记的内部无分配原生操作包括标量数学函数、时钟与休眠、字符串查询和整数解析、向调用方缓冲区写入 UTF-8、`bytes.at` 和 `prof` 计数读取。用户声明的原生函数、间接调用、未知标准库函数和任何动态容器操作仍需额外证明。

##### 有界内联证明

对已选为局部 `xts_local_string` 的目标，编译器计算静态上界，证明运行时不会走到增长分支。上界可沿不可变别名和已证明有界的直接函数返回值传播。可变局部字符串只在已知当前值上界的写入点参与推导。

- 字符串字面量、字符串 `+` 和模板插值。字符串按 UTF-16 码元计，数字、整数和布尔文本按格式化缓冲区上限 32 个码元计。总上界不超过 64 个码元时，`xts_join_strings_in` 只写入内联缓冲，不调用堆分配。
- `bytes.fromUtf8(string)` 的 UTF-8 字节上界不超过 128 字节，`bytes.from(array)` 的固定 `Array<u8, N>` 长度为 `N <= 128`，以及输入已有界时的 `bytes.slice` 和 `bytes.concat`。这些 Buffer 写入调用方 `xts_local_string` 的 128 字节内联区。
- `strings.substring`、`strings.trim`、`strings.trimStart` 和 `strings.trimEnd` 在输入上界不超过 64 个 UTF-16 码元时可写入局部目标。裁剪不会增加码元数。即使截取范围很小，编译器仍要求输入上界已知。截取可能拆开代理对，后续编码按每码元最多 3 字节保守估算。
- `bytes.toUtf8` 对不超过 64 **字节**的有界 Buffer，可将解码结果写入局部槽。每个有效 UTF-8 字节最多贡献一个 UTF-16 码元。空输入成功，非法输入返回 `.ok == false`。可检查局部不可变结果的 `.ok`，成功后直接打印 `.text` 或读取 `.text.length`。若把文本保存到外部变量，则拒绝该局部目标。
- [可变局部字符串](#可变局部字符串)的写入紧跟同一块内的声明或字面量重置时，可以用刚写入的值计算旧文本的上界。普通重赋值按右侧表达式计算，`+=` 还要加上左侧旧值。不会把循环外的初始长度当成每次迭代开始时的长度。多次连续追加通常仍需运行时检查。
- 上述证明只在当前调用点确实传入非空局部目标时成立。参数长度未知、可变值缺少当前上界、捕获逃逸、超过对应容量或结果需要托管存储时，仍按原规则拒绝。动态集合、JSON、任务、定时器、文件与网络 I/O、未知原生函数和间接调用尚未纳入有界证明。

严格检查的证明是编译期的，不依赖某次输入的运行时长度。`--metrics` 可用于核对通过的程序实际 `allocatedBytes`、`heapUsed`、`objectAllocations` 和 GC 次数均为 0。

- `xtsc entry.xts --no-alloc --check [--json]` 返回版本 1 的 JSON，成功结果与普通检查一致。失败返回 1，诊断 `code` 为 `no_alloc_violation`，`message` 以 `--no-alloc:` 开头，`callChain` 按入口到违规函数列出调用点。
- 构建可执行文件、`run` 和 `--emit=c` 时须再次显式传入 `--no-alloc`。它允许 `--metrics` 和增量构建，缓存键区分普通、`--no-gc` 和 `--no-alloc` 三种模式。检查失败不覆盖已有产物或写入成功缓存。
- 与 `--no-gc` 一样，要求合法的 XTS 可执行入口，不能与 TypeScript 输入、`--link`、库、原生对象、头文件、声明输出、补全、定义跳转或 `--explain-alloc` 组合。
- VS Code 的 **XTS: Check No Alloc** 对已保存入口手动运行检查，并可在问题面板沿调用链定位。保存时的自动检查保持原行为。

[可运行示例](../examples/no-alloc.xts) · [有界示例](../examples/no-alloc-bounded.xts) · [实现决策](adr/0009-static-ownership-and-string-returns.md#v94-无动态分配检查) · [有界证明决策](adr/0009-static-ownership-and-string-returns.md#v95-有界内联证明) · [专项](../bootstrap/verify_no_alloc.py)

#### 静态分配说明

`xtsc <input.xts> --explain-alloc [--json]` 读取磁盘上的 XTS 源文件和导入图，可指定 `--std`。采用整程序 C 生成的存储决策，入口可以没有 `main`。生成的 C 流写入系统空设备，不启动 Clang、不运行程序、不产生编译产物或写入构建缓存。查询不能和 `run`、`--emit`、`-o`、`--metrics`、`--incremental`、`--check`、补全或定义查询组合。编辑器只在手动执行 `XTS: Explain Allocations` 时运行。

默认文本为每个位置给出文件、行列、存储、是否可能单独分配、释放条件与原因。`--json` 成功时 stdout 返回单个对象，包含 `version: 1`、`success: true`、`scope: "user-modules"`、`sites` 和空的 `diagnostics`。输入、绑定、类型和代码生成失败沿用编译器错误协议，返回非零状态，不混入部分站点或 C 源码。

| 站点字段 | 语义 |
| --- | --- |
| `path`、`start`、`end`、`line`、`column`、`endLine`、`endColumn` | 原文件路径和半开范围。偏移按 UTF-8 字节从 0 起，行列从 1 起，列按 Unicode 码点计。 |
| `worker` | 为真时，该位置来自工作池版本的恢复函数。同一异步函数可以另有事件循环版本。 |
| `kind`、`storage` | 区分分配操作和结果位置。例如 `string-join` 的 `caller` 表示可接收调用者提供的目标，`string-result` 的 `managed` 表示这个调用点未提供局部目标。 |
| `allocation` | `none` 表示该操作不需单独分配，`dynamic` 表示执行时请求动态存储，`conditional` 取决于长度、容量或目标，`unknown` 表示缺少证据。 |
| `release`、`reason` | 释放条件及解释。包括作用域、最后使用点或退出、调用者、帧、任务、传输完成、托管区及运行时等。托管区的具体回收时间不能由此推断。 |
| `unprovenUse` | 可选。同一源文件中首次使局部候选失效的引用范围。它表示静态分析无法证明安全，不意味着运行时必然逃逸。 |

报告涵盖后端发射的用户模块，包括导入的 XTS 模块、静态泛型实例和未必被调用的函数。同一位置可能对应多个实例、工作池版本和不同的存储决定。标准库内部、底层系统调用及分配器自身的开销不逐条展开。原生调用和间接调用可能标为未知。回调的返回存储与回调内部开销分别判断。固定字节数组复用帧时，`none` 只适用于该数组，帧本身仍可能动态分配。静态站点数不能换算为运行次数、分配次数或峰值内存。

`string-borrow` 表示已证明的同步字符串传参。站点的 `storage` 为 `borrowed`，`allocation` 为 `none`，`release` 为 `caller`。这仅说明传递该参数不需要分配，字符串在调用结束前一直有效。实参表达式的 `string-result` 或 `string-join` 可以另有 `conditional` 站点。即使另一个用途使结果保留在托管区，这次调用仍可只借用该值。

[示例](../examples/explain-alloc.xts)中，`label(42)` 返回的 7 个 UTF-16 单元需要 14 字节。编码结果可以使用局部 Buffer。128 字节的局部 Buffer 可内联，129 字节需在作用域内分配 130 字节，末尾包含一个补齐字节。两种长度都标为 `conditional`。实际申请量通过单独运行的 [prof 统计](#运行时统计-prof)核对。[双代回归](../bootstrap/verify_explain_alloc.py)

### 3.2 构建配置和增量

目标构建配置如下。

| 配置 | 行为 |
| --- | --- |
| 开发 | 默认配置。常驻 TS 增量前端、逐模块目标文件缓存、并行 Clang，从 `-O0` 起步。 |
| 发布 | 使用 `-O2`、链接裁剪和独立调试信息。在真实负载验证收益后启用 ThinLTO、PGO 或 CPU 特化。 |

缓存键包含源码及相关依赖指纹、目标架构和 ABI、构建选项、工具链版本和运行库 ABI。调用方复用取决于所依赖的公开签名、布局和调用约定。依赖泛型实例或内联实现的调用方还追踪实际使用的函数体。无关的私有实现变化只重编所属模块，需要时重新链接。成功产物原子发布，失败结果不会进入缓存。

构建报告记录前端检查、IR 生成、Clang 与链接耗时，以及缓存命中和失效原因。 [TypeScript 增量构建](https://www.typescriptlang.org/docs/handbook/project-references.html) · [Clang ThinLTO](https://clang.llvm.org/docs/ThinLTO.html)

Rust seed 的整程序内容寻址缓存键覆盖所有模块的路径和源码、emit、优化级别、`--keep-c`、当前工作目录、动态库 install name、macOS 可执行文件最终基名、Unix 进程 umask、C 编译器标识与版本、1 MiB 以内编译器文件的 SHA-256、编译器相关环境变量白名单（包括 `SDKROOT`/`DEVELOPER_DIR`、include 搜索路径、`TZ`、Clang 配置目录覆盖和 `XTSC_TOOLCHAIN_FINGERPRINT`）、宿主 OS/ARCH、xtsc 可执行文件的完整 SHA-256，以及编译器身份。编译器身份包含编译器路径、大小、时间戳、小型编译器文件内容，并递归哈希候选 Clang 系统和用户配置目录的内容；`CLANG_CONFIG_FILE_SYSTEM_DIR`、`CLANG_CONFIG_FILE_USER_DIR`、`XDG_CONFIG_HOME` 或 `HOME` 改变配置位置时，实际目录路径也会进入摘要。编译器版本探测结果按编译器身份和工具链指纹缓存，重复命中不再启动 `--version`。自定义编译器 wrapper 的外部配置属于信任输入，配置变化时由调用方更新 `XTSC_TOOLCHAIN_FINGERPRINT`。

命中发生在类型检查、C 生成和 Clang 之前，产物通过 staging 目录发布。manifest 记录缓存键、每个产物、头文件和生成 C 源的大小、SHA-256 与权限，并带 footer 校验和及记录计数；修改、截断、权限变化或把条目复制到其他键目录都按 miss 丢弃并重建。manifest 还递归快照 `CPATH`、`C_INCLUDE_PATH`、`CPLUS_INCLUDE_PATH`、`OBJC_INCLUDE_PATH` 和 `OBJCPLUS_INCLUDE_PATH` 中的每个 include 搜索根，包括尚不存在的根。任意深度的新增 shadow header、缺失根后来被创建或目录符号链接改向都会在 Clang 启动前使旧条目失效。

缓存未命中时，xtsc 先执行一次 `clang -M` 预检取得实际头文件集合并逐个哈希，再执行使用 `-MD -MF` 的真实编译。编译完成后重新读取依赖集合并重哈希，同时重验 include 搜索目录和完整编译器配置；集合、内容或配置在构建期间变化时跳过缓存发布，避免把旧输入对应的产物绑定到新输入。生成 C、头文件或 Clang 配置包含 `__TIME__`、`__DATE__`、`__TIMESTAMP__`、`__BASE_FILE__` 等易变预定义宏时禁用缓存写入，因为相同输入可在不同时刻展开为不同结果。声明路径与 canonical 路径同时记录，depfile 中的空格和 `$$` 转义会被还原，tab 作为路径字节保留；未转义 CR/LF 无法可靠区分路径字节和记录分隔，出现时跳过缓存写入。

缓存恢复、普通可执行/目标文件构建和 `--emit=c` 共用多文件发布流程：先校验所有目标，把所有新内容复制或写入同文件系统 staging，再备份所有旧目标并按 sidecar、主产物的顺序 rename。任一步失败时逆序删除已发布的新文件并恢复备份，因此修复失败不会留下新 ABI 头文件、新 C 源和旧二进制的混合状态。缓存条目本身仍通过 staging 目录整体 rename 发布。

只要 `LIBRARY_PATH`、`COMPILER_PATH` 或 `CCC_OVERRIDE_OPTIONS` 非空，当前实现就禁用整程序缓存，因为这些机制可以注入未纳入键的归档、对象、响应文件或配置输入。主输出与派生 `.h` 或 `--keep-c` `.c` 路径冲突时构建报错，避免覆盖主产物；macOS 和 Windows 按大小写不敏感方式检查该冲突。新建缓存根目录在 Unix 上使用 `0700`。缓存目录属于可执行内容信任边界，SHA-256 用于发现意外损坏，不能防御同时改写产物和 manifest 的写入者；不得将缓存目录放在不可信用户可写的共享位置。编译器与 SDK 安装及普通输入文件应在一次构建期间保持稳定；前后快照会拒绝可观察到的并发变化，但不隔离能够反复换入换出输入的敌对进程。无导出构建成功时会删除带 xtsc 标记的旧派生头文件，不删除其他用户文件。

XTS 自举驱动的 `--cache-dir` 或 `XTSC_CACHE_DIR` 启用整程序 C/ABI 和目标文件缓存。C/ABI 键覆盖运行中的编译器身份、规范化模块路径、读取到的源码字节、实际导入边、标准库身份及输出种类。macOS 使用 Mach-O 签名摘要，Windows 使用编译器可执行文件的 SHA-256。命中后复用生成的 C、头文件或声明。独立 `--check --json` 仍完整检查。

目标文件键覆盖预处理后的 C 字节、运行中的 XTS 编译器身份、Clang 编译参数及工具链身份。预处理保留系统头文件行标记，将生成 C 的临时文件名归一。未命中时 Clang 编译参与哈希的同一份快照。原生构建每次预处理，整程序构建每次链接可执行文件或动态库。转发脚本、无法确认的 Clang 配置和失败的快照构建回退到普通 Clang 调用。缓存目录必须由当前用户控制，文件内容校验用于发现意外损坏。`--no-cache` 强制绕过全部编译缓存。

Windows v116.1 起，整程序和分模块构建共享外部 C 对象。命令行 `--link` 和包清单选中的小写 `.c` 文件按原顺序分别处理。每次都重新预处理，保留源文件名和头文件行标记，缓存键覆盖该快照、编译器和工具链身份、优化级别及 DLL 模式。修改不相关的 XTS 函数不会使原生对象失效。命中时将校验过的对象恢复到本轮私有暂存目录，未命中时编译同一份快照。其余对象、归档和系统库保留在有序链接输入中。`--verbose` 对每个参与缓存的 C 文件报告 `native C object cache hit`、`miss` 或 `unavailable`。

macOS 的系统 `/usr/bin/clang` 由 `xcrun` 转发。驱动每次通过 `xcrun --find clang` 获取实际编译器，使用同一路径执行探测、预处理和对象编译，并由 `xcrun` 提供 SDK 环境。工具链回执包含实际编译器与其加载的库。无法解析路径或验证回执时，驱动按用户提供的命令构建整程序。

Windows 目标文件缓存适用于便携包的 LLVM-MinGW 23 x64 布局。整程序目标文件的键包含 C/ABI 键、优化级别、预处理快照及工具链路径和内容摘要。驱动校验 `clang.exe`、实际驱动、目标配置、公共配置和两个编译器 DLL。无法确认该布局时保留整程序构建。缓存项通过同目录临时文件发布，读取时核对键、长度和内容摘要，损坏时重新生成。Windows 分模块构建让生成代码和首个外部 C 文件的预处理与工具链校验重叠。两个大型编译器 DLL 分别计算内容摘要。模块键包含共享前缀、模块编号与段内容、编译器及工具链、优化级别和 DLL 模式。启用缓存的 Windows 分模块 EXE 构建允许通过 LLD 直接链接模块归档、已编译的原生 C 对象、`.obj`、`.o`、`.lib`、`.a` 和包清单选中的系统库。驱动核对便携包的工具链目录、编译器、配置、DLL 和链接器内容摘要。符合条件时，按模块顺序将校验后的缓存内容与本轮新编译的目标文件写入一个私有临时归档，使用 `--whole-archive` 链接全部成员。缓存内容最多在内存保留 256 MiB，超出后恢复到暂存目录。禁用缓存、DLL、未识别的输入类型、库路径覆盖或与固定版本不匹配时保留 Clang 响应文件链接。无法验证工具链或切分预处理快照时回退到整程序构建，`--verbose` 会报告回退。[专项](../bootstrap/verify_windows_cache.py)

macOS 和 Windows 的可执行文件和动态库支持显式 `--incremental`。单独使用该选项会分模块构建，跨次复用还需要启用缓存。Clang 一次预处理共享运行库和全部模块段，再将预处理结果拆成独立编译单元。每段包含本模块实现和声明、已绑定跨模块调用的原型，以及所用类型的传递布局。目标文件以共享运行库、本模块段、编译器和工具链身份为键。私有函数体改动及未被引用的公开签名改动通常只重编定义模块。已使用的签名或布局改动也会使依赖它的模块失效。生成 C 前检查整个项目中同一原生符号的声明是否一致。运行库需求、模块编号或重载次序的变化仍可能扩大失效范围。最多同时编译四个模块。

分模块构建每次加载和解析完整源码图。启用缓存时，C/ABI 快照区分入口、产物类别和头文件模式。源码图、编译器和缓存内容校验通过时，直接使用快照进入预处理。校验未通过时执行全量绑定、类型检查和 C 生成。

Windows v116.2 起，分模块 EXE 构建在上述直接链接路径增加最后一级缓存。每个编译器和入口只保留最近一次成功缓存的 EXE。键覆盖运行的编译器、实际链接参数及顺序、模块归档、外部对象、启动文件和所有选中库的内容。私有暂存目录和输出名归一，已发布的 EXE 不参与命中判断。直接输入中的外部文件保持只读共享，直到缓存映像校验或链接完成。`-lNAME` 仅在固定静态链接命令的首个搜索目录命中 `libNAME.a` 时复用，`-l:FILE` 要求精确命中。薄归档、位码、隐式库指令和无法解析的输入都需要实际链接。

`--verbose` 的 `executable cache hit` 表示已取得校验通过的映像。`miss` 表示重做链接，成功后才原子替换缓存，`unavailable` 表示本次直接链接跳过 EXE 缓存。失败时保留原有产物与最近一次成功的缓存。每轮仍执行预处理，保证能观察新出现的头文件和动态宏。

v116.2-r1 起，构建命中后将映像保留到输出目录加锁。仅当目标为链接计数为 1 的可读普通文件，且无只读属性、无重解析点、长度和所有字节都一致时，才保留现有 EXE 及其修改时间。其余情况仍先写入私有暂存文件，再原子替换目标。配套 C 头文件继续参与同一发布事务，EXE 发布失败时恢复旧头文件。`xtsc run` 每次使用自己的私有程序文件。

macOS 上，模块目标可直接以 Mach-O 文件存入缓存，文件扩展属性保存覆盖键和对象内容的 SHA-256。写入通过临时文件加原子重命名发布。命中后链接器通过文件描述符读取校验过的同一 inode。缓存缺少校验值或内容不符时按未命中处理。文件系统无法保存扩展属性时继续使用容器格式。文件描述符不足或链接器无法使用描述符时，复制对象到私有暂存目录后链接。显式 `--link` 输入仍由链接器每次读取。

macOS 的分模块工具链探测可同时获取 Clang 选出的编译命令和 Darwin 链接命令。解析确认只有一个编译作业和一个原生 `ld` 作业后，驱动将有序模块对象及本次暂存产物路径填入链接参数，直接启动 `ld`。每次重新取得链接参数，保留 Clang 选出的 SDK、目标和库。含额外编译作业、无法确认的计划以及直接链接失败仍通过 Clang 驱动处理。该路径只复用本次探测的参数，构建仍执行链接。

## 4. 原生调用与加载

- 使用 `as` 的指针转换、解引用、内联汇编和未经安全包装的原生调用要求显式 `unsafe`。首版用内建形式 `unsafe(() => { … })` 表达词法块，编译器直接展开块内容。宿主版内联汇编由 IR 保留目标架构、模板、输入输出约束、寄存器及内存 clobber，并使用 Clang 扩展发射。设备访问的 `volatile`、原子操作和硬件屏障各自保留独立语义。

当前纵切已实现 `addressOf`、`ptrRead`、`ptrWrite`、`ptrReadVolatile`、`ptrWriteVolatile`、`ptrOffset`、`ptrIsNull` 和保守受限的 `asm("nop")`。取地址、读写、偏移、`asm` 和所有 extern 调用都要求 `unsafe` 块。`ptrIsNull` 可直接判空。`addressOf` 只接受可变局部变量或可变数组元素，`Ptr<T>` 支持布尔、数值、固定宽度整数和固定布局 `string`。`ptrOffset` 通过 `uintptr_t` 计算元素字节偏移，并在乘法或地址加法溢出时 trap。当前 `asm` 只接受空模板、`nop` 或 `nop;`，其他模板会被拒绝，直到输入输出约束和完整 clobber 模型落地。指针寿命、空值、对齐和 provenance 在 unsafe 边界内由调用方负责。

自举编译器在类型检查时验证生效的每条 `declare fn` 原生导入，包括没有调用点的声明。`when` 未选中的分支除外。`--check`、常驻检查和生成 C 使用相同的原生符号与签名规则。链接名须匹配 `[A-Za-z_][A-Za-z_0-9]*`，且不能是 `main`，否则报 `invalid_c_extern_symbol`。`declare fn read(): string;` 报 `unsupported_c_extern`。在 Windows v121 可用 [`copy string`](#原生字符串返回) 获得独立结果。可以传入 `string`，或用 `declare fn read(out: Ptr<string>): void;` 接收由原生端提供的视图，调用方须保证底层 UTF-16 存储在读取期间有效。普通 C 函数仍可能保留参数，编译器不会自动推断其借用保证。检查不验证外部库是否提供该符号。[原生导入测试](../bootstrap/verify_native_imports.py)

macOS 动态库输出已实现 `--emit=dylib`。内部函数采用静态链接并在生成目标中隐藏，显式导出函数保留默认可见性，生成头文件描述 C ABI。集成测试用独立 C 进程的 `dlopen` 和 `dlsym` 加载并调用该库。从 XTS 程序主动加载动态库、静态归档 `.a`、`.node` 适配和库缺失/符号缺失诊断尚未进入当前纵切。
- C ABI 支持固定宽度标量、指针加长度、状态码、输出参数和约定的释放函数。调用声明应来自 C 头文件或经确认的显式签名。跨边界的缓冲区声明所有权与保留期限。C 调用方保证传入指针指向足够大、正确对齐且在调用期间有效的存储，并保证 `MutSlice<T>` 的存储在调用期间由该参数独占访问。当前导出入口已校验 `Slice<T>`、`MutSlice<T>` 和 `string` 的非空存储、长度乘法范围和指针对齐；同步借用的指针限本次调用使用。需要跨调用保留时通过独立分配或句柄交接。
- `.a` 和 Windows `.lib` 交给目标平台链接器。Windows 的导入 `.lib` 需要相应的 `.dll`。`.dylib`、`.so` 和 `.dll` 由系统加载器解析，再按已声明的 ABI 调用。缺库、缺符号和不兼容目标应产生明确错误。动态加载器提供地址，函数签名和内存契约由可信包装器保证。
- 公开 C 头文件描述 ABI 和释放协议。应用内部记录、托管引用和运行库对象的布局由编译器管理。C++ 库使用 `extern "C"` 包装。

参考 [扩展内联汇编](https://gcc.gnu.org/onlinedocs/gcc/Extended-Asm.html) · [Windows 动态链接](https://learn.microsoft.com/en-us/windows/win32/dlls/about-dynamic-link-libraries)

### 只读原生指针

Windows x64 v120 在原生指针的每一层区分写权限。`ReadonlyPtr<T>` 对应 C 的指向只读元素的指针。`const` 绑定只限制给变量重新赋值。`const p: Ptr<u8>` 仍可通过 `ptrWrite(p, value)` 改写元素。

| XTS | C 参数 | 可执行的操作 |
| --- | --- | --- |
| `Ptr<u8>` | `uint8_t *p` | 读写字节，按字节偏移 |
| `ReadonlyPtr<u8>` | `const uint8_t *p` | 读取字节，按字节偏移后仍只读 |
| `Ptr<ReadonlyPtr<u8>>` | `const uint8_t **p` | 可替换 `*p`，通过它只能读取字节 |
| `ReadonlyPtr<Ptr<u8>>` | `uint8_t * const *p` | 可通过 `*p` 写入字节，禁止替换 `*p` |
| `ReadonlyPtr<ReadonlyPtr<u8>>` | `const uint8_t * const *p` | 只能读取指针槽和字节 |
| `Ptr<void>`、`ReadonlyPtr<void>` | `void *p`、`const void *p` | 传递地址、判空或取得指针本身的大小 |

```ts
declare fn picture(): ReadonlyPtr<u8> from "host_picture";
declare fn capture(pixels: ReadonlyPtr<void>): boolean from "host_capture";

fn send(): boolean {
  unsafe(() => {
    const pixels = picture();
    if (ptrIsNull(pixels)) { return false; }
    return capture(pixels);
  });
}
```

- **同层转换。** 赋值、实参、返回值和条件表达式允许 `Ptr<T>` 隐式转为 `ReadonlyPtr<T>`。嵌套时 `T` 必须完全相同。对可写指针槽放宽内层类型会使它接受只读地址，其他别名却仍可写入该地址，因此禁止这种转换。
- **不透明地址。** 元素本身不是指针时，类型化地址可隐式转为同权限的 `void` 地址，也可同时收紧为只读。重载优先选精确匹配，再选同元素只读视图，然后选同权限的 `void` 地址，最后选同时擦除元素类型并收紧权限的地址。对不透明地址直接读写或偏移报 `opaque_pointer_access`。需确认地址实际指向的类型、对齐和范围，再在 `unsafe` 中显式转换，例如 `p as ReadonlyPtr<u8>`。
- **显式转换。** `as` 不能去掉外层只读限定，违反时报告 `readonly_pointer_cast`。任一侧含只读限定且涉及多层指针时，改变内层类型报 `readonly_pointer_indirection`。普通单层地址可在保留或收紧权限的前提下显式转换元素类型。原有可写裸指针之间的底层转换仍由调用方保证正确。
- **读写和偏移。** 调用带裸指针参数或返回值的 XTS 函数也需要 `unsafe`。`ptrRead`、`ptrReadVolatile` 和 `ptrOffset` 接受类型化的只读指针。偏移按原元素大小计算，保留全部限定。`ptrWrite` 和 `ptrWriteVolatile` 写入本层只读元素时报 `readonly_pointer_write`。`volatile` 不提供同步保证。`sizeOf(p)` 返回指针大小。
- **宿主契约。** 签名、泛型实例、导出符号和记录类型摘要区分每一层权限。同一链接名的不同参数或返回限定触发 `conflicting_c_extern`。`--emit=import-header`、`--emit=header` 和 `--emit=decl` 保留声明。已有调用方需要同步更新头文件及原生产物。

只读视图不会复制数据或延长寿命。原持有者仍可更新内容，[像素示例](../examples/readonly-pointer.xts)的同一个视图会依次读到 128 和 255。非空、可用长度、对齐、存储寿命和宿主行为由调用方保证。含托管类的指针元素仍受原有限制。[专项验证](../bootstrap/verify_readonly_pointer.py)

### 原生字符串参数借用

Windows x64 v115 支持在同步 `declare fn` 的必填 `string` 形参前写 `borrow`。

```ts
declare fn readLen(borrow text: string): usize from "read_len";

export fn label(text: string): usize {
  unsafe(() => { return readLen(text); });
}
```

标注由原生实现负责兑现。原生代码只能在调用期间读取这段 UTF-16 数据。长度按码元计算，文本可以包含零码元。返回前必须结束读取，禁止写入、保存地址、安排延迟读取，或通过出参等路径泄露别名。仅在返回类型为 `copy string` 时，原生实现可以返回本次借入的有效视图供 XTS 立即复制。需要缓存时先复制内容。误标可能导致悬空引用。编译器无法检查 C 实现。

`borrow` 按参数生效。未标记的原生参数保持保守处理。可选参数、可空字符串、指针和其他类型不能标记。普通 XTS 实现的参数由编译器分析，不能手工标记。`borrow` 仍可用作标识符，例如 `declare fn read(borrow: string): usize;` 的参数名是 `borrow`，没有借用承诺。

同步包装可以用不可变别名和括号转发。`unsafe` 块只放行简单的直接原生转发，参数可取自变量、字段或字面量。嵌套调用、指针操作、捕获、写入外部对象、跨异步挂起或传给可能保留数据的函数都会限制推导。同一值另有保留用途时继续使用原有存储。合格的短期拼接结果最多内联 64 个 UTF-16 码元，更长的文本可能分配临时存储，随局部作用域释放。

原生调用仍需 `unsafe`。`--explain-alloc` 的 `string-borrow/borrowed` 描述参数传递，`native-call/unknown` 描述原生实现。标注不保证零分配、无副作用或可重入，`--no-alloc` 与 `--no-gc` 的检查保持不变。`Ptr<string>` 输出视图的寿命需单独管理。

`--emit=decl` 为导出的 XTS 实现生成原生声明时，给已证明同步借用的字符串参数写入 `borrow`。声明应与对应的原生产物一起更新。标注不参与重载区分，不改变 C 导出头、链接符号或调用约定。参见[可运行示例](../examples/native-borrow/main.xts)和[跨模块、目标文件回链及分配验收](../bootstrap/verify_native_borrow.py)。

### 原生字符串返回

Windows x64 v121 支持在同步 `declare fn` 的结果位置写 `copy string`。调用仍需 `unsafe`。`copy` 是上下文修饰符，调用表达式的类型是普通 `string`，参数或类型仍可命名为 `copy`。

```xts
declare fn caption(index: i32): copy string from "sample_caption";

fn label(index: i32): string {
  unsafe(() => { return caption(index); });
}
```

```powershell
xtsc run examples/native-return/main.xts --release --link examples/native-return/host.c
```

[示例宿主](../examples/native-return/host.c)连续两次返回同一静态数组。[调用方](../examples/native-return/main.xts)先保存两个结果再依次输出 `Tab 1` 和 `Tab 2`。

- **C ABI。** 函数按值返回 `xts_string`。`data` 指向连续的 UTF-16 码元，`len` 按码元计。保留内嵌零和代理对，无需尾零。零长度规范化为空串，可传空指针。非空且指针为空、未对齐、长度乘法或地址范围溢出时，在调用行触发运行时错误。任意非空指针的有效性、实际容量与线程同步仍由宿主保证。
- **寿命。** 原生调用返回后，XTS 在下一次表达式求值和实参清理前完成复制。宿主缓冲区至少保持可读且不变到复制结束。静态常量、当前线程下次调用前有效的暂存区和本次借入的输入视图均可使用。禁止返回原生栈上的数组或已析构对象的数据。XTS 不会释放、接管或长期保留原地址。每次返回都需单独释放的缓冲区需要宿主适配器管理。
- **存储。** 已证明在本地消费的结果最多内联 64 个 UTF-16 码元，超过时按作用域释放。包装函数可转发调用方的结果槽。返回给长寿命对象、捕获、跨挂起等路径沿用托管存储和既有生命周期限制。没有把原生地址放进协程帧。`--explain-alloc --json` 分开报告 `native-call` 与 `native-string-copy`。即使实测 XTS 堆分配为零，外部实现仍然未知，`--no-alloc` 和 `--no-gc` 继续拒绝这类调用。
- **边界。** `copy` 用在非字符串结果上报 `invalid_native_copy`。未标注的原生 `string` 返回仍报 `unsupported_c_extern`。此规则只扩展同步原生导入，未开放从 XTS 向 C 导出托管字符串、复合类型内嵌字符串返回或原生异步返回。从 `Ptr<string>` 出参迁移时必须同步更新宿主定义和调用方，建议更换链接名以免绑定旧二进制。

[双阶段回归](../bootstrap/verify_native_return.py) · [生命周期与性能](adr/0009-static-ownership-and-string-returns.md#v121-原生结果与局部快照)

### 原生导入头文件

Windows x64 v118 的自举驱动支持从已检查的 `declare fn` 生成 C11 和 C++20 宿主声明。入口可以只有声明，也可以是完整应用。生成时无需提供 `main`、链接库或 C 编译器。

| 命令 | 描述的接口 | 默认输出 |
| --- | --- | --- |
| `--emit=import-header` | XTS 调用的原生函数，由 C/C++ 宿主实现 | `<输入名>.imports.h` |
| `--emit=header` | 导出的 XTS 实现，供 C/C++ 调用 | `<输入名>.h` |
| `--emit=decl` | 导出的 XTS 实现，供其他 XTS 模块链接 | `<输入名>.d.xts` |

从仓库根目录生成[借用示例](../examples/native-borrow/labels.xts)的宿主接口。

```powershell
xtsc examples/native-borrow/main.xts --emit=import-header --import-prefix read_ -o host.imports.h
```

将下面的 C 代码放在头文件同目录的 `host.c`，再执行 `xtsc run examples/native-borrow/main.xts --release --link host.c`。应输出 `48890`。

```c
#include "host.imports.h"
size_t read_len(xts_string text) {
    return text.len;
}
```

- **收集范围由入口的模块图决定。** 按模块和源码顺序收集所有活动声明，包括未调用的私有声明和包内声明。排除编译器内部和标准库模块。构建与生成头文件应使用相同的 `--locked`、`--release` 和 `--feature` 设置。生成头文件只检查导入端 ABI，XTS 包装函数可以返回内部托管类型。
- **按链接名选择宿主接口。** 有 `from` 时使用字符串指定的名字，省略时使用函数名。可选的 `--import-prefix` 接受一个区分大小写的 ASCII 标识符前缀。前缀决定写入的原型及其依赖布局，参与缓存键。它不改变原生链接和整图诊断。没有匹配时生成空接口。
- **同一链接名只输出一次。** 参数的名称取第一处，类型、顺序、数量和返回类型必须一致。任一别名对某个参数标注 `borrow`，宿主原型的对应位置就会显示 `/* borrow */`。调用方仍按各自声明独立分析。冲突时，检查、生成 C 和两种构建方式都报告 `conflicting_c_extern`。诊断指向后一处链接名，JSON 的 `symbol` 与 `previous` 提供符号和前一处位置。
- **宿主使用平台默认的 C 调用约定。** 类型布局与导出头一致。C++ 定义应显式放在 `extern "C"` 中，避免不匹配的定义成为重载。包含前可定义 `XTSC_IMPORT_API` 为 DLL 可见性修饰符，定义 `XTSC_IMPORT_NOEXCEPT` 为 C++ 声明添加 `noexcept`。异常不得穿过 XTS 边界。参数名带 `p_` 前缀。重复包含导入头、与导出头共同包含都支持。
- **字符串采用 UTF-16 视图。** `xts_string` 的字段为 `const uint16_t *data` 与 `size_t len`，长度以 UTF-16 码元计，允许内嵌零，不能依赖结尾的零。遵守[借用规则](#原生字符串参数借用)。`Ptr<string>` 写回的视图需由宿主管理寿命。[`copy string`](#原生字符串返回) 的返回原型标明由 XTS 立即复制的约定。`Ptr<u8>` 固定生成 `uint8_t *`。需要 `const` 或 `void *` 时，按[指针规则](#只读原生指针)显式声明。系统库保留自己的头文件，混合项目可按宿主前缀生成。与 C/C++ 关键字或常见头文件类型冲突的选中名字会报 `reserved_import_name`。

[跨语言回归](../bootstrap/verify_import_header.py) · [Windows 宿主实测](reviews/xmediabar-language/README.md#v118-开发观察)

## 5. npm 兼容

TS 源码适配器已支持顶层函数的定长基本类型重载。调用采用 TypeScript 选定的公开签名，每个具体实现都须通过类型检查，再进入原生生成；不支持的重载形态在原始 TS 位置报告诊断。验收包含跨模块调用、求值次数和输入快照一致性。[适配器语义与边界](../tools/typescript/README.md#顶层函数重载)

启用 `--npm=node` 并声明适配器后，程序在第一次调用时启动指定版本的 Node.js，后续调用复用该进程与模块缓存。项目的包管理器按锁文件安装依赖。适配器在包的实际部署目录运行，由 Node.js 处理 CJS、ESM、条件导出、内置模块与 `.node` 初始化。`.node` 要与宿主 OS、CPU、依赖库和 Node ABI 匹配。Node-API 的 ABI 稳定性适用于其规定的版本范围。 [Node.js 模块解析](https://nodejs.org/api/packages.html) · [Node-API](https://nodejs.org/api/n-api.html)

- 原生代码只调用已声明的适配器方法。可传递布尔值、受限数值、字符串、字节、固定字段记录和结构化错误。声明生成原生签名，双方在跨进程边界校验实际值。
- 首版使用独立于日志的双向 IPC 通道。帧为 4 字节大端长度加 UTF-8 JSON，消息带协议版本和请求 ID，字节用 Base64 表达。初始帧上限为 16 MiB，接收方先检查长度再分配。发送方在编码前校验，接收方在解码后校验。数值限制为有限 binary64，拒绝负零与无法无损表达的值。字符串对未配对 UTF-16 代理项返回校验错误。
- 首版每个进程同一时间处理一个原生调用。Node 可以等待 Promise，原生调用同步等待结果。异常、超时、协议错误和异常退出通过不同的错误类别返回。超时或协议错误时终止当前兼容进程，后续显式调用可以启动新进程。已发出的请求仅由调用方决定是否重试。
- 纯原生、依赖共享 Node 安装以及随应用交付 Node 的场景分别度量部署体积。需要限制第三方代码的系统权限时，由宿主操作系统提供隔离策略。

## 6. 验收

先在 macOS arm64 完成以下三个闭环。安全和 ABI 是发布条件，性能数字是尚未实测的初始目标。

| 闭环 | 发布条件 |
| --- | --- |
| 原生编译 | 同一份跨模块 `Slice<u32>` 内核可编成 CLI 和可供 C 调用的 `.o`。CLI 在没有 Node 的环境运行。用反汇编验证可证明安全的循环已去除逐元素的边界分支。 |
| 原生互操作 | 同一组 C 接口通过 `.a` 静态链接和 `.dylib` 动态加载。覆盖缺库、缺符号、错误架构和释放契约。宿主内联汇编用例校验带输入输出约束的指令及实际结果。 |
| npm 兼容 | CJS、ESM 条件导出和一个真实的 Node-API addon 通过适配器调用。覆盖二进制往返、无效返回值、Promise 拒绝和子进程异常退出。 |

安全验证覆盖越界、溢出、借用逃逸、非法转换与 ABI 前置条件。以原生 `.xts` 用例对照 `-O0` 和 `-O2` 的可观察行为，固定宽度整数与借用规则用各自的边界用例检查。ASan 和 UBSan 用于验证宿主生成代码。增量构建对照同一源码的干净构建，覆盖私有实现、导出布局和被使用的泛型实现变更。TypeScript 迁移恢复后，其转换工具用 Node.js 做差分验收。 [ASan](https://clang.llvm.org/docs/AddressSanitizer.html) · [UBSan](https://clang.llvm.org/docs/UndefinedBehaviorSanitizer.html)

编辑器验收要求 VS Code 扩展把 `.xts` 识别为 XTS，保存时执行类型检查和 lint，按返回的文件、行列和结束位置分别发布错误与警告，并为省略注解的本地变量展示推导类型。客户端优先复用同一工作区的 `xtsc check-server`，同一服务处理 `check` 和 `lint`；编译器不支持协议或握手失败时回退到每次启动单次进程。`check` 配置了非空 `extraArgs` 时也使用单次进程，`lint` 当前不传额外参数并继续使用常驻服务。显式配置的编译器优先。默认使用 PATH 中的 `xtsc`，缺失时依次查找工作区的 release 和 debug 开发构建。文档格式化和“格式化当前文件”命令通过 `xtsc fmt --stdin` 处理当前编辑器缓冲区，从而包含未保存修改。打开旧诊断清空、并发检查和 lint 不覆盖新版本、编译器缺失时给出可见错误。成功和已解析的诊断结果不把完整 JSON 倾倒到输出通道，只显示耗时、计数和传输方式；协议失败才保留完整输出。`check` 期间不得启动 Clang 或生成原生产物。

| 度量 | 初始目标或记录口径 |
| --- | --- |
| 原生运行 | 数值和缓冲区内核耗时 ≤ 同语义 C 的 1.2 倍。对照使用相同目标、浮点和错误语义。 |
| 增量构建 | 固定约 1 万行、50 模块的样本。热缓存下从修改私有函数体到更新可执行文件的 p95 ≤ 300 ms，包含链接。同时记录冷构建、无改动构建和公开布局变更。 |
| 可执行文件 | macOS arm64 最小 CLI 的 strip 后体积 ≤ 128 KiB，记录同条件的 C 对照和所需非系统文件。 |
| 兼容模式 | 记录实际部署总大小、首次调用延迟和热调用吞吐。部署总大小计入所需的 Node 与 npm 依赖。 |

2026-11-25 的当前纵切在 macOS arm64、Homebrew Clang 22.1.6 上测得：`Slice<usize>` 检查求和内核相对同语义 C 的最近两次结果为 0.971x 和 0.963x（每次五次中位、320,000,000 次逐元素加法）；生成对象 1,536 字节，strip 后可执行文件 33,928 字节。反汇编中切片长度检查被提升到循环条件，逐元素边界分支消失，整数溢出检查保留。单文件构建缓存测得九次冷未命中中位 424.6 ms（`p95` 469.5 ms）、九次无缓存 205.4 ms（`p95` 232.0 ms）、二十一次热命中 39.9 ms（`p95` 49.7 ms），命中路径约为冷未命中的 10.6x；预检和完整输入检查使单文件冷缓存填充比无缓存构建多约 219 ms。该结果只证明当前内核和工具链，原生交错、npm 兼容、1 万行增量构建和裸机闭环仍未验收。

裸机实验的首个闭环是同一份无分配泛型代码在宿主与 QEMU RISC-V `virt` 中运行，验证启动、UART MMIO 和实际目标指令。实验轨道独立安排验收。 [Clang 裸机构建](https://clang.llvm.org/docs/UsersManual.html#freestanding-builds) · [QEMU RISC-V virt](https://www.qemu.org/docs/master/system/riscv/virt.html)

## 7. 自举与构建速度

自举是最终产品约束。分别记录 Rust seed 的源码构建时间、发布后的原生 `xtsc` 启动和项目构建时间，以及 XTS 编译器的自建时间。

引导链固定为：

```text
pinned xtsc Rust seed
  → compile compiler/*.xts → xts-stage1
  → stage1 compile compiler/*.xts → xts-stage2
  → stage2 compile compiler/*.xts → xts-stage3
  → compare stage2/stage3 behavior and deterministic outputs
```

阶段退出条件：

- M0：固定 seed 版本和 SHA-256，保存可重建的 bootstrap 语料、诊断 golden files 和回退命令。
- M1：XTS 能表达编译器自身所需的动态字符串、可增长数组、记录、枚举、映射、错误传播、文件 I/O、进程管道、模块和包。
- M2：XTS 版 lexer、parser、loader 和类型检查器通过现有 CLI/诊断 golden 语料。
- M3：XTS 版生成当前 C11 后端或等价的直接目标后端，Clang 仍可作为宿主链接工具。
- M4：stage2 和 stage3 自编成功，源码位置、诊断、产物语义和确定性检查一致。
- M5：常规发布构建执行 XTS 编译器。Rust seed 仅在 bootstrap、CI 和恢复到最后一个可信版本时使用。

编译器和标准库源码必须保持可从固定种子和上一版 XTS 引导。新增的用户语法由两条引导链生成的 XTS 编译器直接验收。原生引用类是首个仅在 XTS 前端实现的用户特性。源码开始使用超出种子能力的语法前，需要完成种子升级。自举验收单独记录自建 p50/p95、冷启动、10k/100k 行编译和增量构建。

2026-11-26 的首个实现闭环包含固定 seed、离线重建、诊断/C golden、21 样本基准脚本，以及可独立运行的 `compiler/lexer.xts`。词法器使用 `compiler/buffer.xts` 中的可增长字节缓冲区和 `compiler/platform.xts` 的 libc 声明。M1 按词法器、parser、checker 与 driver 的实际需求逐项补齐，完整 M1 退出条件仍由自举 ADR 约束。运行与验收命令见 `bootstrap/README.md`。

`compiler/parser.xts` 复用 XTS lexer，按源码位置输出表达式和单文件 JSON AST。`--module` 支持命名导入、命名空间导入、记录与判别联合类型声明、嵌套类型实参、函数定义、原生声明、`if`、整数、字符串与判别联合 `switch`、`while`、经典 `for` 和循环控制。字段节点输出布尔 `readonly` 标志，记录、判别联合变体、interface 使用同一字段表示。`compiler/loader.xts` 复用同一 parser 跟踪 import，输出各模块 AST 和有向依赖边。规范化路径相同的模块只解析一次。出现循环依赖时，loader 在关闭环的 import 处报告完整环路。

`compiler/binder.xts` 建立模块符号表，解析导入和类型名称，检查内建类型实参，并为直接调用和命名空间调用保留可见的重载候选。`compiler/typecheck.xts` 消费绑定结果，支持局部类型推导、调用参数匹配、重载选定、判别联合收窄、穷尽检查、整数和字符串常量分派和自举所用的指针、宿主参数与 `sizeOf` 内建函数。XTS 检查器已通过自身源码与导入依赖的检查，所有编译器入口的推导提示与 Rust seed 一致。全量语义对齐继续按 ADR 验收。

`compiler/codegen.xts` 复用自举前端的类型标注与调用绑定，生成可用 Clang 链接的 C11。当前支持标量、固定数组、只读和可写切片、记录与判别联合、整数与字符串分派、穷尽 switch、UTF-16 字符串及其拼接和插值、原始指针、限定的 `asm` 空模板与 `nop`、跨模块函数和控制流。整数算术按运算符调用带溢出和除零检查的原生辅助函数。macOS arm64 上，独立入口 `xts-emit-c` 可两次生成自身的 C，stage2 与 stage3 的 C 和可执行文件逐字节一致。

`compiler/driver.xts` 把模块加载、类型检查、C 输出与 Clang 调用接入同一个原生命令。它支持可执行文件、目标文件、动态库、C 源码和头文件、`.d.xts` 声明、`run` 和检查 JSON。`compiler/c_abi.xts` 统一生成 C 导出符号和 ABI 声明。可执行文件或库的原生导出包含受支持的标量、记录、指针、只读切片和 `string` 参数，入口检查切片和字符串布局。macOS arm64 上，XTS 驱动直接完成 stage2 和 stage3 自编，两代生成的 C、可执行文件、自检 JSON 与 ABI 测试语料的原生库及声明一致。XTS 驱动的编辑器协议、构建缓存和交付流程继续按 ADR 验收。

`bootstrap/self_host.py` 可以从固定的 `seed-v3-switch` 生成并验证 stage2/stage3，也可以用已有构建包中的 stage2 重建。两条路径生成的 stage2/stage3 C、头文件、可执行文件和规范化诊断一致。stage1 可执行文件受 scratch 绝对路径和 Mach-O UUID 影响，尚不作为跨目录逐字节复现项。XTS 的诊断、类型提示和命名空间成员补全已通过 VS Code 扩展的协议测试。全量 Rust seed 差分和发布切换继续按 ADR 验收。

