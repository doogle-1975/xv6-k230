extern uint64 k230_boot_hart;
extern uint64 k230_dtb;
extern uint64 k230_timebase;
extern uint k230_plic_context;
extern uint k230_uart_boot_iir;
extern uint k230_uart_busy_clears;
extern uint k230_uart_irq_count;

void k230_timer_rearm(void);
