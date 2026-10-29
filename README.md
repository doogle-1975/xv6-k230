# xv6-k230

面向东山派 K230 LPDDR4 的 xv6 移植。历史按环境、探针、内核、存储和交付依赖逐步展开；本检查点可用入口如下，完整用户指南在后面的文档提交引入。

- `prepare-qemu`
- `test-qemu`
- `prepare-toolchain`
- `build` / `smoke`
- `check-firmware` / `prepare-firmware`
- `rebuild-firmware`
- `probe` / `probe-smoke`
- `build-k230` / `smoke-k230` / `test-k230-full`
- `test-boot-guards`
- `test-sdpio`
- `sdprobe` / `sdprobe-model`
- `test-host`
- `test-gpt`
- `build-sd` / `build-sd-model` / `build-sd-portable`
- `test-sdportable`
- `test-sdportable-full`
- `build-sd-card`
- `test-model`
- `test-sd-card`
- `package-release`

目标与启动约定见 [设计](docs/design.md)。每个入口使用当前提交中的代码；未列出的后续功能尚未引入。
