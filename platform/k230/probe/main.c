/* Minimal boot/SBI probe, intentionally independent of the xv6 scheduler. */
typedef unsigned long u64;
typedef unsigned int u32;

struct sbi_result {
  long error;
  long value;
};

static volatile u64 ticks;

static void putc(char c)
{
#if UART_REG_WIDTH == 4
  volatile u32 *uart = (volatile u32 *)UART_BASE;
#else
  volatile unsigned char *uart = (volatile unsigned char *)UART_BASE;
#endif
  while ((uart[5] & 0x20) == 0)
    ;
  uart[0] = (unsigned char)c;
}

static void puts(const char *s)
{
  while (*s) {
    if (*s == '\n')
      putc('\r');
    putc(*s++);
  }
}

static void hex(u64 n)
{
  static const char digits[] = "0123456789abcdef";
  puts("0x");
  for (int shift = 60; shift >= 0; shift -= 4)
    putc(digits[(n >> shift) & 15]);
}

static struct sbi_result sbi_call(u64 extension, u64 function, u64 arg)
{
  register u64 a0 asm("a0") = arg;
  register u64 a1 asm("a1") = 0;
  register u64 a2 asm("a2") = 0;
  register u64 a3 asm("a3") = 0;
  register u64 a4 asm("a4") = 0;
  register u64 a5 asm("a5") = 0;
  register u64 a6 asm("a6") = function;
  register u64 a7 asm("a7") = extension;
  asm volatile("ecall" : "+r"(a0), "+r"(a1)
               : "r"(a2), "r"(a3), "r"(a4), "r"(a5), "r"(a6), "r"(a7)
               : "memory");
  return (struct sbi_result){(long)a0, (long)a1};
}

static void halt(void) __attribute__((noreturn));
static void halt(void)
{
  asm volatile("csrci sstatus, 2; csrw sie, zero" ::: "memory");
  for (;;)
    asm volatile("wfi");
}

static void arm_timer(void)
{
  u64 now;
  asm volatile("rdtime %0" : "=r"(now));
  struct sbi_result result = sbi_call(0x54494d45, 0, now + TIMEBASE / 10);
  if (result.error) {
    puts("PROBE_FAIL: SBI set_timer error=");
    hex((u64)result.error);
    puts("\n");
    halt();
  }
}

void probe_handle_trap(u64 cause, u64 epc, u64 value)
{
  if (cause == ((1UL << 63) | 5)) {
    ++ticks;
    if (ticks <= 3) {
      puts("tick=");
      hex(ticks);
      puts("\n");
    }
    if (ticks == 8) {
      puts("PROBE_TIMER_PASS\n");
      halt();
    }
    arm_timer();
    return;
  }
  puts("PROBE_TRAP scause=");
  hex(cause);
  puts(" sepc=");
  hex(epc);
  puts(" stval=");
  hex(value);
  puts("\n");
  halt();
}

void probe_main(u64 hart, u64 dtb)
{
  u64 satp;
  asm volatile("csrr %0, satp" : "=r"(satp));
  puts("K230_XV6_SMODE_PROBE\nhart=");
  hex(hart);
  puts(" dtb=");
  hex(dtb);
  puts(" satp=");
  hex(satp);
  puts("\n");
  struct sbi_result version = sbi_call(0x10, 0, 0);
  if (version.error) {
    puts("PROBE_FAIL: SBI base unavailable\n");
    halt();
  }
  puts("SBI specification=");
  hex((u64)version.value);
  puts("\n");
  struct sbi_result timer = sbi_call(0x10, 3, 0x54494d45);
  if (timer.error || !timer.value) {
    puts("PROBE_FAIL: SBI TIME unavailable\n");
    halt();
  }
  arm_timer();
  asm volatile("csrs sie, %0; csrsi sstatus, 2" : : "r"(1UL << 5) : "memory");
  for (;;)
    asm volatile("wfi");
}
