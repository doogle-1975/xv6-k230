// A scripted SDHCI bus: protocol expectations, FIFO accounting and fault injection.
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "platform/k230/sd_pio.h"

struct model {
  uchar regs[256], written[512];
  uint64 ticks;
  uint commands[64], ncommands, power_attempts, fifo_words, lba;
  const char *fault;
};

static void store(struct model *m, uint off, uint width, uint value)
{
  for (uint i = 0; i < width; i++)
    m->regs[off + i] = value >> (i * 8);
}
static uint load(struct model *m, uint off, uint width)
{
  uint value = 0;
  for (uint i = 0; i < width; i++)
    value |= (uint)m->regs[off + i] << (i * 8);
  return value;
}
static int is(struct model *m, const char *fault)
{
  return m->fault && strcmp(m->fault, fault) == 0;
}
static uint readreg(void *ctx, uint off, uint width)
{
  struct model *m = ctx;
  assert((width == 1 || width == 2 || width == 4) && off % width == 0);
  assert(off + width <= sizeof(m->regs));
  if (off == 0x20) {
    assert(width == 4 && m->fifo_words < 128);
    uint word = 0;
    for (uint j = 0; j < 4; j++)
      word |= ((m->fifo_words * 4 + j + (m->lba ^ (m->lba >> 8)) * 7) & 255) << (j * 8);
    if (++m->fifo_words == 128) {
      store(m, 0x24, 4, 0x1f70000);
      if (!is(m, "data-completion-timeout"))
        store(m, 0x30, 4, load(m, 0x30, 4) | 2);
      if (is(m, "data-completion-crc"))
        store(m, 0x30, 4, load(m, 0x30, 4) | 0x208000);
    }
    return word;
  }
  return load(m, off, width);
}
// SDHCI 136-bit response registers, with the CRC byte stripped by hardware.
static void response136(struct model *m, const uint words[4])
{
  for (uint i = 0; i < 4; i++) {
    uint value = words[i] >> 8;
    if (i)
      value |= words[i - 1] << 24;
    store(m, 0x10 + (3 - i) * 4, 4, value);
  }
}
static void writereg(void *ctx, uint off, uint width, uint value)
{
  struct model *m = ctx;
  assert((width == 1 || width == 2 || width == 4) && off % width == 0);
  assert(off + width <= sizeof(m->regs));
  if (off == 0x30) {
    assert(width == 4);
    store(m, off, 4, load(m, off, 4) & ~value);
    return;
  }
  if (off == 0x2f) {
    assert(width == 1 && value == 6); // preserve supply/platform setup.
    store(m, off, 1, is(m, "reset-timeout") ? value : 0);
    return;
  }
  if (off == 0x2c) {
    assert(width == 2);
    store(m, off, 2, value && !is(m, "clock-timeout") ? value | 2 : value & ~2U);
    return;
  }
  if (off == 0x20) {
    assert(width == 4 && m->fifo_words < 128 && m->commands[m->ncommands-1] == 24);
    for (uint j = 0; j < 4; j++)
      m->written[m->fifo_words * 4 + j] = value >> (j * 8);
    if (++m->fifo_words == 128) {
      store(m, 0x24, 4, 0x1f70000);
      if (!is(m, "write-completion-timeout"))
        store(m, 0x30, 4, load(m, 0x30, 4) | 2);
      if (is(m, "write-completion-crc"))
        store(m, 0x30, 4, load(m, 0x30, 4) | 0x208000);
    }
    return;
  }
  if (off == 0x38)
    assert(width == 4 && value == 0); // never unmask external interrupts.
  if (off == 0x0c)
    assert(width == 2 && (value == 0 || value == 2 || value == 0x12)); // never DMA/multi.
  store(m, off, width, value);
  if (off != 0x0e)
    return;
  assert(width == 2);
  uint cmd = value >> 8;
  uint arg = load(m, 8, 4);
  assert(m->ncommands < 64);
  m->commands[m->ncommands++] = cmd;
  uint flags = value & 255;
  switch (cmd) {
  case 0: assert(flags == 0 && arg == 0); break;
  case 2: case 9: assert(flags == 9); break;
  case 41: assert(flags == 2 && arg == 0x40300000); break;
  case 7: assert(flags == 27 && arg == 0xaaaa0000); break;
  case 3: case 8: case 13: case 55: assert(flags == 26); break;
  case 17: case 24:
    assert(flags == 58 && load(m, 0x04, 2) == 512 && load(m, 0x06, 2) == 1);
    assert(load(m, 0x0c, 2) == (cmd == 17 ? 0x12 : 2));
    break;
  default: assert(!"An unsupported command was issued");
  }
  store(m, 0x10, 4, 0);
  store(m, 0x30, 4, 1);
  if (cmd == 8) {
    store(m, 0x10, 4, is(m, "bad-cmd8") ? 0x1ab : 0x1aa);
    if (is(m, "command-timeout"))
      store(m, 0x30, 4, 0);
    if (is(m, "command-crc"))
      store(m, 0x30, 4, 0x28000);
  } else if (cmd == 55) {
    store(m, 0x10, 4, is(m, "app-rejected") ? 0 : 0x20);
  } else if (cmd == 41) {
    ++m->power_attempts;
    // The power-up timeout case jumps the test clock without an unbounded log.
    store(m, 0x10, 4, m->power_attempts < 2 || is(m, "power-timeout") ?
          0x40300000 : is(m, "sdsc") ? 0x80300000 : 0xc0300000);
    if (is(m, "power-timeout"))
      m->ticks += 1500000;
  } else if (cmd == 2) {
    uint cid[] = {0x03534453, 0x4b333247, 0x80123456, 0x7801ab00};
    response136(m, cid);
  } else if (cmd == 3) {
    store(m, 0x10, 4, is(m, "bad-rca") ? 0 : 0xaaaa0000);
  } else if (cmd == 9) {
    uint csd[] = {0x400e0032, 0x5b590000, 0xefff7f80, 0x0a400000};
    if (is(m, "bad-csd"))
      csd[0] = 0;
    response136(m, csd);
  } else if (cmd == 7) {
    if (!is(m, "busy-timeout"))
      store(m, 0x30, 4, 3);
    if (is(m, "r1-error"))
      store(m, 0x10, 4, 0x40000000);
  } else if (cmd == 13) {
    store(m, 0x10, 4, is(m, "bad-card-state") ? 0x700 :
          is(m, "programming-timeout") ? 0xe00 : 0x900);
    if (is(m, "programming-timeout"))
      m->ticks += 500000;
  } else if (cmd == 24) {
    m->fifo_words = 0;
    m->lba = arg;
    store(m, 0x30, 4, is(m, "write-buffer-timeout") ? 1 : 0x11);
    store(m, 0x24, 4, 0x1f70400);
  } else if (cmd == 17) {
    m->fifo_words = 0;
    m->lba = arg;
    store(m, 0x30, 4, is(m, "buffer-timeout") ? 1 : 0x21);
    store(m, 0x24, 4, 0x1f70800);
    if (is(m, "data-crc"))
      store(m, 0x30, 4, 0x208021);
  }
}
static uint64 now(void *ctx)
{
  struct model *m = ctx;
  m->ticks += 1000;
  return m->ticks;
}
static void setup(struct model *m, struct sd_pio *h, const char *fault)
{
  memset(m, 0, sizeof(*m));
  memset(h, 0, sizeof(*h));
  m->fault = fault;
  store(m, 0xfe, 2, is(m, "missing-host") ? 0xffff : 5);
  store(m, 0x40, 4, is(m, "no-3v3") ? 0x266a6481 : 0x276a6481);
  store(m, 0x24, 4, is(m, "inhibit-timeout") ? 0x1f70003 : 0x1f70000);
  h->ctx = m;
  h->read = readreg;
  h->write = writereg;
  h->now = now;
  h->timebase = 1000000;
}
int main(void)
{
  struct model m;
  struct sd_pio h;
  uchar data[512];
  setup(&m, &h, 0);
  assert(sd_pio_init(&h) == 0);
  uint expected[] = {0, 8, 55, 41, 55, 41, 2, 3, 9, 7, 13};
  assert(m.ncommands == sizeof(expected) / sizeof(expected[0]));
  assert(memcmp(m.commands, expected, sizeof(expected)) == 0);
  assert(h.sectors == 62914560 && h.rca == 0xaaaa0000);
  assert(h.cid[0] == 0x03534453 && h.cid[3] == 0x7801ab00);
  for (uint pass = 0; pass < 3; pass++) {
    uint lba = pass == 1 ? 0x800 : 0;
    assert(sd_pio_read(&h, lba, data) == 0);
    for (uint i = 0; i < sizeof(data); i++)
      assert(data[i] == (uchar)(i + (lba ^ (lba >> 8)) * 7));
    assert(m.lba == lba); // SDHC arguments are LBAs, never byte offsets.
    assert(m.fifo_words == 128);
  }
  assert(sd_crc32((const uchar *)"123456789", 9) == 0xcbf43926);
  uint before = m.ncommands;
  assert(sd_pio_read(&h, h.sectors, data) == -1 && m.ncommands == before);
  puts("PASS: identification, response136, capacity, three PIO reads, CRC, bounds");
  const char *faults[] = {"missing-host", "no-3v3", "reset-timeout", "clock-timeout",
    "inhibit-timeout", "command-timeout", "command-crc", "bad-cmd8", "app-rejected",
    "power-timeout", "sdsc", "bad-rca", "bad-csd", "busy-timeout", "r1-error",
    "bad-card-state"};
  for (uint i = 0; i < sizeof(faults) / sizeof(faults[0]); i++) {
    setup(&m, &h, faults[i]);
    assert(sd_pio_init(&h) == -1 && !h.ready);
    printf("PASS: %s -> %s\n", faults[i], h.stage);
  }
  const char *read_faults[] = {"buffer-timeout", "data-crc", "data-completion-timeout",
                             "data-completion-crc"};
  for (uint i = 0; i < sizeof(read_faults) / sizeof(read_faults[0]); i++) {
    setup(&m, &h, 0);
    assert(sd_pio_init(&h) == 0);
    m.fault = read_faults[i];
    assert(sd_pio_read(&h, 0, data) == -1 && !h.ready);
    printf("PASS: %s -> %s\n", m.fault, h.stage);
  }
  setup(&m, &h, 0);
  assert(sd_pio_init(&h) == 0);
  before = m.ncommands;
  assert(sd_pio_write(&h, 0x40000, data) == -1 && m.ncommands == before);
  setup(&m, &h, 0);
  assert(sd_pio_init(&h) == 0 && sd_pio_transfer_clock(&h) == 0);
  assert(sd_pio_allow_writes(&h, 0x40000, 4000) == 0);
  for (uint i = 0; i < 512; i++) data[i] = (uchar)(i * 13 + 7);
  assert(sd_pio_write(&h, 0x40000 + 3999, data) == 0);
  assert(m.lba == 0x40000 + 3999 && m.fifo_words == 128);
  assert(memcmp(data, m.written, 512) == 0);
  before = m.ncommands;
  assert(sd_pio_write(&h, 0x40000 + 4000, data) == -1 && m.ncommands == before);
  puts("PASS: default read-only, transfer clock, bounded CMD24 FIFO and completion");
  const char *write_faults[] = {"write-buffer-timeout", "write-completion-timeout",
                              "write-completion-crc", "programming-timeout"};
  for (uint i = 0; i < sizeof(write_faults)/sizeof(write_faults[0]); i++) {
    setup(&m, &h, 0);
    assert(sd_pio_init(&h) == 0 && sd_pio_allow_writes(&h, 0x40000, 4000) == 0);
    m.fault = write_faults[i];
    assert(sd_pio_write(&h, 0x40000, data) == -1 && !h.ready && !h.write_count);
    printf("PASS: %s -> %s\n", m.fault, h.stage);
  }
  const uint64 invalid[][2] = {{0,1},{0x40000,~0UL},{62914560-33,1}};
  for (uint i = 0; i < 3; i++) {
    setup(&m, &h, 0);
    assert(sd_pio_init(&h) == 0);
    assert(sd_pio_allow_writes(&h, invalid[i][0], invalid[i][1]) == -1);
  }
  puts("PASS: GPT metadata and overflowing write windows refused");
  return 0;
}
