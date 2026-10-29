# 工具链与QEMU准备

当前可先运行prepare-toolchain、prepare-qemu，再用build/smoke验证上游virt基线。

## 工具链

默认是 Linux x86_64 的 Xuantie V3.0.2 B-20250410（GCC 14.1.1/binutils 2.42），从[嘉楠下载站](https://download.kendryte.com/k230/downloads/dl/gcc/Xuantie-900-gcc-linux-6.6.0-glibc-x86_64-V3.0.2-20250410.tar.gz)获取。tools/toolchain/lock.json 锁定归档 SHA256、SDK 安装配方中的 MD5 和关键可执行文件指纹。SHA256 来自原测试所用归档，不冒称厂商发布了数字签名。

```sh
./tools/dev.sh prepare-toolchain --archive /path/to/Xuantie-900-gcc-linux-6.6.0-glibc-x86_64-V3.0.2-20250410.tar.gz
# 镜像站仍须提供完全相同的归档：
./tools/dev.sh prepare-toolchain --url https://mirror.example/path/to/archive.tar.gz
```

下载使用 HTTPS、HTTP/1.1、断点续传和重试，缓存在 .cache/toolchains。校验后原子安装到 .local/toolchains，不需要 sudo、不改写 /opt。重复运行检查关键工具、版本、目标与实际 RV64 编译，再复用缓存。

开发入口按显式 TOOLPREFIX → 私有安装 → PATH 中 riscv64-linux-gnu- 选择编译器。直接调用 make 时自行传 TOOLPREFIX。virt、K230 内核及独立探针记录实际编译器指纹/flags，切换配置会使对象缓存失效；更换编译器仍需回归。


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
