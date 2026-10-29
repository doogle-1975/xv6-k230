#include "sd_pio.h"
#include "gpt.h"
#include "sd_disk.h"
#include "kernel/param.h"
#include "kernel/memlayout.h"
#include "kernel/riscv.h"
#include "kernel/spinlock.h"
#include "kernel/sleeplock.h"
#include "kernel/fs.h"
#include "kernel/buf.h"
#include "kernel/defs.h"
#include "board.h"

static struct sd_pio host;
static struct sd_partition root;
static struct sleeplock lock;

static uint readreg(void *ctx, uint offset, uint width)
{
  (void)ctx;
  uint value;
  io_fence();
  if (width == 1) value = *(volatile uchar *)(SD1 + offset);
  else if (width == 2) value = *(volatile ushort *)(SD1 + offset);
  else value = *(volatile uint *)(SD1 + offset);
  io_fence();
  return value;
}
static void writereg(void *ctx, uint offset, uint width, uint value)
{
  (void)ctx;
  io_fence();
  if (width == 1) *(volatile uchar *)(SD1 + offset) = value;
  else if (width == 2) *(volatile ushort *)(SD1 + offset) = value;
  else *(volatile uint *)(SD1 + offset) = value;
  io_fence();
}
static uint64 now(void *ctx)
{
  (void)ctx;
  return r_time();
}
static int read_sector(void *ctx, uint64 lba, uchar *data)
{
  return sd_pio_read(ctx, lba, data);
}
static void failed(void) __attribute__((noreturn));
static void failed(void)
{
  printk("SD error: %s cmd=%d arg=0x%x status=0x%x present=0x%x\n",
         host.stage, host.last_cmd, host.last_arg, host.last_status, host.last_present);
  panic("SD PIO request failed");
}

void k230_sd_diskinit(void)
{
  static const uchar root_guid[16] = {
    0x72,0x94,0xa5,0xd6,0x01,0x11,0x0a,0x41,0x8c,0x0e,0x12,0xe7,0x00,0xb9,0x03,0xdd
  };
  host.read = readreg;
  host.write = writereg;
  host.now = now;
  host.timebase = k230_timebase;
  initsleeplock(&lock, "SD PIO");
  if (sd_pio_init(&host))
    failed();
  printk("k230: SD1 CID=%x/%x/%x/%x sectors=%ld\n",
         host.cid[0],host.cid[1],host.cid[2],host.cid[3],host.sectors);
#ifdef K230_SD_PORTABLE
  // SDHC initialization, the SD1 controller, GPT identity, filesystem geometry
  // and the write window remain mandatory. Card CID is informational here.
  if (host.sectors < 0x40000 + FSSIZE * 2 + 34)
    panic("SD portable card too small");
#elif defined(K230_SD_MODEL)
  if (host.cid[0] != 0xaa585951 || host.cid[1] != 0x454d5521 || host.sectors != 8388608)
    panic("SD model card identity mismatch");
#else
  if (host.cid[0] != 0x03534453 || host.cid[1] != 0x4b333247 ||
      host.cid[2] != 0x8522c6a0 || host.cid[3] != 0x42019700 || host.sectors != 62333952)
    panic("SD card identity mismatch");
#endif
  const char *error;
  if (gpt_rootfs(read_sector, &host, host.sectors, &root, &error)) {
    printk("GPT rejected: %s\n", error);
    panic("SD root GPT");
  }
  if (root.first != 0x40000 || root.last - root.first + 1 < FSSIZE * 2 ||
      memcmp(root.guid, root_guid, 16))
    panic("SD root partition identity mismatch");
#if !defined(K230_SD_MODEL) && !defined(K230_SD_PORTABLE)
  if (root.last != 0x3b6b1af)
    panic("SD root partition endpoint mismatch");
#endif
  uchar data[BSIZE];
  struct superblock sb;
  if (sd_pio_read(&host, root.first + 2, data) ||
      sd_pio_read(&host, root.first + 3, data + 512))
    failed();
  memmove(&sb, data, sizeof(sb));
  uint64 inodes = (uint64)sb.ninodes / IPB + 1;
  uint64 bmaps = (uint64)sb.size / BPB + 1;
  if (sb.magic != FSMAGIC || sb.size != FSSIZE || !sb.ninodes || sb.ninodes > 65535 ||
      sb.nlog != LOGBLOCKS + 1 || sb.logstart != 2 || sb.inodestart != 2 + sb.nlog ||
      sb.bmapstart != sb.inodestart + inodes || sb.bmapstart + bmaps >= FSSIZE ||
      sb.nblocks != FSSIZE - sb.bmapstart - bmaps)
    panic("SD root requires a valid xv6 filesystem image");
  if (sd_pio_transfer_clock(&host) || sd_pio_allow_writes(&host, root.first, FSSIZE * 2))
    failed();
  printk("k230: SD root GPT p2=[0x%lx,0x%lx] fs=%d blocks write-window=%d sectors clock-div=8\n",
         root.first, root.last, FSSIZE, FSSIZE * 2);
}

void k230_sd_diskrw(struct buf *b, int write)
{
  if (!holdingsleep(&b->lock) || b->dev != ROOTDEV || b->blockno >= FSSIZE)
    panic("SD buffer request bounds");
  acquiresleep(&lock);
  uint64 lba = root.first + (uint64)b->blockno * 2;
  for (uint i = 0; i < 2; i++) {
    int result = write ? sd_pio_write(&host, lba + i, b->data + i * 512) :
                         sd_pio_read(&host, lba + i, b->data + i * 512);
    if (result)
      failed();
  }
  releasesleep(&lock);
}
