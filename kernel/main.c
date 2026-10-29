#include "types.h"
#include "param.h"
#include "memlayout.h"
#include "riscv.h"
#include "defs.h"
#ifdef K230
#include "platform/k230/board.h"
#endif

volatile static int started = 0;

// start() jumps here in supervisor mode on all CPUs.
void
main()
{
  if (cpuid() == 0) {
    consoleinit();
    printkinit();
    printk("\n");
    printk("xv6 kernel is booting\n");
    printk("\n");
#ifdef K230
    printk("k230: hart=%ld logical=0 dtb=0x%lx timebase=%ld\n",
           k230_boot_hart, k230_dtb, k230_timebase);
    printk("k230: UART initial IIR=0x%x busy-clears=%d PLIC S-context=%d\n",
           k230_uart_boot_iir, k230_uart_busy_clears, k230_plic_context);
#endif
    kinit();            // physical page allocator
    kvminit();          // create kernel page table
    kvminithart();      // turn on paging
#ifdef K230
    extern char end[];
    printk("k230: Sv39 active satp=0x%lx pool=[0x%lx,0x%lx) excluding reservations\n",
           r_satp(), (uint64)end, (uint64)PHYSTOP);
#endif
    procinit();         // process table
    trapinit();         // trap vectors
    trapinithart();     // install kernel trap vector
    plicinit();         // set up interrupt controller
    plicinithart();     // ask PLIC for device interrupts
#ifdef K230
    k230_timer_rearm();
    w_sie(r_sie() | SIE_SEIE | SIE_STIE);
#endif
    binit();            // buffer cache
    iinit();            // inode table
    fileinit();         // file table
    diskinit();        // platform block device
    userinit();         // first user process
#ifdef K230
    printk("k230: first process runnable; starting scheduler\n");
#endif

    __atomic_store_n(&started, 1, __ATOMIC_RELEASE);
  } else {
    while (__atomic_load_n(&started, __ATOMIC_ACQUIRE) == 0)
      ;

    printk("hart %d starting\n", cpuid());
    kvminithart();  // turn on paging
    trapinithart(); // install kernel trap vector
    plicinithart(); // ask PLIC for device interrupts
  }

  scheduler();
}
