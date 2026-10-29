#include "platform/k230/sd_pio.h"
#include "platform/k230/gpt.h"

#define SD1 0x91581000UL
#ifdef SD_PROBE_QEMU
#define PROBE_TIMEBASE 10000000
#define EXPECT_CID0 0xaa585951U
#define EXPECT_CID1 0x454d5521U
#define EXPECT_LBA0 0x3b940a43U
#define EXPECT_LBA2048 0x2e8bfe0eU
#else
#define PROBE_TIMEBASE 27000000
#define EXPECT_CID0 0x03534453U
#define EXPECT_CID1 0x4b333247U
#define EXPECT_LBA0 0x53d7c6beU
#define EXPECT_LBA2048 0x8538e7d5U
#endif
static struct sd_pio host;
static uchar sector[512];
static uint commands;

static void fence(void) { asm volatile("fence iorw, iorw" ::: "memory"); }
static void putc(char c)
{
  volatile uint *uart = (volatile uint *)0x91400000UL;
  while (!(uart[5] & 0x20))
    ;
  fence();
  uart[0] = (uchar)c;
  fence();
}
static void puts(const char *s)
{
  while (*s) {
    if (*s == '\n')
      putc('\r');
    putc(*s++);
  }
}
static void hex(uint64 n)
{
  const char *digits = "0123456789abcdef";
  puts("0x");
  for (int i = 60; i >= 0; i -= 4)
    putc(digits[(n >> i) & 15]);
}
static void halt(void) __attribute__((noreturn));
static void halt(void)
{
  for (;;)
    asm volatile("wfi");
}
void probe_handle_trap(uint64 cause, uint64 epc, uint64 value)
{
  puts("SD_PROBE_TRAP scause="); hex(cause);
  puts(" sepc="); hex(epc);
  puts(" stval="); hex(value); puts("\n");
  halt();
}
static uint readreg(void *ctx, uint offset, uint width)
{
  (void)ctx;
  fence();
  uint value;
  if (width == 1)
    value = *(volatile uchar *)(SD1 + offset);
  else if (width == 2)
    value = *(volatile ushort *)(SD1 + offset);
  else
    value = *(volatile uint *)(SD1 + offset);
  fence();
  return value;
}
static void writereg(void *ctx, uint offset, uint width, uint value)
{
  (void)ctx;
  fence();
  if (width == 1)
    *(volatile uchar *)(SD1 + offset) = value;
  else if (width == 2)
    *(volatile ushort *)(SD1 + offset) = value;
  else
    *(volatile uint *)(SD1 + offset) = value;
  fence();
}
static uint64 now(void *ctx)
{
  (void)ctx;
  uint64 value;
  asm volatile("rdtime %0" : "=r"(value));
  return value;
}
static void trace(void *ctx, uint cmd, uint arg, uint response, uint status)
{
  (void)ctx;
  // Limit repeated ACMD41 logging without obscuring later identification.
  commands++;
  if ((cmd == 41 || cmd == 55) && commands > 12)
    return;
  puts("sd: CMD="); hex(cmd); puts(" arg="); hex(arg);
  puts(" resp="); hex(response); puts(" status="); hex(status); puts("\n");
}
static void fail(void) __attribute__((noreturn));
static void fail(void)
{
  puts("SD_PROBE_FAIL stage="); puts(host.stage);
  puts(" cmd="); hex(host.last_cmd); puts(" arg="); hex(host.last_arg);
  puts(" status="); hex(host.last_status); puts(" present="); hex(host.last_present);
  puts(" response="); hex(host.response[0]); puts("\n");
  halt();
}
static void dump(uint offset, uint width)
{
  puts("sd: reg="); hex(offset); puts(" value="); hex(readreg(0, offset, width)); puts("\n");
}
static void readcheck(uint lba, uint expected)
{
  if (sd_pio_read(&host, lba, sector))
    fail();
  uint crc = sd_crc32(sector, 512);
  puts("sd: LBA="); hex(lba); puts(" crc32="); hex(crc);
  puts(" expected="); hex(expected); puts("\n");
  if (crc != expected) {
#ifdef SD_PROBE_QEMU
    puts("SD_PROBE_FAIL sector differs from synthetic image oracle\n");
#else
    puts("SD_PROBE_FAIL sector differs from U-Boot preflight\n");
#endif
    halt();
  }
  if (lba == 0) {
    puts("sd: MBR signature="); hex(sector[510] | ((uint)sector[511] << 8));
    puts(" partition0 type="); hex(sector[450]); puts("\n");
    if (sector[510] != 0x55 || sector[511] != 0xaa || sector[450] != 0xee) {
      puts("SD_PROBE_FAIL expected protective GPT MBR\n");
      halt();
    }
  }
}
#ifndef SD_PROBE_QEMU
static int gptread(void *ctx, uint64 lba, uchar *data)
{
  return sd_pio_read(ctx, lba, data);
}
#endif
void probe_main(uint64 hart, uint64 dtb)
{
#ifdef SD_PROBE_QEMU
  puts("K230_SD_MODEL_PROBE\nhart="); hex(hart);
#else
  puts("K230_SD_READONLY_PROBE\nhart="); hex(hart);
#endif
  puts(" dtb="); hex(dtb); puts(" controller="); hex(SD1); puts("\n");
#ifdef SD_PROBE_QEMU
  puts("Model fixture: synthetic SDHC; board PHY/clock timing is not simulated.\n");
#else
  puts("Prerequisite: U-Boot mmc dev 1 / mmc info; inherited clocks/pins/3.3V.\n");
#endif
  dump(0xfe, 2); dump(0x40, 4); dump(0x44, 4);
  dump(0x24, 4); dump(0x28, 1); dump(0x29, 1); dump(0x2c, 2); dump(0x3e, 2);
  host.read = readreg;
  host.write = writereg;
  host.now = now;
  host.trace = trace;
  host.timebase = PROBE_TIMEBASE;
  if (sd_pio_init(&host))
    fail();
  puts("sd: OCR="); hex(host.ocr); puts(" RCA="); hex(host.rca);
  puts(" sectors="); hex(host.sectors); puts("\nCID=");
  for (uint i = 0; i < 4; i++) { hex(host.cid[i]); putc(' '); }
  puts("\nCSD=");
  for (uint i = 0; i < 4; i++) { hex(host.csd[i]); putc(' '); }
  puts("\nproduct=");
  putc(host.cid[0]);
  for (int i = 24; i >= 0; i -= 8)
    putc(host.cid[1] >> i);
  puts("\n");
  if (host.cid[0] != EXPECT_CID0 || host.cid[1] != EXPECT_CID1) {
#ifdef SD_PROBE_QEMU
    puts("SD_PROBE_FAIL CID differs from selected platform fixture\n");
#else
    puts("SD_PROBE_FAIL expected manufacturer 03 / OEM SD / product SK32G\n");
#endif
    halt();
  }
  // Freeze the two independent board-side preflight observations for this card.
  readcheck(0, EXPECT_LBA0);
  readcheck(0x800, EXPECT_LBA2048);
  readcheck(0, EXPECT_LBA0);
#ifdef SD_PROBE_QEMU
  puts("SD_READONLY_MODEL_PASS (synthetic card image)\n");
#else
  struct sd_partition part;
  const char *error;
  host.trace = 0; // GPT reads are summarized by CRC, not one line per command.
  if (gpt_rootfs(gptread, &host, host.sectors, &part, &error)) {
    puts("SD_GPT_FAIL "); puts(error); puts("\n");
    if (!host.ready)
      fail();
    halt();
  }
  puts("GPT rootfs first="); hex(part.first); puts(" last="); hex(part.last);
  puts(" primary CRC="); hex(part.primary_crc); puts(" backup CRC="); hex(part.backup_crc);
  puts(" array CRC="); hex(part.array_crc); puts("\nGUID=");
  for (uint i = 0; i < 16; i++) {
    const char *digits = "0123456789abcdef";
    putc(digits[part.guid[i] >> 4]); putc(digits[part.guid[i] & 15]);
  }
  puts("\nSD_GPT_READONLY_PASS (both GPT copies checked, no card-data writes)\n");
#endif
  halt();
}
