#include "kernel/types.h"
#include "kernel/riscv.h"
#include "kernel/memlayout.h"
#include "kernel/defs.h"
#include "board.h"

uint64 k230_boot_hart, k230_dtb, k230_timebase;
uint k230_plic_context;
struct k230_reserved_range k230_reserved[K230_MAX_RESERVED];
uint k230_reserved_count, k230_pool_pages;
static uint dtb_size, dtb_hash;
extern char end[];

static void
earlyputs(const char *s)
{
  volatile uint32 *uart = (volatile uint32 *)UART0;
  while (*s) {
    while (!(uart[5] & 0x20))
      ;
    uart[0] = *s++;
  }
}

static void
earlyhex(uint64 n)
{
  char buf[19] = "0x0000000000000000";
  for (int i = 0; i < 16; i++)
    buf[17 - i] = "0123456789abcdef"[(n >> (i * 4)) & 15];
  earlyputs(buf);
}

static void __attribute__((noreturn))
bootfail(char *reason)
{
  earlyputs("k230 boot failure: ");
  earlyputs(reason);
  earlyputs("\n");
  for (;;)
    asm volatile("wfi");
}

void
k230_early_trap(uint64 cause, uint64 epc, uint64 value)
{
  earlyputs("k230 early trap scause=");
  earlyhex(cause);
  earlyputs(" sepc=");
  earlyhex(epc);
  earlyputs(" stval=");
  earlyhex(value);
  bootfail("unexpected exception before kernel vectors");
}

static uint
be32(const uchar *p)
{
  return ((uint)p[0] << 24) | ((uint)p[1] << 16) | ((uint)p[2] << 8) | p[3];
}

static uint64
be64(const uchar *p)
{
  return ((uint64)be32(p) << 32) | be32(p + 4);
}

static int
same(const char *a, const char *b)
{
  while (*a && *a == *b)
    a++, b++;
  return *a == *b;
}

static int
stringlist(const uchar *p, uint size, const char *s)
{
  for (uint i = 0; i < size;) {
    uint j = i;
    while (j < size && p[j])
      j++;
    if (j == size)
      bootfail("unterminated DTB string property");
    if (same((const char *)p + i, s))
      return 1;
    i = j + 1;
  }
  return 0;
}

static int
overlaps(uint64 base, uint64 size, uint64 lo, uint64 hi)
{
  if (size > ~base)
    bootfail("DTB address overflow");
  return size && base < hi && base + size > lo;
}

static void
reserve(uint64 base, uint64 bytes)
{
  if (!overlaps(base, bytes, KERNBASE, PHYSTOP))
    return;
  if (overlaps(base, bytes, KERNBASE, (uint64)end))
    bootfail("DTB reservation overlaps kernel image");
  uint64 lo = PGROUNDDOWN(base);
  uint64 hi = base + bytes;
  if (hi > PHYSTOP)
    hi = PHYSTOP;
  hi = PGROUNDUP(hi);
  // Merge here as well as at the end, so repeated overlapping descriptions
  // don't consume slots. All stored intervals are inside the fixed pool.
  for (uint i = 0; i < k230_reserved_count;) {
    struct k230_reserved_range r = k230_reserved[i];
    if (lo <= r.end && hi >= r.start) {
      if (r.start < lo)
        lo = r.start;
      if (r.end > hi)
        hi = r.end;
      k230_reserved[i] = k230_reserved[--k230_reserved_count];
      i = 0;
    } else
      i++;
  }
  if (k230_reserved_count == K230_MAX_RESERVED)
    bootfail("too many DTB reserved ranges");
  k230_reserved[k230_reserved_count++] = (struct k230_reserved_range){lo, hi};
}

int
k230_page_reserved(uint64 pa)
{
  for (uint i = 0; i < k230_reserved_count; i++)
    if (pa >= k230_reserved[i].start && pa < k230_reserved[i].end)
      return 1;
  return 0;
}

static uint
hash_dtb(void)
{
  const uchar *p = (const uchar *)k230_dtb;
  uint hash = 2166136261U;
  for (uint i = 0; i < dtb_size; i++)
    hash = (hash ^ p[i]) * 16777619U;
  return hash;
}

