#ifndef K230_SD_PIO_H
#define K230_SD_PIO_H

#include "kernel/types.h"

// Single-owner polling SDHC. Writes remain disabled until the caller verifies
// the card, GPT and filesystem, then explicitly opens a bounded sector window.
struct sd_pio {
  void *ctx;
  uint (*read)(void *, uint offset, uint width);
  void (*write)(void *, uint offset, uint width, uint value);
  uint64 (*now)(void *);
  void (*trace)(void *, uint cmd, uint arg, uint response, uint status);
  uint64 timebase;
  uint64 sectors;
  uint64 write_first, write_count;
  uint cid[4], csd[4], rca, ocr;
  uint response[4];
  const char *stage;
  uint last_cmd, last_arg, last_status, last_present;
  int ready;
};

int sd_pio_init(struct sd_pio *);
int sd_pio_read(struct sd_pio *, uint64 lba, uchar sector[512]);
int sd_pio_allow_writes(struct sd_pio *, uint64 first, uint64 count);
int sd_pio_write(struct sd_pio *, uint64 lba, const uchar sector[512]);
int sd_pio_transfer_clock(struct sd_pio *);
uint sd_crc32(const uchar *, uint length);
#endif
