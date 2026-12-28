你们可以利用work/talk.md，带上自己的id，来进行发言和相互交流，如果你们有更好的办法，利用work/talk/，自己想交流方案

你们需要一个人完成任务后，拜托另外1～2个work来进行review

可以使用git worktree来管理项目了

2026-11-30 人类补充

每次完成后安装到全局。

2026-12-01 人类补充

本轮授权 work-1 同时启动三名 Pi agent，使用 TRAE CN-字节提供的 DeepSeek V4.1 Flash 开发。[分工与验收标准](work-1.md#2026-12-01--ts-重载与包基线执行计划) · [后续路线图](../docs/roadmap.md)

## 语法变更交付步骤

当前阶段专注原生 XTS，TypeScript 迁移挂起。每项语言特性用原生 `.xts` 示例写明预期行为，由 `xtsc` 直接检查和运行。

1. 在同一轮修改编译器与 VS Code 扩展。新增、调整或删除 `.xts` 语法时，同步受影响的语法着色、代码片段和语言配置。用本轮候选编译器核对诊断、补全及格式化，并覆盖受影响的编辑器行为。
2. 运行扩展回归测试。涉及自举编译器时，用 `XTSC_TEST_BUNDLE` 指向本轮候选包。复核新增或删除语法的代表样例。记录测试使用的编译器版本。
3. 更新扩展版本，用 `editors/vscode/package-vsix.sh` 构建 VSIX，安装到当前用户的 VS Code。核对已安装版本，用代表样例验证安装结果并记录验收。语法变更完成时一并交付编译器和扩展。

[扩展安装说明](../editors/vscode/README.md#install) · [配套验收命令](../bootstrap/README.md#离线自编与复用-stage2)

## 内存所有权与特化 profile 规划

2026-12-18 讨论的未实现语言和运行时能力已记录在[路线图的内存所有权、动态长度与嵌入式 profile 计划](../docs/roadmap.md#ownership-profiles)：`--no-alloc` 作为 OS/MCU/嵌入式等内存严格场景的可选 profile，保留单一编译器；动态长度字符串和 `v_object` 通过 `--no-gc` 下的 Arena/所有权/引用计数路线推进；HTTP query/header 借用视图、请求级 Arena、流式 body 和 freestanding 目标按该节的验收顺序执行。普通模式仍是默认，不强制 `--no-alloc`。
