# K230 平台代码与诊断探针

entry.S 保存固件参数、清 BSS 并建立 16 KiB 启动栈；boot.c 检查 DTB/SBI，kernel.ld 从 0x200000 链接。qemu.dts 只供模型使用；实板 DTB 在默认固件目录。

| 入口 | 根后端与输出 |
| --- | --- |
| build-k230 / smoke-k230 | RAM disk，.local/k230；用于排除 SD 问题，文件随重启丢失 |
| build-sd-portable / build-sd-card | SD 持久化；前者 .local/k230-sd-portable，后者生成完整交付布局 |
| probe / probe-smoke | 独立 S-mode/SBI TIME 探针；实板/模型分别输出 .local/probe-k230、.local/probe-k230-qemu |
| sdprobe / sdprobe-model | 独立 PIO/GPT bring-up；实板/模型分别输出 .local/sdprobe、.local/sdprobe-qemu |

## 诊断探针

probe 不启用分页/进程/文件系统，以固件初始化的 UART 输出 a0/a1/satp，验证 SBI TIME；收到8次定时中断后打印 PROBE_TIMER_PASS。实板27 MHz、模型10 MHz，两份最小DTB/构建不能互换。PLATFORM=virt 仅是0x80200000通用探针，不能证明K230 MMIO正确。

sdprobe 复用生产 sd_pio.c，不开启卡数据写入。模型使用合成4 GiB卡和独立CRC预期；实板探针冻结了最早SK32G预检的CID/LBA0/2048 CRC，并检查双份GPT。**烧录新整卡后扇区已改变，实板旧探针的冻结CRC不再适用**，日常验收采用README的整卡流程。若需重新bring-up，先按实际卡重新采集预期，不把旧PASS或模型CRC当成当前实板预期。

探针使用仓库内置OpenSBI；QEMU用ELF按地址0加载，不能任意用raw bin替换-bios参数。它们用于分层诊断，不能替代完整内核、SD根或实板启动验收。

[环境与QEMU](../../docs/guides/build.md)、[设计](../../docs/design.md)、[代码讲解](../../docs/implementation.md)、[测试与验收](../../docs/guides/testing.md)。
