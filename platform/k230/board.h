extern uint64 k230_boot_hart;
extern uint64 k230_dtb;
extern uint64 k230_timebase;
extern uint k230_plic_context;
extern uint k230_uart_boot_iir;
extern uint k230_uart_busy_clears;
extern uint k230_uart_irq_count;

void k230_timer_rearm(void);

// Page-aligned, sorted and merged exclusions inside [KERNBASE, PHYSTOP).
// Built without an allocator before kinit(); immutable after boot.
#define K230_MAX_RESERVED 32
struct k230_reserved_range {
  uint64 start, end;
};
extern struct k230_reserved_range k230_reserved[K230_MAX_RESERVED];
extern uint k230_reserved_count;
extern uint k230_pool_pages;
int k230_page_reserved(uint64 pa);
// Call before Sv39: the retained DTB is deliberately unmapped afterwards.
void k230_check_dtb(void);
