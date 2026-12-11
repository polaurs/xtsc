# work-13 判别联合穷尽 switch

**状态** 已完成 · 2026-11-30

## 目标

为字符串标签判别联合增加穷尽 `switch`。首版只接受不可变联合局部或参数的判别字段，case 标签为字符串字面量，每个 case 使用独立块并自动退出。无 `default` 时必须覆盖全部变体；`default` 可选、最多一个且必须最后。

## 涉及文件

- `compiler/parser.xts`：switch 与 switch_case AST、语法、JSON。
- `compiler/typecheck.xts`：selector 校验、标签覆盖、重复与未知标签、分支收窄、穷尽退出。
- `compiler/binder.xts`、`compiler/construction.xts`：分支遍历和构造器字段初始化合并。
- `compiler/codegen.xts`：selector 单次求值和标签整数分派。
- `src/`：Rust 参考编译器的同语义解析、检查和 C 生成。
- `bootstrap/verify_switch.py`：跨 Rust seed、stage2、stage3 的端到端验收。
- `docs/spec.md`、`docs/status.md`、`README.md`：语法与当前边界。

## 语法

```ts
switch (value.kind) {
  case "ok": {
    return value.result;
  }
  case "error": {
    return 0;
  }
}
```

case 不 fallthrough，也不使用 switch 自己的 `break`。分支内的 `return` 和嵌套循环保持原有语义。

## 稳定诊断

- `79 invalid_switch_selector`
- `80 invalid_switch_case`
- `81 duplicate_switch_case`
- `82 non_exhaustive_switch`
- `83 unreachable_switch_default`
- `84 invalid_switch_default`
- 未知标签复用 `28 unknown_union_tag`

## 验收

1. 两套编译器解析和检查全覆盖、部分覆盖加 default、payload 收窄、guaranteed exit、嵌套 switch、跨模块和 Unicode 标签。
2. 负例检查非联合/可变 selector、非字符串标签、未知/重复标签、缺失变体、不可达或非法 default。
3. 正例在 Rust reference、stage2 和 stage3 上原生运行，stdout 与退出码一致。
4. stage2 和 stage3 生成的 C 一致，parser、binder、typecheck、codegen 和完整候选门禁不下降。
5. 至少把编译器自身的一处 `kind` 分派迁移到新语法。

## 实现结果

Rust 参考编译器和 XTS 编译器均实现严格块语法、不可变 selector 校验、覆盖检查、payload 收窄与退出传播。跨模块检查使用当前 switch 模块的 AST 读取 case 标签，再用联合定义模块的 AST 解析变体和判别字段，避免模块间节点下标串用。selector 在完整成员访问前先验证形状，因此非判别字段稳定报告 `invalid_switch_selector`，不会先触发普通联合字段访问错误。

`compiler/construction.xts` 的语句构造初始化分派已改为 switch，证明该语法进入编译器实际使用路径。旧的 `seed-v2-selfhost` 无法解析这份源码，因此新增固定 `seed-v3-switch`。该 seed 的二进制 SHA-256 为 `f82bfdccbbd5b0cf3a7d0d5abe7243cb8e76986cc3e8d82bbf26ec8e7f7c07ae`，从锁定源码归档重建后摘要一致。

## 验收结果

- `verify_switch.py` 每代通过 8 个正例和 10 个负例。stage2/stage3 合计 16 个正例、20 个负例和 36 项编译器检查；stdout、退出码、诊断码 28/79–84 和坐标均与 Rust reference 一致。
- parser 通过 88 项，包含 19 个 compiler 模块。`verify_candidate.py` 的 22 项完整门禁全部通过，报告 SHA-256 为 `56302353f213b58918f90c7bccab8574227381ffe3cf6465f6d999a5e1aeb52a`。
- `work-13-switch-candidate` 与 `work-13-switch-recovery` 的 `sourceTreeSha256` 均为 `d1fca4aa49401d5f376ddfddd2d9325abb33f1424930141f386a58efd3bd2897`，stage2/stage3 均为 `0a69bac1e1255c823488bf13ef0ce99f3d8d8dc46c863fafda7144514fbb20cb`。
- Rust 门禁通过 37 项库测试、68 项 CLI、15 项 records 和 6 项 unsafe 测试。`cargo fmt --check`、`cargo test`、`cargo clippy --all-targets -- -D warnings` 全绿。
- 冻结候选套件中的 VS Code 协议和扩展测试为 22/22。后续加入独立 switch 专项测试后，当前扩展套件为 25/25；语法着色与 snippet 已覆盖 switch/case/default。

## 当前边界

- selector 只接受不可变联合局部或参数直接读取判别字段。嵌套字段需要先绑定到 `const`。
- 裸 `break` 和 `continue` 不能以 switch 作为目标，即使 switch 位于外层循环中。case 内嵌套循环保持原有循环控制语义。
- case 标签只使用字符串字面量，不支持运行时值或范围模式。

## selector 形状预检补充

独立复核发现 `switch (value.inner.kind)` 和 `switch (value.missing.kind)` 会先返回底层 `union_narrowing` 或 `invalid_member`，与 Rust reference 约定的 `invalid_switch_selector` 不一致。`compiler/typecheck.xts` 的 selector 校验现先要求成员访问的 base 是标识符，再解析和检查该局部值，因此所有非直接局部判别字段的选择器统一报告 79，且范围覆盖完整 selector。

`bootstrap/verify_switch.py` 新增 `selector_nested_field` 与 `selector_missing_member` 两个负例。修复后 stage1 对 Rust reference 通过 8 个正例和 12 个负例，共 20 项逐例对照。该补充不改变合法 switch 的语义或 C 生成。

