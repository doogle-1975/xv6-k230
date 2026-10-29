# SD 镜像、烧录与交付

正常构建、识别读卡器、卸载、写卡和安全弹出步骤统一见[README](../../README.md)。本页说明格式、拒绝条件与发布来源检查；自定义固件见[固件指南](firmware.md)，上板记录见测试与验收。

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