void
k230_check_dtb(void)
{
  if (hash_dtb() != dtb_hash)
    panic("DTB overwritten during page allocator initialization");
}

struct node {
  const char *name;
  const uchar *reg;
  const uchar *irqs;
  uint reglen, ac, sc, phandle;
  uint irqsize;
  int cpu, memory, plic, dynamic;
};

// Deliberately narrow boot contract: 64-bit fixed RAM/reserved ranges, one
// active CPU and one K230 PLIC. Exclude reservations before freeing pages.
static void
read_dtb(uint64 address)
{
  const uchar *fdt = (const uchar *)address;
  if (!address || (address & 7) || be32(fdt) != 0xd00dfeed)
    bootfail("missing or invalid DTB");
  uint total = be32(fdt + 4), off = be32(fdt + 8), strings = be32(fdt + 12);
  uint rsv = be32(fdt + 16), strsize = be32(fdt + 32), size = be32(fdt + 36);
  if (be32(fdt + 20) != 17 || be32(fdt + 24) > 17)
    bootfail("unsupported DTB version");
  if (total < 40 || total > 2 * 1024 * 1024 || off < 40 || off > total || (off & 3) ||
      size > total - off || strings > total || strsize > total - strings ||
      rsv < 40 || rsv > total || (rsv & 7))
    bootfail("invalid DTB bounds");
  reserve(address, total);
  for (;;) {
    if (total - rsv < 16)
      bootfail("unterminated DTB reserve map");
    uint64 base = be64(fdt + rsv), bytes = be64(fdt + rsv + 8);
    if (!base && !bytes)
      break;
    reserve(base, bytes);
    rsv += 16;
  }

  struct node stack[16];
  int depth = -1, memory_ok = 0, ended = 0;
  uint cpu_intc = 0, active_cpus = 0, irqsize = 0, plics = 0;
  const uchar *irqs = 0;
  const uchar *p = fdt + off, *limit = p + size;
  while (limit - p >= 4) {
    uint token = be32(p);
    p += 4;
    if (token == 1) { // FDT_BEGIN_NODE
      if (++depth >= (int)(sizeof(stack) / sizeof(stack[0])))
        bootfail("DTB nesting too deep");
      memset(&stack[depth], 0, sizeof(stack[depth]));
      stack[depth].ac = 2;
      stack[depth].sc = 1;
      stack[depth].name = (const char *)p;
      while (p < limit && *p)
        p++;
      if (p == limit)
        bootfail("unterminated DTB node");
      p = fdt + (((p + 1 - fdt) + 3) & ~3UL);
    } else if (token == 3) { // FDT_PROP
      if (depth < 0 || limit - p < 8)
        bootfail("invalid DTB property");
      uint len = be32(p), nameoff = be32(p + 4);
      p += 8;
      if (len > (uint64)(limit - p) || nameoff >= strsize)
        bootfail("invalid DTB property bounds");
      const char *name = (const char *)fdt + strings + nameoff;
      uint k = nameoff;
      while (k < strsize && fdt[strings + k])
        k++;
      if (k == strsize)
        bootfail("unterminated DTB property name");
      struct node *n = &stack[depth];
      if (same(name, "#address-cells") && len == 4)
        n->ac = be32(p);
      else if (same(name, "#size-cells") && len == 4)
        n->sc = be32(p);
      else if (same(name, "device_type")) {
        n->cpu = stringlist(p, len, "cpu");
        n->memory = stringlist(p, len, "memory");
      } else if (same(name, "reg")) {
        n->reg = p;
        n->reglen = len;
      } else if (same(name, "phandle") && len == 4)
        n->phandle = be32(p);
      else if (same(name, "compatible"))
        n->plic = stringlist(p, len, "thead,c900-plic") ||
                  stringlist(p, len, "canaan,k230-plic");
      else if (same(name, "timebase-frequency") && same(n->name, "cpus") && len == 4)
        k230_timebase = be32(p);
      else if (same(name, "interrupts-extended")) {
        n->irqs = p;
        n->irqsize = len;
      } else if (same(name, "size"))
        n->dynamic = 1;
      else if (same(n->name, "reserved-memory") && same(name, "ranges") && len)
        bootfail("translated reserved memory is unsupported");
      p = fdt + (((p + len - fdt) + 3) & ~3UL);
    } else if (token == 2) { // FDT_END_NODE
      if (depth < 0)
        bootfail("unbalanced DTB");
      struct node *n = &stack[depth];
      struct node *parent = depth > 0 ? &stack[depth - 1] : 0;
      if (n->plic) {
        if (!parent || parent->ac != 2 || parent->sc != 2 || n->reglen != 16 ||
            be64(n->reg) != PLIC || be64(n->reg + 8) < PLIC_SIZE)
          bootfail("unsupported DTB PLIC mapping");
        irqs = n->irqs;
        irqsize = n->irqsize;
        plics++;
      }
      if (n->cpu) {
        if (!parent || parent->ac != 1 || n->reglen != 4)
          bootfail("unsupported DTB CPU description");
        if (be32(n->reg) == k230_boot_hart)
          active_cpus++;
      }
      if (parent && parent->cpu && n->phandle && same(n->name, "interrupt-controller")) {
        if (parent->reglen == 4 && be32(parent->reg) == k230_boot_hart)
          cpu_intc = n->phandle;
      }
      int reserved = parent && same(parent->name, "reserved-memory");
      if (reserved && n->dynamic && !n->reg)
        bootfail("dynamic reserved memory needs a fixed placement");
      if (n->memory || (reserved && n->reg)) {
        if (!parent || parent->ac != 2 || parent->sc != 2 || !n->reglen || n->reglen % 16)
          bootfail("unsupported DTB memory description");
        for (uint i = 0; i < n->reglen; i += 16) {
          uint64 base = be64(n->reg + i), bytes = be64(n->reg + i + 8);
          if (bytes > ~base)
            bootfail("DTB memory overflow");
          if (n->memory && base <= KERNBASE && base + bytes >= PHYSTOP)
            memory_ok = 1;
          if (reserved)
            reserve(base, bytes);
        }
      }
      depth--;
    } else if (token == 9) { // FDT_END
      ended = depth == -1;
      break;
    } else if (token != 4) // FDT_NOP
      bootfail("invalid DTB token");
    if (p > limit)
      bootfail("invalid DTB alignment");
  }
  if (!ended || !memory_ok || active_cpus != 1 || !cpu_intc ||
      k230_timebase < 100 || plics != 1 || !irqs || irqsize % 8)
    bootfail("DTB lacks required RAM/CPU/timebase/PLIC properties");
  int found = 0;
  for (uint i = 0; i < irqsize; i += 8) {
    if (be32(irqs + i) == cpu_intc && be32(irqs + i + 4) == 9) {
      k230_plic_context = i / 8;
      found++;
    }
  }
  if (found != 1 || k230_plic_context >= 2)
    bootfail("unsupported single-core PLIC context");
  for (uint i = 1; i < k230_reserved_count; i++) {
    struct k230_reserved_range r = k230_reserved[i];
    uint j = i;
    while (j && k230_reserved[j - 1].start > r.start) {
      k230_reserved[j] = k230_reserved[j - 1];
      j--;
    }
    k230_reserved[j] = r;
  }
  dtb_size = total;
  dtb_hash = hash_dtb();
}

struct sbi_ret { long error, value; };

static struct sbi_ret
sbicall(uint64 ext, uint64 fid, uint64 arg)
{
  register uint64 a0 asm("a0") = arg;
  register uint64 a1 asm("a1") = 0;
  register uint64 a6 asm("a6") = fid;
  register uint64 a7 asm("a7") = ext;
  asm volatile("ecall" : "+r"(a0), "+r"(a1) : "r"(a6), "r"(a7) : "memory");
  return (struct sbi_ret){(long)a0, (long)a1};
}

void
k230_timer_rearm(void)
{
  if (sbicall(0x54494d45, 0, r_time() + k230_timebase / 10).error)
    panic("SBI set_timer");
}

void
k230_start(uint64 hart, uint64 dtb)
{
  k230_boot_hart = hart;
  k230_dtb = dtb;
  if (r_satp())
    bootfail("entry requires bare satp");
  read_dtb(dtb);
  struct sbi_ret timer = sbicall(0x10, 3, 0x54494d45);
  if (timer.error || !timer.value)
    bootfail("SBI TIME extension required");
  extern void main(void);
  main();
  bootfail("kernel main returned");
}
