# TypeScript → XTS

`ts2xts` 使用 TypeScript 6.0.3 的 AST、符号和类型检查器，把支持的 `.ts` 子集转换为 `.xts`，再交给现有 XTS 编译器构建和运行。转换器使用 Node.js。生成的原生程序使用 XTS 运行库。

## 全局安装

验收后运行安装器，将工具和锁定的 TypeScript 依赖复制到版本目录，并建立 `~/.local/bin/ts2xts`。该目录需要在 PATH 中，`xtsc` 同样通过已安装的全局命令发现。安装需要 Node.js、Python 3 和本机已有的 TypeScript 6.0.3。当前安装器在 POSIX 平台使用 `flock` 串行发布。

```sh
node tools/typescript/install.cjs
xtsc run --source=ts examples/typescript-compatibility/convert/hello.ts
```

默认安装到 `~/.local/share/ts2xts/versions/`，`current` 指向当前版本。`--source` 可指定已验收的工具源码目录，`--prefix` 和 `--bin-dir` 可指定安装根目录与命令目录。重复安装复用相同摘要的版本并恢复 CLI 执行权限。在跨进程锁内准备命令链接，最后原子提交 `current`。失败或超时终止时恢复准备阶段的命令链接，已完成提交的重试按磁盘状态判定成功。

## 使用

从仓库根目录运行。工具会查找本目录安装的 TypeScript，或 PATH 中 `tsc` 所属的 TypeScript 6.0.3。也可用 `XTS_TYPESCRIPT_PATH` 指定该模块。首次安装依赖可执行 `npm install --prefix tools/typescript`。

```sh
xtsc run --source=ts examples/typescript-compatibility/convert/hello.ts --release
xtsc --source=ts examples/typescript-compatibility/convert/hello.ts -o /tmp/hello
xtsc --source=ts examples/typescript-compatibility/convert/hello.ts --check --json
```

`--source=ts` 显式选择 PATH 中的 `ts2xts`。适配器用发起命令的同一份 `xtsc` 编译生成的 XTS。可用 `--project/-p` 选择项目，用 `--out-dir` 保留中间文件。未指定输出时，构建产物默认放在原始 `.ts` 入口旁。TypeScript 文件执行顶层语句，若以 `function main()` 定义入口，需要显式调用 `main()`。

```sh
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/hello.ts \
  --compiler target/self-host/work-1-v33-source-fn-candidate/stage2/xtsc
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/main.ts \
  --compiler target/self-host/work-1-v33-source-fn-candidate/stage2/xtsc --release
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/generics.ts \
  --compiler target/self-host/work-1-v33-source-fn-candidate/stage2/xtsc
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/closures.ts
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/arrays.ts
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/classes.ts
node tools/typescript/cli.cjs run --project examples/typescript-compatibility/convert/project
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/module-state/main.ts
node tools/typescript/cli.cjs convert examples/typescript-compatibility/convert/main.ts \
  --out-dir target/typescript-main
```

前两条命令分别输出 `Hello, XTS!` 和两行 `answer=42`、`remainder -2`。

泛型示例输出三行 `record=42`、`XTS` 和 `true`，同时覆盖默认函数、重命名导入、再导出和命名空间类型。

闭包示例输出 `counter=41,42`、`callback=42`、`iteration=0`，覆盖返回后的共享变量、函数参数和循环捕获。

数组示例输出 `mapped=40,42,44`、`holes=40,,44`、`missing=true`、`total=63` 和 `XTS | 数组`。

项目示例读取 JSONC 配置、继承基础配置并通过 `#lib/*` 别名加载依赖，输出 `project=42`。

模块状态示例依次输出 `state initialized`、`before=40, initial=40, snapshot=40` 和 `after=42, namespace=42, snapshot=40`。两个导入路径共享同一个模块状态，默认表达式导出保存初始化时的值。

`convert` 打印生成入口的绝对路径。`--out-dir` 使用一个尚不存在的目录，生成 `.xts` 和 `ts2xts.json` 源码清单。生成的原生函数使用 `fn`。`run` 和 `build` 默认在临时目录转换，命令结束后清理。加 `--out-dir` 可保留转换结果以便检查原生诊断。

数组、普通类和动态返回值会生成 `array-runtime.c`。清单的 `links` 记录它，`run` 自动传给原生编译器。手动编译保留的产物时使用同一链接输入。

```sh
node tools/typescript/cli.cjs convert examples/typescript-compatibility/convert/arrays.ts \
  --out-dir target/typescript-arrays
target/self-host/work-1-v33-source-fn-candidate/stage2/xtsc run target/typescript-arrays/arrays.xts \
  --link target/typescript-arrays/array-runtime.c
```

