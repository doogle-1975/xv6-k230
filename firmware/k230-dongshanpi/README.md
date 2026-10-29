# 东山派 K230 默认固件

本目录可直接用于编译后的 xv6 测试与整卡打包，不需要 K230 SDK、Linux 仓库、U-Boot 宿主工具或固件构建缓存。

| 文件 | 用途 |
| --- | --- |
| spl.bin | 包含非加密 K230 镜像头的 SPL，初始化 LPDDR4 2667 |
| uboot.img | 包含 K230 头和 legacy/gzip 封装的 U-Boot 2022.10 |
| fw_jump.bin、fw_jump.elf | OpenSBI 1.4，M-mode 入口 0、S-mode 跳转 0x200000 |
| board.dtb | DongshanPi 板级 DTB，27 MHz timebase |
| uboot.config | 默认 U-Boot 的完整配置；启用 EXT4、CRC32_VERIFY |
| manifest.json | 板型、启动约定、所有输入的长度与 SHA256 |
| sources/ | 已应用板级 overlay 的完整 U-Boot/OpenSBI 源码归档、DTB 传递源码、构建来源记录 |
| LICENSES/ | 对应组件的许可文本，源码中的逐文件声明继续适用 |

这些字节来自公开分支的干净重建，已随公开版本整卡通过东山派K230实板自动启动、完全断电保留和74项usertests。SDK/Linux commit 和输入指纹仅说明固件来源；使用与重建本目录均不读取那些仓库。固件为普通 Git 文件，sources 约 27 MiB，不需要 Git LFS。

校验：`./tools/dev.sh check-firmware --require-sources`。
可选重建：`./tools/dev.sh rebuild-firmware --output .local/my-firmware`，使用归档内源码、uboot.config 和项目工具链，不需要下载 SDK。详见 [固件指南](../../docs/guides/firmware.md)。

自定义目录采用相同 manifest 格式与文件名，修改任何文件后更新对应长度和 SHA256。构建可以使用仅含二进制与配置的目录；导出公开交付包时要求带齐对应 sources 和 LICENSES。整卡清单记录并快照实际使用的目录，避免打包时误用默认固件。
