# xv6-k230

将 MIT 的教学操作系统 [xv6-riscv](https://github.com/mit-pdos/xv6-riscv) 移植到**东山派 K230 LPDDR4 开发板**。你可以先在 QEMU 中验证内核，再生成完整 SD 镜像，烧录空白卡后让开发板自动启动到 xv6 shell，并验证文件在正常断电后保留。

**只需要本项目源码，不需要 K230 SDK、Linux 源码或完整 Buildroot。** 板级默认固件、完整对应源码、配置和许可证已随仓库提供；交叉工具链与带 SDHCI 补丁的 QEMU 有自动准备脚本。没有开发板也能完成主机与 QEMU 测试。

## 项目完成了什么

| 部分 | 已实现 |
| --- | --- |
| 启动 | OpenSBI 进入单核 S-mode；SD 独立启动链：BootROM → SPL → U-Boot → OpenSBI → xv6 |
| 内核 | Sv39 分页、128 MiB 内存池及保留区排除、进程与用户态、SBI 定时抢占 |
| 控制台 | UART0 输入/输出与中断处理，运行 `/init` 和 xv6 shell |
| 存储 | SDHC 单块 PIO、双份 GPT 检查、受分区与文件系统边界约束的 SD 根文件系统 |
| 工具 | 固定版本工具链/QEMU 准备、整卡构建、独立烧录/读回、可分发交付包 |
| 测试 | 主机故障/边界测试、QEMU SDHCI 原生 qtest、xv6 完整 74 项 usertests、持久化与整卡检查 |

已验证的实板为 **2 GiB DRAM 的东山派 K230 LPDDR4 + SK32G SDHC**。目前使用 hart 0、128 MiB 内存池、1-bit PIO，xv6 文件系统为 **2000 × 1024 字节，约 2 MiB**；更大的 SD 卡不会自动扩大文件系统。其他 K230 板型需要核对 DDR、引脚、固件与设备树，不能直接视为兼容。

使用内置固件的公开版本已通过实板 SD 自动启动、`sync` 后完全断电的文件保留和完整 **74 项 usertests**，也已完成不依赖 SDK 的构建、QEMU 测试及打包验证。拿到仓库后按下面五步操作即可，不需要准备历史日志、提交映射或验收 JSON。

## 1. 准备开发环境

已验证宿主为 Ubuntu 22.04 x86_64；脚本需要 Linux、系统 Python 3.10+。自动下载的 Xuantie 工具链仅支持 Linux x86_64 宿主。首次准备需要网络、下载缓存与构建空间；QEMU 只需构建一次，后续复用缓存。

克隆仓库并进入根目录；私有仓库需要使用已获授权的GitHub账号和对应SSH凭据。已经有源码的用户直接进入现有目录即可。

```sh
git clone --branch main git@github.com:doogle-1975/xv6-k230.git xv6-k230
cd xv6-k230
```

后续所有命令均在项目根目录运行。本机使用已有 `xv6-k230-public` 工作目录时，直接进入该目录。

Ubuntu 可按下面安装正常编译、QEMU、打包和烧录所需的宿主工具；这一步由你执行，项目脚本不会自动安装系统软件：

```sh
sudo apt-get update
sudo apt-get install -y \
  build-essential git curl ca-certificates patch xz-utils bzip2 \
  python3 python3-dev python3-venv ninja-build pkg-config \
  libglib2.0-dev libpixman-1-dev zlib1g-dev libfdt-dev \
  device-tree-compiler perl bc e2fsprogs gdisk util-linux udisks2 acl
```

准备固定工具链、QEMU 和默认固件：

```sh
./tools/dev.sh prepare-toolchain
JOBS=2 ./tools/dev.sh prepare-qemu
./tools/dev.sh check-firmware --require-sources
```

- 工具链为 Xuantie V3.0.2 B-20250410，归档约 512 MiB；自动校验并安装到 `.local/toolchains`，无需 `sudo`。开发入口自动选择它。
- QEMU 固定为 **11.1.2**：克隆官方固定标签、核对 commit、应用仓库内 K230 SDHCI 补丁，然后构建。`JOBS=2` 控制并行度，可按主机资源调整；不自动追踪最新版。
- 固件校验应输出 `"result": "PASS"`。正常 xv6 开发无需重建 U-Boot 或 OpenSBI。

已有下载归档可使用 `prepare-toolchain --archive FILE`、`prepare-qemu --archive FILE`；版本与哈希仍必须符合锁文件。下载、依赖或编译失败时先解决错误，再进入下一步。详见[构建准备](docs/guides/build.md)和[QEMU 准备](docs/guides/build.md#qemu)。

## 2. 在 QEMU 中测试

先运行较短的自动检查，再运行完整回归；两条命令依次执行，前一条成功后再继续：

```sh
./tools/dev.sh test-qemu
./tools/dev.sh test-qemu --full
```

这些命令会自动编译 xv6、启动 QEMU、输入测试命令并检查结果，无需手动操作 shell。测试使用主机普通文件模拟 SD，不访问实体读卡器或开发板。

| 入口 | 覆盖范围 | 如何判断通过 |
| --- | --- | --- |
| `test-qemu` | 3 项 SDHCI 原生 qtest、主机检查、virt、S-mode 探针、K230 RAM disk shell | 各步骤打印 `PASS`，命令正常结束 |
| `test-qemu --full` | 上述内容及内存保留区、SD 探针、4/8 GiB 持久化/拒绝测试、74 项 usertests、整卡烧录/读回/GPT 检查与两次启动 | 所有步骤打印 `PASS`，命令正常结束 |

终端会显示 `RUN ...`、`PASS ...`，最后输出回执路径：

```text
PASS test-sdportable-full
RUN build-card-image
PASS build-card-image
RUN card-image
PASS card-image
Receipt: .../.local/validation/<时间戳>/result.json
```

所有步骤显示 `PASS` 且命令正常退出即通过；需要排错时再查看提示目录中的日志和 `result.json`。这些文件自动生成在 Git 忽略的 `.local/`，无需手工维护或提交。完整 xv6 UART 输出在 `.local/k230-sd-portable/full.log`，成功时包含 `ALL TESTS PASSED` 和返回的 `$`。完整测试需要数分钟，slow 测试期间可能暂时没有新输出。

部分测试主动触发异常或耗尽资源，可能出现 `usertrap()`、`balloc: out of blocks`、`ialloc: no inodes`。以对应测试的 `OK`、最终 `ALL TESTS PASSED` 和回执为准；`panic`、`SOME TESTS FAILED` 或命令非零退出均应排查。

QEMU 系统检查通过 `-bios/-kernel` 直接加载固件与内核，**不验证实板 BootROM/SPL/U-Boot 从 SD 执行的完整链路**。若执行环境禁止 Unix socket，原生 qtest 会失败；可明确运行 `./tools/dev.sh test-model --full` 单独验证主机/内核模型，但它不包含原生 qtest 结果。完整覆盖见[测试指南](docs/guides/testing.md)。

## 3. 构建 SD 镜像与交付包

只给自己的板子烧卡，先生成一个整卡 bundle 即可。输出必须选择 `.local` 下尚不存在的目录：

```sh
./tools/dev.sh build-sd-card --output .local/my-sd-bundle
```

脚本自动编译 SD 根版本的 xv6，并使用内置固件生成完整布局。预期输出包含 `Candidate SD bundle:`，目录主要内容为：

```text
.local/my-sd-bundle/
├── sdcard.img       # 256 MiB 整卡模板，含启动组件、GPT、boot 分区和 xv6 根文件系统
├── manifest.json    # 源码版本、输入哈希、布局、镜像身份与硬件状态
└── firmware/        # 实际选用固件的校验快照及来源资料
```

如果要把镜像与烧录工具一起交给别人，再导出可独立使用的交付包：

```sh
git status --short
./tools/dev.sh package-release \
  --bundle .local/my-sd-bundle \
  --output .local/releases/xv6-k230-candidate
```

**发布要求源码工作区干净且 bundle 来自当前 HEAD。** 修改源码或切换提交后，先提交修改，再用新目录重新构建 bundle；不能直接拿旧镜像配上新版本源码导出。

导出结果为目录、同名 `.tar.gz` 和 `.tar.gz.sha256`。包内包含镜像、独立 `flash_sd.py`/`sd_image.py`、使用说明、源码、实际固件及对应源码/配置/许可证。接收者解压后，只需要 Linux/Python/lsblk 即可烧录，无需准备编译器或 SDK。

自定义固件可在构建时传 `--firmware-dir /path/to/my-firmware`。如需修改固件，`rebuild-firmware --output .local/my-firmware` 可从内置源码重建；这是可选流程，有额外宿主依赖。详见[固件目录](docs/guides/firmware.md)与[SD 镜像和交付](docs/guides/sd-card.md)。

## 4. 烧录 SD 卡

需要 USB 读卡器，以及至少 **4 GiB、512 字节逻辑扇区、可移除的 SDHC/SDXC 卡**。以 lsblk 报告的实际字节数至少 4,294,967,296 为准，标称 GB 不等于 GiB。VMware 用户先把读卡器直通 Ubuntu。

**烧录会覆盖卡上的原分区与数据。** 先识别读卡器，下面的 `/dev/sdX` 必须替换为实际整盘路径；不能填系统盘或 `/dev/sdX1` 这样的分区路径：

```sh
lsblk -b -o NAME,PATH,SIZE,MODEL,SERIAL,TRAN,RM,RO,TYPE,MOUNTPOINTS
```

核对型号、容量、USB/可移除属性，并逐个卸载该卡已挂载的分区。例如已挂载 `/dev/sdX1` 时：

```sh
sudo umount /dev/sdX1
```

确认所有分区均未挂载后，逐条运行；每一步成功再继续：

```sh
sudo /usr/bin/python3 tools/image/sd_card.py dry-run \
  --bundle .local/my-sd-bundle --device /dev/sdX
sudo /usr/bin/python3 tools/image/sd_card.py flash \
  --bundle .local/my-sd-bundle --device /dev/sdX --confirm-device /dev/sdX
sudo /usr/bin/python3 tools/image/sd_card.py verify \
  --bundle .local/my-sd-bundle --device /dev/sdX
```

`dry-run` 只输出计划；核对其中的目标与容量。`flash` 和 `verify` 成功时应看到：

```text
PASS: template prefix, root image and both target-sized GPT copies verified
```

工具会把备份 GPT 适配到物理卡末端，因此直接 `dd` 一个 256 MiB 模板不能代替这套写入/校验流程。完成后安全弹出：

```sh
sync
udisksctl power-off -b /dev/sdX
```

如果使用的是导出包，先解压并进入包目录，将上述 `tools/image/sd_card.py` 替换成 `flash_sd.py`，`--bundle` 改为 `.`，其余步骤相同。[烧录指南](docs/guides/sd-card.md#烧录与校验)说明全部检查和拒绝条件。

## 5. K230 上板与持久化验收

开发板断电后插入 SD，按本板丝印选择 **SD 启动档位**。连接 UART0 调试串口，使用 **115200、8N1**；VMware 需将 USB Serial 单独直通 Ubuntu。本流程通过读卡器写卡，无需使用 K230 USB Boot 下载口。

在项目根目录启动控制台，设备名以实际枚举为准：

```sh
/usr/bin/python3 tools/serial/serial_console.py \
  --device /dev/ttyUSB0 --log .local/serial/acceptance.log
```

控制台就绪后上电，保持自动启动，不在 U-Boot 倒计时按键。预期依次看到 SPL/U-Boot、SD/mmc1、`XV6_SD_ONLY_BOOT`、OpenSBI、以下内核与 shell 输出：

```text
xv6 kernel is booting
...
k230: SD root GPT p2=...
...
init: starting sh
$
```

在板上的 `$` 下逐条输入，等待每条完成：

```sh
echo K230_OK
ls
echo SD_CARD_ONE > sdcard.txt
sync
cat sdcard.txt
usertests preempt
usertests pipe1
```

预期能列出 xv6 用户程序，`cat` 输出 `SD_CARD_ONE`，两项测试分别显示 `ALL TESTS PASSED` 并返回 `$`。

然后执行 `sync`，**完全断开供电并重新上电**，保持同一张卡与 SD 启动档位，不重新烧录、不通过串口加载内核。再次自动进入 shell 后：

```sh
cat sdcard.txt
usertests
cat sdcard.txt
sync
```

文件应仍输出 `SD_CARD_ONE`；不带参数的 `usertests` 应完成 **68 quick + 6 slow = 74 项**，最终显示 `ALL TESTS PASSED` 并回到 `$`。保留串口日志和烧录时的 `manifest.json`，用于关联镜像与实际结果。`Ctrl-]` 退出主机控制台。

上板写入数据后，文件系统已合法改变，**不要再用初始模板做整卡 `verify` 来判断持久化是否正确**；应按上述冷启动后读文件的方法验证。完整步骤与记录要求见[实板验收指南](docs/guides/testing.md#实板验收)。

## 常见问题

| 现象 | 检查方式 |
| --- | --- |
| 下载/克隆失败 | 保留 prepare 命令输出及 `.local/qemu` 构建日志；检查主机网络，或使用指南中的经哈希校验的归档入口 |
| QEMU 构建资源不足 | 降低 `JOBS`，检查磁盘空间和构建日志；脚本使用系统 Python，留意其他环境对工具路径的影响 |
| `native-qtest` 的 socket 失败 | 在允许 Unix socket 的普通 Ubuntu 终端运行；`test-model` 仅代表单独的主机/模型范围 |
| 镜像输出目录已存在 | 换一个新的 `.local/...` 目录，保留已有候选；工具不会覆盖它 |
| 发布提示版本不符或工作区不干净 | 提交修改后重新构建 bundle，再从同一提交导出 |
| 烧录提示设备挂载/身份不明确 | 重新查看 lsblk，卸载全部已挂载分区，核对整盘目标；USB 重连后设备名可能变化 |
| 没有 `/dev/ttyUSB0` | 检查 VMware USB 直通、实际设备名和内核日志；若日志显示 brltty 抢占 CH340，再按具体原因处理 |
| 串口权限不足 | 按控制台提示临时授权，例如 `sudo setfacl -m u:$(id -un):rw /dev/ttyUSB0`；重连可能重置 ACL，只打开一个串口程序 |
| 上电停在 ROM/USB 下载设备或未见启动标记 | 核对 SD 启动档位、插卡、供电与烧录/verify 结果，保留完整启动日志 |
| 测试打印 `panic` 或 `FAILED` | 保留现场、最后一条命令与日志；不要把它与预期用户异常/资源耗尽输出混为一谈 |

当前范围没有多核、DMA、大文件系统，也未覆盖写入过程中突然掉电、全部板型和全部 SD 卡。原生 qtest、模型检查、实板完整启动与断电验收各有覆盖范围，更换工具链、固件或布局后应重新验证对应层次。

## 目录与进一步阅读

正常操作按本文五步即可；需要自定义配置或阅读实现时，再查看以下补充文档。

| 入口 | 阅读目的 |
| --- | --- |
| [环境与 QEMU](docs/guides/build.md) | 锁定版本、离线归档、编译缓存与工具覆盖 |
| [固件目录](docs/guides/firmware.md) | 自定义固件、对应源码与可选重建 |
| [SD 镜像与交付](docs/guides/sd-card.md) | 布局、烧录器边界、交付包与验收身份 |
| [测试与验收](docs/guides/testing.md) | 自动检查覆盖、实板判定及需要保存的结果 |
| [设计](docs/design.md) | 启动地址、MMIO、内存保留和 SD 写入约定 |
| [代码阅读](docs/implementation.md) | 从入口到用户态、块设备的逐文件执行路线 |

kernel/、user/、mkfs/ 保留上游布局，platform/k230/ 包含平台实现，firmware/ 保存默认固件及源码，tools/ 和 tests/ 提供工具与回归。下载、构建、镜像和日志在 Git 忽略的 .cache/、.local/。运行 `./tools/dev.sh --help` 查看开发入口。

源码分支按依赖整理；首个 init 是 MIT xv6-riscv e93dabeb98431235c6e1a101cb96c73c923fdbc4 的完整快照，来源与作者声明保留。

## 许可证与致谢

| 组件 | 许可与来源 |
| --- | --- |
| xv6 与本项目移植代码 | 根目录 [LICENSE](LICENSE) 的 MIT 许可；保留 MIT/原作者版权声明 |
| OpenSBI | [BSD-2-Clause 文本](firmware/k230-dongshanpi/LICENSES/OpenSBI.BSD)，具体文件以自身声明为准 |
| U-Boot/SPL | 主要为 GPL-2.0，其他许可及版本差异见 [U-Boot 许可说明](firmware/k230-dongshanpi/LICENSES/U-Boot/README)与完整源码逐文件声明 |
| 板级 DTB/DTS | 来源及传递输入保存在固件 sources 中；按逐文件 SPDX 声明及 [固件许可目录](firmware/k230-dongshanpi/LICENSES)处理 |
| QEMU SDHCI 补丁 | Xin Xie 的原始补丁，保留 GPL-2.0-or-later 声明、作者与评审信息，见[补丁来源](patches/qemu/README.md)；QEMU 本体以其源码许可为准 |

感谢 MIT xv6、嘉楠 K230、Xuantie 工具链、东山派/Linux 板级支持、OpenSBI、U-Boot、QEMU 及 SDHCI 补丁贡献者。SDK/Linux 的版本记录用于说明固件来源；运行本项目不需要下载这些仓库。

分发时保留各组件对应的版权、许可、来源及源码资料；交付包已包含实际固件的对应源码与配置。下载工具链以其归档内许可为准，编译器不随交付包打包。[上游原版 README](README)保留并写入 xv6 根文件系统，面向使用者的项目说明维护在本文件。
