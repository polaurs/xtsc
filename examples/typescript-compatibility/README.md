# TypeScript 兼容性示例

## 自动转换和运行

新增 [TS→XTS 工具](../../tools/typescript/README.md)。可直接运行普通 `.ts` 文件，或保留生成的 `.xts`。

```sh
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/hello.ts \
  --compiler target/self-host/work-4-final-v9-candidate/stage2/xtsc
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/main.ts \
  --compiler target/self-host/work-4-final-v9-candidate/stage2/xtsc
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/generics.ts \
  --compiler target/self-host/work-4-final-v9-candidate/stage2/xtsc
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/closures.ts
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/arrays.ts
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/classes.ts
node tools/typescript/cli.cjs run --project examples/typescript-compatibility/convert/project
node tools/typescript/cli.cjs run examples/typescript-compatibility/convert/module-state/main.ts
node --test tools/typescript/test/*.test.cjs
```

[hello.ts](convert/hello.ts) 演示函数返回类型推导和 `console.log`，[main.ts](convert/main.ts) 与 [math.ts](convert/math.ts) 演示相对 `.js` 导入、循环、自增、复合赋值、模板和数学操作。输出分别为 `Hello, XTS!` 和两行 `answer=42`、`remainder -2`。

[generics.ts](convert/generics.ts) 通过[再导出模块](convert/modules/index.ts)调用[默认泛型函数](convert/modules/generic.ts)，使用重命名导入和命名空间类型。输出三行 `record=42`、`XTS`、`true`。

[closures.ts](convert/closures.ts) 展示返回后的可写捕获、函数参数和 `for (let ...)` 的迭代捕获，输出 `counter=41,42`、`callback=42`、`iteration=0`。

[arrays.ts](convert/arrays.ts) 展示共享数组、`map`、`reduce`、删除空洞与 `join`，输出 `mapped=40,42,44`、`holes=40,,44`、`missing=true`、`total=63` 和 `XTS | 数组`。数组生成物附带 C 辅助文件，`run` 自动链接它。

[classes.ts](convert/classes.ts) 构造两个 `Counter`，让其中一个经函数返回后仍被两个变量共享。示例输出 `42 41` 和 `true false`。

[项目配置示例](convert/project/tsconfig.json) 继承[基础配置](convert/project/tsconfig.base.json)，通过 `#lib/*` 路径别名加载[实现模块](convert/project/src/lib/math.ts)。显式 `--project` 和入口上级配置自动发现两条路径均输出 `project=42`。

[模块状态示例](convert/module-state/main.ts) 通过[再导出入口](convert/module-state/index.ts)和命名空间导入访问[同一个模块](convert/module-state/state.ts)。初始化只执行一次，`count` 更新为 42 后两个导入路径都读取新值，默认导出快照保持 40。

转换后的原有探针覆盖数值循环、相对导入、判别联合、记录与模板、纯字段接口、`Math.max`、类型导入、默认导出、泛型函数、闭包、数组 `map`、顶层函数重载和普通类，共 13/15 项。测试为导出函数生成 TypeScript 调用入口，并逐字比较 Node 与原生运行 stdout。剩余的 async/await 和 JS 实现包探针返回明确诊断。该比例对应本目录的固定语料。

模块图通过符号重命名合并为一个 `.xts` 入口。ESM 按依赖顺序初始化，CommonJS 在 require 位置初始化，共享依赖只执行一次。导出变量保留实时绑定，默认表达式导出保存快照。普通类支持共享字段修改和身份比较，对象字面量的这两种操作仍会在转换时报错。具体边界见工具说明。

闭包使用入口级分配区，正常结束后统一释放。当前长期创建的闭包会保留内存至入口结束，未初始化捕获读写以退出 1 结束程序。

[重载示例](convert/overloads.ts) 在实现体内更新共享计数，数字和字符串各调用一次，输出 `argument`、`42`、`XTS`、`2`。另有[锁定版本的上游包对照](packages/README.md)，覆盖 RxJS 内部 TS 源文件和 balanced-match 的公共 CommonJS 入口。

## 原始源码对照

这里保存了 15 个普通 TypeScript 用例。它们都通过 `tsc --strict`。下面保留直接复制相同字节为 `.xts` 的原始对照，其中 4 个通过检查，11 个返回下表所列诊断。

| 用例 | XTS 当前结果 |
| --- | --- |
| [数值循环与 `number` 自增](cases/numerics-and-control.ts) | `invalid_assignment` |
| [相对模块的具名导入](cases/relative-named-import.ts) | 通过 |
| [判别联合收窄](cases/tagged-union.ts) | 通过 |
| [记录和模板字符串](cases/record-and-template.ts) | 通过 |
| [纯字段接口](cases/fields-only-interface.ts) | 通过 |
| [泛型函数](cases/generic-function.ts) | `parse_error` |
| [捕获外部变量的闭包](cases/closure.ts) | `parse_error` |
| [动态数组和 `.map()`](cases/standard-array-map.ts) | `parse_error` |
| [普通类](cases/ordinary-class.ts) | `parse_error` |
| [TypeScript 风格的重载签名](cases/typescript-overloads.ts) | `parse_error` |
| [`async/await`](cases/async-await.ts) | `parse_error` |
| [JavaScript 全局 `Math`](cases/js-global-math.ts) | `unknown_value` |
| [默认导出](cases/default-export.ts) | `parse_error` |
| [仅类型导入](cases/type-only-import.ts) | `parse_error` |
| [带 `.d.ts` 和 `exports` 的包](cases/package-with-declaration.ts) | `unknown_package` |

## 运行行为

| 用例 | TypeScript 编译后由 Node 运行 | XTS 原生库执行 |
| --- | ---: | ---: |
| [使用普通赋值更新计数器的数值循环](runtime/numeric-loop.ts) | `42` | `42` |
| [相对模块调用](cases/relative-named-import.ts) | `42` | `42` |
| [赋值后修改记录字段](runtime/record-aliasing.ts) | `42` | `1` |

最后一例执行 `b = a`、修改 `b.x`，然后读取 `a.x`。JavaScript 对象共享引用，XTS 记录赋值复制字段。

## 复测

在 macOS arm64 上，从仓库根目录运行。准备好自举版 `xtsc`、`tsc`、Node.js、Clang 和 Python 3。

```sh
python3 examples/typescript-compatibility/verify.py \
  --compiler target/self-host/work-4-final-v9-candidate/stage2/xtsc
```

脚本在临时目录复制 `.ts` 和 `.xts`，分别验证检查结果、诊断代码和运行结果。[包夹具](fixtures/xts-compat-fixture/package.json)也会复制到临时项目，由 TypeScript 和 Node 按包名加载。整套复测使用本地文件，无需从 npm 下载依赖。
