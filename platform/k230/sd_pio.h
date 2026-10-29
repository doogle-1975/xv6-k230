#ifndef K230_SD_PIO_H
#define K230_SD_PIO_H

#include "kernel/types.h"

// Single-owner, polling SDHC reader. The caller supplies a running monotonic
// clock and correct-width MMIO. This module has no card-data write API.
struct sd_pio {
  void *ctx;
  uint (*read)(void *, uint offset, uint width);
  void (*write)(void *, uint offset, uint width, uint value);
  uint64 (*now)(void *);
  void (*trace)(void *, uint cmd, uint arg, uint response, uint status);
  uint64 timebase;
  uint64 sectors;
  uint cid[4], csd[4], rca, ocr;
  uint response[4];
  const char *stage;
  uint last_cmd, last_arg, last_status, last_present;
  int ready;
};

int sd_pio_init(struct sd_pio *);
int sd_pio_read(struct sd_pio *, uint64 lba, uchar sector[512]);
uint sd_crc32(const uchar *, uint length);
#endif
