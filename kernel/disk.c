#include "types.h"
#include "param.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "fs.h"
#include "buf.h"
#include "riscv.h"
#include "defs.h"

#ifdef K230_SD_ROOT
#include "platform/k230/sd_disk.h"
void diskinit(void) { k230_sd_diskinit(); }
void diskrw(struct buf *b, int write) { k230_sd_diskrw(b, write); }
#elif defined(K230)
extern uchar ramdisk_start[], ramdisk_end[];

void
diskinit(void)
{
  if (ramdisk_end - ramdisk_start != (uint64)FSSIZE * BSIZE)
    panic("ramdisk size");
  printk("k230: RAM disk %d blocks (volatile)\n", FSSIZE);
}

void
diskrw(struct buf *b, int write)
{
  if (!holdingsleep(&b->lock) || b->dev != ROOTDEV || b->blockno >= FSSIZE)
    panic("ramdisk request");
  // The buffer cache's sleeplock serializes all accesses to a given block.
  uchar *data = ramdisk_start + (uint64)b->blockno * BSIZE;
  if (write)
    memmove(data, b->data, BSIZE);
  else
    memmove(b->data, data, BSIZE);
}
#else
void
diskinit(void)
{
  virtio_disk_init();
}

void
diskrw(struct buf *b, int write)
{
  virtio_disk_rw(b, write);
}
#endif