`--compiler` 指定 `xtsc`。省略时依次使用 `XTSC`、本工具 `package.json` 的 `xtsCompiler` 指定的已验收自举包、仓库里较新的 `target/release/xtsc` 或 `target/debug/xtsc`，以及 PATH 中的 `xtsc`。当前默认自举包为 `work-1-v33-source-fn-candidate`。`run` 继承工作目录、环境和标准流，透传 `--` 后的参数和编译器退出码。

## 转换行为

- 自动读取入口上级最近的 `tsconfig.json`，也可用 `--project/-p` 指定配置文件或目录。TypeScript Compiler API 解析 JSONC、`extends`、`files/include/exclude`、`paths/baseUrl/rootDirs` 和环境声明。缺省开启 strict，配置中的检查选项参与 TypeScript 检查。原生类型和语法约束继续由 XTS 校验。
- 支持默认、具名、重命名、命名空间导入及 `import type`，支持 `export { ... }`、`export *`、`export * as namespace` 和类型再导出。相对路径可省略后缀，也可使用 `.ts` 或 `.js`。项目别名通过 TypeScript 的模块解析器解析为实现源文件，所有依赖边参与循环检查。
- 按 TypeScript 符号解析模块引用，为模块级函数和类型生成唯一名称，将模块图合并为单个 `.xts` 入口。模块导出参与静态绑定，生成函数采用 XTS 内部可见性。
- 每个运行时模块有一次性初始化函数。ESM 在模块顶层语句前初始化依赖，CommonJS 在 TypeScript 发射的 require 位置初始化依赖。类型导入和被 TypeScript 擦除的未使用导入保留检查边，显式副作用导入执行初始化。`verbatimModuleSyntax` 保留相应运行时导入。
- 导出的 `const/let`、命名空间成员和再导出使用共享 cell，保留实时绑定。`export default expression` 保存快照，`export { value as default }` 保留实时绑定。CommonJS 的每条值导入有独立就绪状态，在导入位置前读取或调用会以 ReferenceError 退出，调用保护先于实参求值。`noCheck` 下仍拒绝向导入绑定赋值及使用被擦除的类型导入值。
- 对象简写属性按其实际值绑定检查导入，类型导入同样适用。跨实现文件的脚本全局变量和函数需要显式导出、导入，缺少运行时绑定时返回 `unsupported_global`。
- NodeNext 中 ESM 导入 CommonJS 的具名与 namespace 成员使用合成命名空间快照，在该命名空间首次初始化时复制绑定。数组等共享值的内容继续共享，CommonJS 之后重新赋值导出变量不会更新该快照。ESM 对 CommonJS 的默认导入需要 `module.exports` 对象表示，当前使用时返回 `unsupported_import`。
- 星号再导出按运行时绑定来源检查冲突。不同 CommonJS 模块的合成绑定各自独立，namespace 声明按所属模块和声明位置建立绑定，具名转发继承目标绑定。显式再导出可覆盖同名星号导出。具名导入冲突导出时返回 `ambiguous_export`。对冲突 namespace 成员的读取同样返回该诊断，其缺失值读取语义继续推进。
- 为普通函数补齐推导出的返回类型，为局部绑定补齐基本类型或项目内命名记录/interface 类型。
- 泛型函数按显式类型参数或 TypeScript 的调用推导生成具体类型实例。支持基本类型和项目内命名记录/interface，包括约束、默认类型参数、嵌套调用和递归。相同原生类型的字面量复用实例，运行时未使用且无法确定的类型参数可被擦除。生成的 `.xts` 使用具体类型函数。
- 支持箭头函数、函数表达式、嵌套函数声明和函数类型。闭包可返回、传递、存入记录字段和赋给函数绑定。上下文类型可推导箭头参数，嵌套声明保留提升和递归，泛型函数内的闭包保留具体类型。
- 捕获绑定使用共享 cell，赋值后由已有闭包读取新值。`for (let ...)` 在初始化、更新和 `continue` 路径创建对应的迭代环境。函数别名保留 identity，重新创建的闭包有独立 identity。回调的命名记录参数与返回值支持结构投影。
- 支持基本类型、函数和嵌套数组的 `T[]`、`Array<T>`、只读数组及 `new Array<T>(length)`。数组别名共享元素和长度，保留空洞、显式 `undefined`、稀疏索引、删除和缩短后再延长的行为。数字索引和字面量属性键可读写。
- 支持 `map`、`filter`、`forEach`、`reduce`、`push`、`pop`、`join`、`toString` 和数组 `for-of`。回调方法固定入口长度，并读取当前元素。`for-of` 读取实时长度并逐次捕获绑定。泛型数组参数与回调结果按具体类型生成实例。
- 越界值跨函数传递后保留 `undefined`。数值运算、字符串连接、`typeof`、逻辑操作数和回调返回值保留运行时状态。TypeScript 的 `void` 函数值允许实际返回基本类型、数组或函数，适配器保留实际返回值，宽松与严格相等按运行语义分别执行。
- 原生 `main(): void` 调用入口模块的初始化函数。TypeScript 中的 `main` 函数随模块符号改名，其调用保持原有语义。需要运行它时，在 `.ts` 中写 `main()`。
- 支持基本类型、记录、纯字段 interface、判别联合、字符串拼接、模板插值、分支和循环。记录和 interface 字段的 TypeScript `readonly` 修饰符保留到生成的 `.xts`。`number` 的独立自增/自减和数值复合赋值转换为普通赋值。
- 将基本类型的 `console.log` 转为 `std.println`，多参数之间加空格，并保留数值负零的输出。
- 支持数值 `%`、`Math.abs/sqrt/floor/ceil/trunc/min/max`。`min/max` 使用生成的比较函数处理 NaN、正负零和空参数。
- 不支持的语法或语义返回原 `.ts` 路径、行列和诊断代码，转换失败时不发布部分输出。

