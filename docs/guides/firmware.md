# 默认固件与自定义固件

正常编译 xv6、运行 QEMU 测试、制作整卡和导出交付包均不需要 K230 SDK 或 Linux 仓库。默认使用版本化的 firmware/k230-dongshanpi；OpenSBI/U-Boot 二进制、完整对应源码归档、配置、板级 DTB 的传递源码和许可均随 Git 提供。SDK/Linux 的版本指纹仅说明历史来源。

```sh
./tools/dev.sh check-firmware --require-sources
./tools/dev.sh build-sd-card --output .local/my-card
./tools/dev.sh package-release --bundle .local/my-card --output .local/releases/my-card
```

## 替换整套固件

自定义目录采用与默认目录相同的文件名及 manifest.json 格式。manifest 的 files 映射记录相对路径、bytes 和 sha256，contract 声明固定板型、入口、环境区及 timebase。修改文件后必须更新该映射；自定义固件不要求与默认二进制哈希相同。

```sh
./tools/dev.sh check-firmware --firmware-dir /path/to/my-firmware
./tools/dev.sh build-sd-card --firmware-dir /path/to/my-firmware --output .local/custom-card
./tools/dev.sh package-release --bundle .local/custom-card --output .local/releases/custom-card
```

整卡 bundle 内有经过校验的 firmware/ 快照。发布工具默认读取快照，不再读取原目录，也不假设固件位于 .local/firmware。发布时可额外传 --firmware-dir，但该目录的 manifest 和内容必须与镜像快照一致；更换固件应先重建整卡。

测试可传 `./tools/dev.sh test-qemu --full --firmware-dir /path/to/my-firmware`，FIRMWARE_DIR 用于固件校验/重建、镜像构建与系统测试；发布默认使用 bundle 快照。FW_JUMP_ELF 仅覆盖测试的 OpenSBI ELF，不改变整卡输入；统一测试传 --firmware-dir 时禁止同时传 FW_JUMP_ELF。测试报告记录实际 ELF 和固件清单哈希。

构建最低需要 spl.bin、uboot.img、fw_jump.bin、fw_jump.elf、board.dtb、uboot.config 及 manifest。发布交付包还需要 sources/ 和 LICENSES/，具体文件见 tools/firmware/bundle.py 的 SOURCES。源码归档应与实际二进制对应，不能替换二进制后继续附原版源码。导出包保留这套固件及其来源资料；项目源代码归档另包含仓库内的默认固件，两者可能不同。

脚本检查清单路径/长度/哈希、K230 镜像头 SHA、U-Boot legacy/gzip CRC、配置、OpenSBI ELF/raw、加载范围、DTB 27 MHz，并检查镜像布局。清单与结构检查不能证明自定义固件的硬件行为；固件仍须满足 BootROM/SPL、LPDDR4 2667、SD1 初始化、U-Boot 命令、OpenSBI 跳转的启动约定，按实板指南验收。

## 可选：从内置源码重建固件

这是固件开发流程，普通 xv6 开发无需执行。安装 bison、flex、libssl-dev、bc、python3-setuptools、python3-pycryptodome、swig 和 device-tree-compiler，准备工具链后执行：

```sh
./tools/dev.sh rebuild-firmware --output .local/my-firmware
./tools/dev.sh check-firmware --firmware-dir .local/my-firmware --require-sources
./tools/dev.sh build-sd-card --firmware-dir .local/my-firmware --output .local/rebuilt-card
```

也可通过 --firmware-dir 选择另一份包含对应源码的输入目录。此重建配方使用 opensbi-1.4、u-boot-2022.10 归档目录布局；其他固件版本需自行编译并提供匹配的固件目录。重建使用其 sources/uboot.tar.gz、opensbi.tar.gz、board-dts.tar.gz 和 uboot.config，不下载 SDK，不读取 SDK_ROOT 或 LINUX_SOURCE，不使用原固件构建缓存。归档已应用板级 overlay，不能再次叠加 SDK 补丁。源码树指纹与构建记录核对后才编译。

输出必须为 .local 下新目录，完成全部检查后才发布结果，日志位于输出目录旁边。不覆盖 Git 内默认固件。U-Boot 时间戳和 ELF 调试路径可改变二进制哈希；新目录清单重新记录实际字节，硬件状态为 NOT RUN。prepare-firmware 作为 check-firmware 的兼容别名，只校验已有固件。
