# 锁定版本的上游包对照

从仓库根目录运行，指定已有的包目录，其中需要包含 `rxjs@7.8.1` 和 `balanced-match@4.0.4`。可用 `--compiler <xtsc>` 选择自举编译器。

```sh
node examples/typescript-compatibility/packages/verify.cjs --node-modules /path/to/node_modules
```

| 样本 | 实际测量的入口 | 预期 |
| --- | --- | --- |
| RxJS 7.8.1 | 从已安装包逐字复制 `src/internal/util/identity.ts`，分别传入数值和字符串。 | Node 和原生程序均输出两行 `42`、`XTS`。测量范围为这个内部函数。 |
| balanced-match 4.0.4 | TS 消费者通过公共包名调用 CommonJS 导出的 `balanced`。 | Node 输出 `true`。当前 `ts2xts` 报 `unsupported_import`；将来支持时需要输出相同的值。 |

脚本核对两个包的版本及测量文件的 SHA-256，在临时目录运行。输出逐项标明 Node 结果及原生状态。缺包、版本或文件摘要不符、其他诊断、崩溃和输出差异都会使验证失败。