### 顶层函数重载

`ts2xts run examples/typescript-compatibility/convert/overloads.ts` 演示多条 TS 签名共用一份实现。转换器根据 TypeScript 选中的公开签名为实现体生成具体类型版本。实参求值、实现体中的副作用以及模块绑定沿用原调用的顺序。重载参数支持固定个数的 `number`、`string`、`boolean`，结果另支持 `void`。实现签名可以使用这些基本类型的联合。两次分析共享输入快照，生成清单记录原始源码摘要。

当前支持静态直接调用，包括经具名、重命名和命名空间导入调用。实现体必须在每个公开签名下都能通过具体类型检查。包含 `typeof` 分支的合法 TS 实现若在特化后出现不兼容返回或 `never` 成员访问，会在原源码位置报告诊断。重载函数作为值传递、嵌套重载、泛型重载、可选和剩余参数留待后续。

## 当前边界

普通函数参数需要显式类型，每条 `const`/`let` 声明使用一个具名绑定。`const` 需要初始化，显式注解的 `let` 可在声明执行后保留 `undefined`。模块绑定可被普通函数和闭包捕获。默认导出支持具名/匿名函数声明及可原生表示的表达式。类型依赖同样禁止循环，动态 import 和 CommonJS 的 `require`、`module.exports` 源码形式待实现。

记录可按值转换。普通对象字面量的共享字段写入、身份比较和特殊 `__proto__` 初始化会报错。用户泛型容器/类型声明、`async/await`、可选链、`null` 和字符串顺序比较待实现。适配层的 `interface` 支持必填字段。接口继承、方法和声明合并待实现。捕获绑定、类字段和数组元素支持有结果的赋值与数值自增，其他绑定的这类表达式目前要求结果被丢弃。直接原生数值路径仍要求布尔条件，使用兼容值的路径支持相同类型的逻辑操作数与基本类型 truthiness。

### 普通类

[普通类示例](../../examples/typescript-compatibility/convert/classes.ts) 输出 `42 41` 和 `true false`。`new` 分配一个有独立身份的实例，随后按声明顺序初始化字段，再执行显式构造器。直接调用实例方法时，接收者在参数之前求值。别名、函数参数、返回值和捕获可共享实例，`===` 和 `!==` 比较实例身份。类绑定在源模块执行到声明时就绪。

当前支持顶层具名类、无参数默认构造、固定参数显式构造和直接 `this` 方法。类字段和签名使用非空类型，实例字段可用 `number`、`string` 或 `boolean`，构造期间读取尚未赋值的字段可得到 `undefined`。继承、参数属性、静态或私有成员、方法值、闭包对 `this` 的捕获、类与结构接口间的赋值及类实例数组待实现。实例使用入口级分配区，正常退出时统一释放。长时间运行的程序会保留循环中创建的实例直到入口结束。原生 `.xts` 的 `class` 语法待实现。

数组暂不支持记录对象元素、静态混合类型元素、递归声明的数组类型、数组方法的 `thisArg`、动态字符串索引和 `var` 循环绑定。函数数组可存取及调用，函数源码字符串化待实现。动态 `void` 返回值暂不包含命名记录对象。

闭包暂不支持 `this`、`arguments`、async/generator、默认/可选/rest 参数、具多态签名的函数值和匿名记录返回。函数的 `name`、`length`、源码反射和 `call/apply/bind` 待实现。字符串中的孤立 UTF-16 surrogate 返回 `unsupported_string`。未初始化捕获的读写退出 1，JavaScript 异常对象和调用栈待接入。

数组路径的无效长度、空数组无初值归约、缺失回调以及尚未实现的动态函数文本转换会在 stderr 报告错误并退出 1。

