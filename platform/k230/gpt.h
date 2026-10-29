#ifndef K230_GPT_H
#define K230_GPT_H
#include "sd_pio.h"

struct sd_partition {
  uint64 first, last;
  uchar guid[16], disk_guid[16];
  uint primary_crc, backup_crc, array_crc;
};
// Narrow contract: GPT v1, 128-byte entries, <=128 entries, partition 2 named
// rootfs with Linux-data type and no attributes; both GPT copies must agree.
int gpt_rootfs(int (*read)(void *, uint64, uchar *), void *ctx, uint64 sectors,
               struct sd_partition *out, const char **error);
#endif
