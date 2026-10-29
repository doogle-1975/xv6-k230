# QEMU 准备

安装 Git、GCC/G++、make、ninja-build、pkg-config、系统 Python/venv 和 glib/pixman/zlib/fdt 开发包后，运行 ./tools/dev.sh prepare-qemu，再运行 test-qemu 执行3项原生qtest。

## QEMU

prepare-qemu 默认克隆官方 v11.1.2 标签，核对 [commit 4fc49f46dc95d4a27de2509e7fceb2931e91faeb](https://gitlab.com/qemu-project/qemu/-/tags/v11.1.2)，严格应用本仓库补丁并核对结果文件哈希，仅构建 riscv64-softmmu 和 k230-sdhci-test。固定版本用于复现，不追踪最新版。QEMU 本体和构建二进制不进入 Git。

Ubuntu 依赖见 README。Git 路径的 configure 还需网络取得源码所固定的 Python/wrap 依赖，不重编译未使用的 ROM 子模块。脚本使用系统 Python，xv6 的 OpenSBI 来自仓库内固件。

受限网络可使用经哈希校验的[官方发行包](https://download.qemu.org/qemu-11.1.2.tar.xz)：

```sh
JOBS=2 ./tools/dev.sh prepare-qemu --archive /path/to/qemu-11.1.2.tar.xz
```

锁文件的归档 SHA256 来自原开发时已通过官方签名校验的字节。归档包含必要子项目/wheels，构建禁用下载；Git 和归档来源分别记录。不要把从归档创建的本地 Git commit 当作官方 commit。

源码位于 .cache/qemu（可用 QEMU_CACHE 覆盖），构建/日志/paths.json 位于 .local/qemu，JOBS 控制并行度。再次准备会校验源码指纹并复用；编辑了缓存或下载中断留下未完成目录时停止，先保留修改再选新缓存，不自动删除。

补丁原生 qtest 覆盖 registers、card-detect、card-io，需要允许创建 Unix socket。模型含 SDHCI v3 PIO/SDMA/ADMA2，xv6 当前只用 PIO；模型不模拟真实 PHY/电气时序。