`console.log` 的对象格式化和多参数 `%` 格式字符串待实现。其它 JavaScript 全局 API、npm 兼容运行时、TSX 和多项目构建待接入。声明文件参与配置的环境类型检查，只有声明的导入模块仍需要对应可转换实现。原生检查或代码生成报错时，诊断位置指向生成的 `.xts`。

## 项目配置

```sh
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/project/src/main.ts
node tools/typescript/cli.cjs run --project examples/typescript-compatibility/convert/project/tsconfig.json
node tools/typescript/cli.cjs convert --project examples/typescript-compatibility/convert/project \
  --out-dir target/typescript-project
```

显式 `.ts` 入口始终进入检查，即使它位于 `include` 之外。配置中选出的根文件一起接受 TypeScript 检查，原生输出来自入口的静态导入图。`exclude` 控制配置的根文件选择，导入的依赖仍会被加载。省略入口时，配置需要选出唯一的 `.ts` 实现文件，多文件项目需显式给出运行入口。

`extends` 和路径映射使用 TypeScript 的相对路径规则。配置文件和被读取的继承配置摘要记录到 `ts2xts.json` 的 `project` 字段。每次转换重新读取配置，JSONC 语法和选项错误报告原配置文件位置。未启用 JavaScript 发射，`outDir` 不决定 `.xts` 输出，转换产物由 `--out-dir` 指定。

NodeNext 条件模块按 TypeScript 的使用位置选择 `import` 或 `require` 分支。同一实现通过符号链接导入时，源文件和声明符号按真实路径统一。即使设置 `noCheck`，原生转换仍检查 `const` 及具名函数表达式自身名称的写入。发生写入的普通参数使用可写局部绑定，捕获参数继续使用共享 cell。

`references` 的多项目构建尚未实现，当前会给出 `unsupported_project_references`。可指定具体实现项目。可转换的模块仍需 `.ts` 实现，配置中的 `types` 与声明文件提供环境类型。TypeScript 6.0.3 的选项校验继续适用，例如旧 `baseUrl` 选项需要配置相应的 `ignoreDeprecations`。

## 闭包运行时

基础闭包描述符包含代码编号、环境指针和 identity，在 macOS arm64 上占 24 字节。兼容值路径附带定义标记时占 32 字节。调用通过静态生成的分派函数进入提升后的函数体。环境保存共享捕获 cell 的指针。编译器生成的指针操作位于 `unsafe` 内，输入 TypeScript 按项目选项检查。

每次程序入口有独立分配区，捕获和环境在函数返回后继续存活，正常结束时统一释放。当前没有按可达性回收，长时间循环创建闭包的内存会持续保留至入口结束。异常退出由进程回收资源，长期运行与跨线程闭包的资源管理仍需后续实现。

## 数组与兼容值

数组描述符引用共享状态，元素按 32 个槽位分页，页表使用可增长的哈希桶。存在位图区分空洞和已存入的 `undefined`，数值非整数属性单独保存。稀疏大索引只分配实际写入的页，长度覆盖 JavaScript 的 `0..4294967295`。

使用数组、`undefined` 或消费 `void` 实际返回值时，基本类型附带定义状态。动态返回值使用标签联合，函数值与数组保留 identity。普通原生数值文件继续使用直接的 binary64。

`join` 使用堆上的显式栈遍历数组图，按块收集片段并一次拷贝到入口分配区。当前路径中的数组再次出现时贡献空文本，支持自循环、双向循环和重复 DAG 分支。遍历 frame、片段块和临时指针数组在本次连接中释放，结果缓冲区保留到入口结束。10,000 层数组的重复连接已通过原生运行和 ASan/UBSan。C 辅助文件负责 UTF-16 比较、拷贝、错误输出和经过 ES 数值文法校验的字符串转数值。数组页、旧页表、结果缓冲区和闭包环境均在入口正常结束时回收，长期运行的可达性回收仍待实现。

## 验收

```sh
node --test tools/typescript/test/*.test.cjs
```

`XTSC_TS_TEST_COMPILER` 可指定被测编译器，默认使用 `package.json` 所选包的 stage2。测试通过 TypeScript 编译后由 Node 执行，与转换后的原生 stdout 逐字对照。覆盖原有 15 项探针中的 12 项、明确拒绝的 3 项，以及项目配置、模块图、泛型、闭包、数组、TDZ、迭代环境、结构回调、Unicode、错误路径和源码保护。内存用例使用 Clang 的 ASan、UBSan 和分配计数，`XTSC_TS_TEST_CC` 可指定 Clang。原始兼容探针仍可用[原始对照脚本](../../examples/typescript-compatibility/verify.py)复测。
