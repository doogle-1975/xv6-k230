# SD 镜像、烧录与交付

正常构建、识别读卡器、卸载、写卡和安全弹出步骤统一见[README](../../README.md)。本页说明格式、拒绝条件与发布来源检查；自定义固件见[固件指南](firmware.md)，上板记录见[测试与验收](testing.md)。

## 镜像布局

build-sd-card 编译 sd-portable 内核，使用内置或 --firmware-dir/FIRMWARE_DIR 选择的固件。只生成 .local 下尚不存在的普通文件目录，不打开实体卡。依赖 e2fsprogs 和 device-tree-compiler，OpenSBI legacy 头和环境由项目 Python 编码器生成，无 SDK 宿主工具依赖。

| 区域 | 字节偏移/范围 |
| --- | --- |
| 保护 MBR、主 GPT | 卡头；第一可用 LBA 0xf000 |
| SPL 主/备份 | 0x100000 / 0x180000 |
| U-Boot 环境主/副本 | 0x1e0000 / 0x380000，各 64 KiB |
| K230 封装 U-Boot | 0x200000 |
| boot ext4 分区 | 30 MiB 起，80 MiB，存放固件/实板 DTB/内核 |
| xv6 rootfs | 128 MiB 起至模板 LBA 0x7ffde；文件系统仅使用前 2,048,000 字节 |
| 备份 GPT | 256 MiB 模板末端；烧录时适配物理卡末端 |

构建检查固件清单/配置、K230 头 SHA、legacy/gzip CRC、ELF/raw 对应、RAM 范围和真实 27 MHz DTB，检查 payload/GPT 不重叠。ext4 构建后执行 e2fsck 并用 debugfs 独立提取启动文件比较。manifest.json 记录源码版本、输入/输出哈希和布局；firmware/ 是实际输入快照。

生成环境只允许 SD1：检查启动设备、显式选择 mmc1、限制各文件读取长度并核对实际长度，校验固件头与内核/DTB CRC，最后打印 XV6_SD_ONLY_BOOT 再 bootm。失败不会继续使用旧 RAM 内容，也不回退读取 eMMC。

ext4 UUID/时间、固件时间戳和调试路径可能使新镜像哈希改变；源码相同不等于字节相同，新构建不能继承旧实板验收。

## 烧录与校验

工具支持 Linux/Python 3.10+/lsblk，要求可移除整盘、512 字节逻辑扇区、4 GiB 至 2 TiB 的 SDHC/SDXC 几何。实体测试为 SK32G，模型为 4/8 GiB；不承诺全部卡兼容。烧录写入模板前缀及物理卡末端 GPT，原分区不能继续当作完整旧系统使用。

- dry-run 仅输出计划；flash 写入、fsync、缓存失效并逐字节读回；verify 独立检查。
- 固定分区边界不随卡扩大，备份 GPT/主头/保护 MBR 按实际容量适配；直接 dd 不等价。
- 拒绝固定盘、分区节点、只读盘、挂载/swap、crypt/LVM 等持有者、不支持的容量/扇区、符号链接、来源与目标相同、损坏镜像。
- lsblk 显式使用 --tree 保留挂载分区拓扑；打开前后核对身份，Linux 块设备以 O_EXCL 与独占锁打开，并检查 sysfs holders。
- 镜像以 O_NOFOLLOW 与共享锁读取，核对哈希及操作前后尺寸/时间。普通文件测试只允许项目 .local 内单链接文件，不能用 --file 绕过实体设备检查。

操作者仍需确认目标确实是读卡器，USB 重连后重查设备名。首次上板会合法修改 rootfs，此后不再拿初始模板做整卡 verify；用 sync 后冷启动读文件验证持久化。

## 交付包

package-release 导出目录、同名追加 .tar.gz 和 .tar.gz.sha256，不覆盖已有输出。要求当前源码干净，bundle 的 code_commit 等于 HEAD 且构建时未 tracked dirty；版本变化后用新目录重建 bundle。

包内有独立 flash_sd.py/sd_image.py、镜像与构建清单、SHA256SUMS、项目源码、实际固件及完整对应源码/配置/许可证；导出时在 /tmp 独立 inspect。接收者烧卡不需要编译器/SDK。

发布读取 bundle 的 firmware/ 快照；原固件目录移走仍可发布。可传 --firmware-dir 显式核对同一套固件，清单和字节须与镜像快照一致；更换固件要先重建镜像。项目源归档还包含 Git 中的默认固件，可能与实际自定义固件不同，二者身份分别保存。

正常交付不需要手工制作验收JSON，按README构建、打包、烧录和上板测试即可。新包中的CANDIDATE/NOT RUN表示该次生成的镜像尚未附带实板测试记录，不阻止烧录或运行。--acceptance是可选的维护者归档入口，不属于日常操作流程。
