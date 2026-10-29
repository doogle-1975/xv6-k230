# K230 设计与启动约定

目标是在东山派 K230 LPDDR4 上保留 xv6 的教学结构，实现单核 S-mode、Sv39、串口 shell、定时抢占和 SD 持久化，并从独立 SD 卡自动启动。保留 kernel/user/mkfs 上游布局；平台差异集中在 platform/k230。操作步骤见根目录 [README](../README.md)，逐文件实现见[代码阅读](implementation.md)。

## 启动约定

启动链为 BootROM → SPL（DDR 初始化）→ U-Boot → OpenSBI → xv6。默认固件已内置，不需要 SDK 参与构建。xv6 继承固件已初始化的 DDR、UART 波特率及 SD1 引脚、时钟和 3.3 V 供电，不重新训练 DDR。

| 项目 | 约定 |
| --- | --- |
| 板型 | 东山派 K230 LPDDR4 2667，2 GiB DRAM |
| 启动 hart / xv6 逻辑 CPU | 0 / 0；只运行一个逻辑 CPU |
| OpenSBI 执行地址 | 0x00000000；固件内存不交给 xv6 分配器 |
| xv6 入口 | 0x00200000；a0=hart ID，a1=DTB；入口 satp=0 |
| DTB | 固件交给 xv6 的地址为 0x02200000，解析后保留其全部页 |
| 内核分配池上界 | 0x08000000；不是使用板上全部 2 GiB 的声明 |
| UART0 | 0x91400000，32 位寄存器访问，间距 4，PLIC IRQ 16 |
| PLIC | 0xf00000000；启动 hart 的 S context 从 DTB 解析，本板为 1 |
| timebase | 实板 27 MHz；QEMU 最小 DTB 为 10 MHz；定时器通过 SBI TIME |
| SD1 | 0x91581000，可移除卡；控制器 IRQ 144，当前驱动使用轮询 PIO |
| eMMC0 | 0x91580000；完整 SD 启动链不读取 eMMC 文件 |

OpenSBI 必须允许 S-mode 访问 UART、PLIC 和 SD MMIO。xv6 不直接操作 M-mode CLINT 或要求固件暴露 Sstc CSR。模型 DTB 与实板 DTB 时基不同，不能互换部署。

## 内存

DRAM 从地址 0 开始，内核从 2 MiB 链接。分配器只接收内核 end 至 128 MiB 上界之间的可用页。启动时不依赖堆，解析 DTB 的 RAM/启动 CPU/timebase/PLIC，并处理 memreserve 与固定 reserved-memory。

保留范围经过溢出检查、池内裁剪、页对齐、排序和合并；拒绝覆盖内核、动态放置、地址翻译或过多条目的声明。DTB 自身也被保留，分页前再次检查其哈希。kinit 跳过保留页，kfree 拒绝回收它们；内核恒等映射在这些页留下空洞，分页后使用已复制的启动标量而不再解引用 DTB。

内核 text 只读可执行，数据/RAM 可读写、不可执行；UART/PLIC/SD 单独映射。用户 trampoline 与 guard page 保持 xv6 结构，映射预设 A/D 位以避免要求固件提供硬件 A/D 更新。返回用户态前执行本地 I-cache fence。

## 存储

SD 驱动仅接受 CSD v2、块地址的 SDHC/SDXC。初始化使用 CMD0/8、ACMD41、CMD2/3/9/7/13，读写为 CMD17/CMD24、512 字节单块、1-bit/default-speed PIO。继承平台初始化后，驱动重置命令/数据状态并设置自身轮询配置，不启用 DMA/1.8 V/UHS。每次等待有 timebase 超时，写后用 CMD13 等待卡结束 programming。

GPT 解析器检查保护 MBR、主/备头、CRC、两份分区项、卡容量、几何边界、重叠和 GUID。SD 根固定选择第二项、Linux 分区类型、名称 rootfs、起始 LBA 0x40000、GUID d6a59472-1101-410a-8c0e-12e700b903dd。挂载前还检查 xv6 superblock 各区域的几何关系。

一个 1024 字节 xv6 块对应两个 SD 扇区。文件系统固定为 2000 块，仅在身份、GPT、superblock 全部通过后授权根分区前 4000 扇区写窗口；不允许写入 GPT、启动区或剩余分区空间。控制器由 sleeplock 串行化，调用者必须持有 buffer 的 sleeplock。

| ROOTFS 配置 | 用途 |
| --- | --- |
| ramdisk | 无 SD 依赖，修改随重启丢失；build-k230 默认选择它 |
| sd / sd-model | 绑定开发时实板/模型卡身份的历史诊断配置 |
| sd-portable | 整卡交付配置；CID 仅作信息，仍检查卡类型、GPT/GUID/位置、superblock 和写窗口 |

分区表适配物理卡容量不会扩大 xv6 文件系统。sync 后正常断电保留已在原版实板验证；写入中掉电、多核、DMA、大文件系统及所有实体卡兼容性不在当前结论内。

## 来源与实施层次

根提交导入 MIT xv6-riscv e93dabeb98431235c6e1a101cb96c73c923fdbc4 的完整快照，保留 LICENSE。后续提交按环境、固件、探针、内核、内存、SD、解释、镜像/烧录/测试组织；固件自引入时即内置，不依赖 SDK。具体实现变化可通过 git log 查看，固件来源与对应源码保存在 firmware/。

- [MIT xv6-riscv](https://github.com/mit-pdos/xv6-riscv)。
- Canaan K230 Technical Reference Manual V0.3.1（2024-11-18），未再分发 PDF。
- 默认固件来源于 [K230 SDK](https://github.com/doogle-1975/k230_linux_sdk) 的 defae778dcf43814713b3b39a9d9a246b311302c；上游为 kendryte/k230_linux_sdk。来源记录不是构建依赖。
- 板级 Linux c68ba5b7966ff6f905ad829ecd807307b91866c0，DTS k230-canmv-dongshanpi.dts；传递源码已内置。
- Xin Xie 的 2026-07-29 K230 SDHCI v1 系列，原作者、许可和适配指纹见[补丁说明](../patches/qemu/README.md)。

主机故障注入、QEMU 系统集成与实板完整启动分别验证；任何一层成功都不扩大为另一层的结论。
