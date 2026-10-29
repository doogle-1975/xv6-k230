# 代码阅读路线

以下解释覆盖本项目相对 MIT 快照新增或修改的代码。未改动的系统调用、进程模型、文件系统和用户程序仍采用 MIT 实现；阅读它们可配合上游 xv6 book。不要将平台移植的说明理解为对所有上游源文件的重新实现。

建议按本文的启动与分页 → 中断与调度 → 存储顺序阅读。先用 probe/ 隔离固件问题，再用 RAM disk 排除 SD，最后接入 SD 根与整卡启动。

| 文件 | 相对上游的职责 |
| --- | --- |
| platform/k230/entry.S、kernel.ld | 低地址 S-mode 入口、栈/BSS、装载段与布局断言 |
| platform/k230/boot.c、board.h | 早期诊断、DTB 检查、内存保留区、SBI TIME 与启动信息 |
| platform/k230/Makefile、qemu.dts、ramdisk.S | 隔离平台构建、模型设备描述、内嵌临时文件系统 |
| platform/k230/probe/* | 无分页独立探针，验证固件交接和定时器 |
| platform/k230/sdprobe/* | 独立 SD 读取与 GPT 检查探针，复用生产驱动 |
| kernel/main.c | 平台初始化次序、首次进程启动阶段诊断 |
| kernel/memlayout.h、param.h | K230 地址、PLIC/SD 范围和单 CPU 配置 |
| kernel/riscv.h | K230 映射使用的 PTE_A/PTE_D 标志；复用上游 I/O/I-cache fence 辅助 |
| kernel/kalloc.c、vm.c | 分配时避开保留页、映射空洞和分页前复核 |
| kernel/uart.c、plic.c、trap.c | DW UART、正确 S context、SBI 重装定时器和设备分发 |
| kernel/proc.c | K230 首次 forkret 与 /init 载入阶段诊断 |
| kernel/bio.c、defs.h、disk.c | 文件系统块后端抽象，选择 virtio、RAM disk 或 SD |
| platform/k230/sd_pio.[ch] | 可注入 MMIO 的 SDHC PIO 协议状态与写窗口 |
| platform/k230/gpt.[ch] | 不依赖分配器的双份 GPT 解析和完整性检查 |
| platform/k230/sd_disk.[ch] | xv6 buf 与 SD 扇区转换、卡/分区/文件系统身份检查 |
| tools/qemu/*、patches/qemu/* | 固定模型获取、第三方补丁、构建与原生 qtest |
| tools/toolchain/*、tools/build_config.py | 固定工具链下载/校验/私有安装，以及编译器和 flags 缓存失效 |
| tools/firmware/*、tools/env.sh | 固件目录校验、内置源码可选重建和工具链自动选择 |
| tools/image/* | 当前的固件格式与合成GPT镜像；整卡交付工具随后引入 |
| tests/host/*、tests/qemu/* | 解析器和协议故障注入、真实内核模型测试与独立读回 |

工具和镜像的操作说明放在 docs/guides，测试时生成的日志留在 .local/ 供排错。平台相关 C/汇编保持在原源码位置。

## 从固件进入 xv6

### 构建与装载

上游 Makefile 仍生成 virt 内核。platform/k230/Makefile 使用 rv64imac_zicsr_zifencei、lp64、medany、禁用 relax 和 small-data，以避免依赖未建立的 gp、浮点/向量状态或未获固件授权的 M-mode CSR。每种根后端输出在独立 .local 目录，内核和用户程序使用同一目标 ABI。

kernel.ld 从 0x200000 开始，保留入口段，把 trampoline 严格限制为一页；RX 与 RW PT_LOAD 分离，BSS 不计入 raw bin 但占用运行内存。end 页对齐，链接断言阻止内核侵入 16 MiB 的早期传输工作区。RAM disk 配置通过 ramdisk.S 的 incbin 把 fs.img 放入专用数据段；SD 配置不把文件系统嵌进内核。

### entry.S 与 boot.c

入口关闭 S 中断，以原子 boot_claim 只允许第一个 hart 初始化；其他 hart 在 wfi 停驻。tp 设置为逻辑 CPU 0。启动栈位于 BSS 的专用区，清 BSS 时尚未调用 C，不依赖栈中的有效数据。入口保留 a0/a1，因此 C 函数接收固件交付的 hart 与 DTB。

early_trap 先于普通 xv6 trap 安装，直接读取 scause/sepc/stval 并轮询 UART 输出。如果入口、DTB 或内存初始化失败，能在尚未具备 printk/页表的阶段留下原因。earlyputs/earlyhex 是该阶段的最小诊断手段。

k230_start 要求 satp=0，保存实际 hart ID，调用 read_dtb 并检查 SBI TIME 扩展存在，最后进入 main。实际 hart 编号与逻辑 CPU 编号分开：目前支持单核，并不承诺将第二个 K230 核当作另一个 xv6 CPU。

read_dtb 读取 FDT 大端头、token 和字符串表，检查总长、偏移和字符串边界；不在分配器建立前使用堆。它核对内存范围、CPU/timebase、PLIC 兼容性和 interrupts-extended，据此确定启动 CPU 的 S context。属性出现顺序可以不同，但不接受缺失、歧义或不支持的表示。

reserve 对保留范围做溢出检查、裁剪/页对齐、插入排序和合并。任何覆盖内核的保留声明都使启动失败；动态分配或翻译型 reserved-memory 没有可靠实现时也明确拒绝。DTB 自身同样保留，并保存哈希供分页前复核。board.h 公开已验证的只读启动状态与页保留查询，不让分配器自行解释 DTB。

### 分配器与页表

main 保持 MIT 的初始化顺序，但使用已经完成的 S-mode 平台准备替代上游 start.c 的 M-mode 准备。kalloc 的链表只接收 end 至 PHYSTOP 的可用页，跳过 k230_reserved；kfree 同样检查，阻止保留页被错误加入链表。打印的 pool/page 数量可用于核对 DTB 是否占用了预期范围。

kvmmake 建立内核恒等映射：text 只读可执行，数据与可分配 RAM 可读写、不可执行；保留页不映射。UART、PLIC、SD（按配置）单独映射。OpenSBI 的低地址不在 xv6 RAM 映射区内。用户 trampoline 仍映射在 Sv39 顶端，内核进程栈保留 guard page。

启用 satp 前 k230_check_dtb 确认 DTB 未在初始化过程中被覆盖。分页后不再通过原 DTB 指针读设备信息，使用已复制的标量和保留区数组。这样 DTB 页既不会被分配，也不会误当普通内核可写数据使用。

用户页表、ELF exec、copyin/copyout、lazy allocation 及缺页处理仍沿用 MIT 路径。物理内存移到低地址后，kernmem 等测试的故意非法访问地址会随 KERNBASE 改变；最终结果应看测试判定，不能把所有 usertrap 文本都当作内核失败。

## 串口、中断与首次调度

### DW UART 与 16550 的差别

K230 UART 的寄存器是 32 位访问、索引乘 4；virt 使用字节寄存器。kernel/uart.c 用 K230 条件分支切换访问方式，并在 MMIO 前后设置 I/O fence。初始化保留固件的波特率和 LCR，避免 UART busy 时重写 LCR 产生 DW Busy Detect。

DW Busy Detect 不是普通接收字符中断，读取 IIR 不足以清除，必须读 USR（索引 31，偏移 0x7c）。初始化和中断处理中都处理这个状态。普通 THRE 发送中断仅在有异步字符待完成时开启：uartwrite 写 THR 后开启 TX IRQ；中断确认空闲后关闭 TX IRQ、清 tx_busy 并唤醒等待者。否则空闲串口也可能持续中断，阻止 scheduler 首次运行用户进程。

printk 和回显走轮询 uartputc_sync；用户 write 走带锁、sleep/wakeup 的 uartwrite。RX 中断将 FIFO 读空后逐字交给 consoleintr，后者保留 MIT 的行编辑、Ctrl-P 和控制台输入语义。启动 IIR、busy-clears、UART IRQ 计数是诊断信息。

### PLIC 和 SBI 定时器

plic.c 按 DTB 得到的 k230_plic_context 设置 enable、threshold 和 claim/complete 地址；本板 hart0 对应 S context 1。K230 配置只启用 UART IRQ，不启用不存在的 virtio IRQ。SD 当前使用轮询，因此不在 PLIC 注册 SD IRQ。

devintr 识别 supervisor external interrupt 后 claim IRQ，处理 UART 并 complete；识别 supervisor timer interrupt 后执行 clockintr。k230_timer_rearm 通过 SBI TIME ecall 设置 now + timebase/10，清除旧请求并安排下一次。实板 27 MHz 和模型 10 MHz 均来自对应 DTB，不能硬编码成相同的计时常数。

上游 Sstc stimecmp 路径保留给 virt。K230 通过 OpenSBI 设置定时器，不要求 S-mode 自行触及 CLINT 或依赖固件暴露 Sstc CSR。usertrap/kerneltrap 对定时事件沿用 xv6 的 yield 逻辑，因此 preempt 检查能验证 CPU 密集任务是否真的被抢占。

### 第一次进程

main 完成 allocator、页表、进程表、trap、PLIC、buffer cache 和磁盘后，将初始进程置为 runnable 并进入 scheduler。forkret 在进程上下文中初始化文件系统日志，exec /init；init 打开 console、fork/exec sh 后出现 shell 提示符。

阶段打印 first process runnable → forkret → filesystem ready → /init loaded 可以区分调度停滞、存储读写失败和用户态返回问题。用户态与内核态切换仍使用 MIT trampoline/trapframe 机制。首次时钟和 UART 计数提供额外证据，但看到启动标题本身不足以证明用户程序或抢占正常。

## 从 xv6 buffer cache 到 SD

```mermaid
flowchart LR
  A[文件系统与日志] --> B[bio buffer cache]
  B --> C[kernel/disk.c]
  C --> D[virtio / RAM disk]
  C --> E[sd_disk.c]
  E --> F[sd_pio.c]
  F --> G[SD1 控制器与卡]
  H[gpt.c] --> E
```

### 后端边界

kernel/bio.c 把原 virtio 调用改为 diskinit/diskrw；kernel/defs.h 声明接口。disk.c 在编译期选择后端。RAM disk 检查镜像大小、设备号、块号和 buf sleeplock，再复制一个 BSIZE 块。virt 后端仍委托原 virtio_disk 实现，不更改上游文件系统格式。

SD 后端持有一个额外 sleeplock 串行化共享控制器。每个 1024 字节 xv6 块转换为两个 512 字节 SD 扇区。请求者必须已经持有对应 buffer 的 sleeplock，设备与块号也必须合法。协议失败会打印 command、argument、status、present-state 后 panic，避免在没有错误返回通道的 xv6 块接口中返回不完整数据。

### 可测试的 PIO 状态

sd_pio.h 定义 host 状态和 read/write/now 回调，生产代码提供 volatile MMIO 和 r_time，主机测试提供模拟寄存器和时间。因此故障注入与真正内核使用同一份协议代码，而不是重新实现一个测试驱动。

初始化按 SD 规范获取 OCR、CID、RCA、CSD、容量并选择卡。只接受 CSD v2 和块地址 SDHC/SDXC，拒绝 SDSC 的字节地址模式。R2 响应重组和容量计算需注意 SDHCI 响应寄存器布局。bus/clock 初始化和 1-bit/默认速度配置按模型与硬件差别处理；不启用 DMA，避开本板 non-coherent DMA 的缓存一致性问题。

命令提交等待 inhibit 释放、清除旧状态、设置参数和响应类型；等待 command complete 并检查错误。读写数据还要等 buffer-ready，按字节宽度要求搬运 FIFO，检查 transfer complete，写完继续以 CMD13 等卡完成 programming。每个等待都有基于 timebase 的超时，不能无限轮询掩盖故障。

sd_pio_allow_writes 在 GPT/superblock 验证后才打开有限窗口；sd_pio_write 在提交命令前验证 LBA，不允许加法溢出或窗口外写入。主机测试既检查错误返回，也检查拒绝请求没有发送写命令。

### GPT 与挂载

gpt.c 通过只读 sector 回调解析保护 MBR、GPT 头和分区项；采用明确的小端读取函数和 CRC32，不直接把磁盘字节强转成本机结构体。检查头位置、备份位置、可用范围、项数量/尺寸、表边界、两份一致性、分区重叠及 GUID 等。解析器没有分配器依赖，可同时用于独立探针、内核和主机测试。

sd_disk.c 对选出的 rootfs 再检查 GUID、首 LBA、足够容量，以及 magic、size、日志/inode/bitmap/data 的相互几何关系。通过后切换传输时钟，并仅授权 FSSIZE×2 个扇区写入。portable 配置将 CID 降为信息，但没有放宽文件系统边界。

fs.c/log.c/bio.c 的事务、buffer 管理和 sync 语义保持 MIT 实现。已经验证 sync 后重启和完整断电保留；没有把此结论扩展到写入过程中突然断电、卡内部掉电行为或磨损寿命。

### 测试的独立性

host/sd_pio_test.c 模拟命令、FIFO 和超时，host/gpt_check.c 调用生产 GPT 解析器读取合成镜像；run_gpt.py 构造合法 CRC 的坏字段和不合法 CRC 的损坏样本。qemu/sdportable.py 则启动真正内核，写文件、关闭 QEMU、再次启动，再由主机直接解析 xv6 inode/目录确认文件，同时检查元数据和写窗口前后哨兵。几层证据分别验证协议、解析、系统集成及边界。
