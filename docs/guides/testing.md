# 测试与实板验收

日常命令和预期输出统一见[README](../../README.md)。本页定义覆盖范围、日志与验收标准，避免把某一层的通过误认为全链路已通过。先准备工具链、QEMU 与内置/自定义固件；完整镜像检查还需 e2fsprogs/gdisk。

## 自动测试

| 入口 | 覆盖 |
| --- | --- |
| test-host | 生产 PIO/GPT 的 C 故障注入及 Python 设备拓扑、串口、固件/格式回归 |
| test-qemu | 固定模型的 3 项原生 qtest，主机检查，virt、S-mode 探针和 K230 RAM disk shell |
| test-qemu --full | 再加 11 个内存保留案例、SD 探针、两容量持久化/拒绝、完整 74 项 usertests、整卡文件烧录/读回/GPT 重定位和两次启动 |
| test-model --full | 同一主机/内核模型范围，明确不含原生 qtest |
| test-boot-guards | 拒绝危险 DTB；QMP/FIFO 独立读取保留内容、页表空洞与可用邻页 |
| test-sdpio / test-gpt | MMIO/命令/数据/超时/边界；23 个 GPT 接受/损坏/拒绝样本，ASan/UBSan |
| test-sdportable | 4/8 GiB 两次启动、主机 inode/文件读取、GPT/边界哨兵、5 种挂载拒绝 |
| test-sdportable-full | portable SD 根运行上游 68 quick + 6 slow usertests |
| test-sd-card --bundle DIR | 对稀疏普通文件执行烧录器，生产 C 解析器/sgdisk 独立核对、目标拒绝/损坏和根文件保留 |

统一入口自动将日志和结果保存到 .local/validation/时间戳，全部步骤打印PASS且命令正常结束即通过；失败时查看对应步骤日志。结果文件用于排错，不需要手工填写、阅读全部JSON或提交Git。--bundle可复用已检查的整卡，否则构建新测试bundle。

原生 qtest 必须允许 Unix socket；受限环境返回失败，不跳过后冒称通过。test-model 的 scope 为 xv6-model-and-host，没有原生 qtest 结果。远程 CI 目前只配置 host 与 virt 冒烟；未实际执行时不声称 CI 通过。

模型通过 -bios/-kernel 直接加载固件/内核，整卡检查中的两次启动验证烧录后的 SD 根；它们不执行实板 ROM/SPL/U-Boot 从 SD 加载的完整链路，也不证明真实 PHY/供电时序。

usertests 中 kernmem、MAXVAplus、stacktest、nowrite、lazy_unmap 等故意触发用户异常，diskfull/outofinodes 故意耗尽资源。以对应 OK、最终 ALL TESTS PASSED 和返回 shell 为准；panic/SOME TESTS FAILED 不属于预期通过。完整 UART 在 .local/k230-sd-portable/full.log。

## 实板验收

适用东山派 K230 LPDDR4。新固件配置、可加载内容或 SD 布局变更后重新验收；历史结果只属于其记录中的精确镜像。

1. 保存镜像 manifest 与目标身份，按 README 完成 flash 和独立 verify。断电插卡，按本板丝印选择 SD 启动档位。
2. UART0 115200 8N1；可用 tools/serial/serial_console.py 保存 RX 日志。VMware 需单独直通 USB Serial；不同时运行两个串口程序。
3. 直接上电，不中断自动启动。日志应有 SPL/U-Boot、mmc1、XV6_SD_ONLY_BOOT、OpenSBI、内核、/init 与 `$`；核对容量/CID、GPT 范围及 DTB 保留区。
4. 创建 sdcard.txt 写入 SD_CARD_ONE，sync 并读回，运行 preempt/pipe1 并分别见 ALL TESTS PASSED。
5. 再 sync，完全断开供电 USB 后重上电，保持同一张卡，不重新烧录或串口加载内核。确认再次自动启动，原文件仍为 SD_CARD_ONE。
6. 运行不带参数的 usertests，完成全部 74 项并返回 shell；再读文件、sync。保存完整日志和操作者对完全断电的确认。

若失败，保留现场和最后一条命令，不通过重写卡掩盖失败。串口权限按控制台提示临时 setfacl；重连可能改变设备名/ACL。CH340 被 brltty 占用时先据日志确认原因再处理。

这套测试覆盖sync后正常断电保留；写入中突然断电、全部实体卡、多核/DMA/大文件系统未纳入。完成上述步骤即可确认本次板端测试通过，无需额外制作验收JSON。遇到问题时保留串口日志、镜像manifest和最后一条命令，便于复现。
