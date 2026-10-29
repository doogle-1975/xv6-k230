// SDHCI register/protocol facts: K230 TRM 12.4 and the SDK platform drivers.
// Independent PIO implementation; clocks/pinmux/3.3 V supply are prerequisites.
#include "sd_pio.h"

#define BLOCK_SIZE 0x04
#define BLOCK_COUNT 0x06
#define ARGUMENT 0x08
#define TRANSFER 0x0c
#define COMMAND 0x0e
#define RESPONSE 0x10
#define BUFFER 0x20
#define PRESENT 0x24
#define HOST 0x28
#define POWER 0x29
#define CLOCK 0x2c
#define TIMEOUT 0x2e
#define RESET 0x2f
#define STATUS 0x30
#define STATUS_ENABLE 0x34
#define SIGNAL_ENABLE 0x38
#define HOST2 0x3e
#define CAPS 0x40
#define VERSION 0xfe
#define CMD_DONE 1U
#define DATA_DONE 2U
#define READ_READY 0x20U
#define ERROR 0xffff8000U
#define R1_ERRORS 0xfdffe008U
#define RESP_NONE 0U
#define RESP_LONG 1U
#define RESP_SHORT 2U
#define RESP_BUSY 3U
#define CHECK_CRC 8U
#define CHECK_INDEX 16U
#define HAS_DATA 32U

static uint rd(struct sd_pio *h, uint off, uint width)
{
  return h->read(h->ctx, off, width);
}

static void wr(struct sd_pio *h, uint off, uint width, uint val)
{
  h->write(h->ctx, off, width, val);
}

static int fail(struct sd_pio *h, const char *stage)
{
  h->stage = stage;
  h->last_status = rd(h, STATUS, 4);
  h->last_present = rd(h, PRESENT, 4);
  h->ready = 0;
  h->write_count = 0;
  return -1;
}

static int expired(struct sd_pio *h, uint64 start, uint milliseconds)
{
  return h->now(h->ctx) - start >= h->timebase * milliseconds / 1000;
}

static void delay(struct sd_pio *h, uint milliseconds)
{
  uint64 start = h->now(h->ctx);
  while (!expired(h, start, milliseconds))
    ;
}

static int wait_bits(struct sd_pio *h, uint reg, uint width, uint mask,
                     uint value, uint milliseconds, const char *stage)
{
  uint64 start = h->now(h->ctx);
  while ((rd(h, reg, width) & mask) != value)
    if (expired(h, start, milliseconds))
      return fail(h, stage);
  return 0;
}

// Single-block data commands only. CMD24 additionally requires a validated
// write window. No multi-block writes, erase or DMA paths.
static int command(struct sd_pio *h, uint cmd, uint arg)
{
  uint flags;
  switch (cmd) {
  case 0: flags = RESP_NONE; break;
  case 2: case 9: flags = RESP_LONG | CHECK_CRC; break;
  case 41: flags = RESP_SHORT; break; // R3 has neither CRC nor command index.
  case 7: flags = RESP_BUSY | CHECK_CRC | CHECK_INDEX; break;
  case 3: case 8: case 13: case 55:
    flags = RESP_SHORT | CHECK_CRC | CHECK_INDEX; break;
  case 24:
    if (!h->write_count || arg < h->write_first || arg - h->write_first >= h->write_count)
      return fail(h, "command outside write window");
    // fall through
  case 17: flags = RESP_SHORT | CHECK_CRC | CHECK_INDEX | HAS_DATA; break;
  default: return fail(h, "unsupported command");
  }
  h->last_cmd = cmd;
  h->last_arg = arg;
  for (uint i = 0; i < 4; i++)
    h->response[i] = 0;
  if (wait_bits(h, PRESENT, 4, 3, 0, 1000, "command inhibit"))
    return -1;
  wr(h, STATUS, 4, ~0U); // W1C; no read-modify-write on interrupt status.
  wr(h, TRANSFER, 2, 0);
  if (cmd == 17 || cmd == 24) {
    wr(h, BLOCK_SIZE, 2, 512);
    wr(h, BLOCK_COUNT, 2, 1);
    wr(h, TRANSFER, 2, cmd == 17 ? 0x12 : 2); // block count, no DMA/auto CMD.
  }
  wr(h, ARGUMENT, 4, arg);
  wr(h, COMMAND, 2, (cmd << 8) | flags);
  uint64 start = h->now(h->ctx);
  uint status;
  for (;;) {
    status = rd(h, STATUS, 4);
    if (status & ERROR)
      return fail(h, "command status");
    if (status & CMD_DONE)
      break;
    if (expired(h, start, 1000))
      return fail(h, "command timeout");
  }
  if ((flags & 3) == RESP_LONG) {
    // SDHCI drops the R2 CRC byte: normalize to bits 127..0 (low byte zero).
    for (uint i = 0; i < 4; i++) {
      uint offset = RESPONSE + (3 - i) * 4;
      h->response[i] = rd(h, offset, 4) << 8;
      if (i != 3)
        h->response[i] |= rd(h, offset - 1, 1);
    }
  } else if (flags & 3)
    h->response[0] = rd(h, RESPONSE, 4);
  wr(h, STATUS, 4, CMD_DONE);
  if (h->trace)
    h->trace(h->ctx, cmd, arg, h->response[0], status);
  if (cmd == 7) {
    start = h->now(h->ctx);
    while (!(rd(h, STATUS, 4) & DATA_DONE)) {
      if (rd(h, STATUS, 4) & ERROR)
        return fail(h, "busy response status");
      if (expired(h, start, 1000))
        return fail(h, "busy response timeout");
    }
    wr(h, STATUS, 4, DATA_DONE);
  }
  if ((cmd == 7 || cmd == 13 || cmd == 17 || cmd == 24 || cmd == 55) &&
      (h->response[0] & R1_ERRORS))
    return fail(h, "card R1 error");
  return 0;
}

int sd_pio_init(struct sd_pio *h)
{
  h->ready = 0;
  h->sectors = 0;
  h->write_first = h->write_count = 0;
  h->rca = 0;
  h->stage = "initializing";
  if (!h->timebase || h->timebase > 1000000000UL)
    return fail(h, "invalid timebase");
  uint version = rd(h, VERSION, 2);
  uint caps = rd(h, CAPS, 4);
  if (version == 0xffff || (version & 0xff) < 2 || !caps || caps == ~0U)
    return fail(h, "SDHCI v3+ controller unavailable");
  if (!(caps & (1U << 24)))
    return fail(h, "controller lacks 3.3V support");
  // Reset only command/data state. Keep platform/PHY settings established by
  // the explicit U-Boot mmc1 preflight, and preserve the running supply.
  wr(h, SIGNAL_ENABLE, 4, 0);
  wr(h, RESET, 1, 6);
  if (wait_bits(h, RESET, 1, 6, 0, 100, "reset timeout"))
    return -1;
  wr(h, CLOCK, 2, 0);
  wr(h, HOST, 1, rd(h, HOST, 1) & ~0x3eU); // 1-bit, default speed, no ADMA.
  wr(h, HOST2, 2, rd(h, HOST2, 2) & ~0x80cfU); // no 1.8V/UHS/tuning/preset.
  wr(h, POWER, 1, 0x0f); // 3.3V + bus power.
  wr(h, TIMEOUT, 1, 0x0e);
  wr(h, STATUS_ENABLE, 4, 0x03ff0033U); // latch polled command/data/error status.
  wr(h, STATUS, 4, ~0U);
  // K230 SDK forces programmable clock mode. Encoded divisor 511 means /512;
  // <=400 kHz for an input <=200 MHz. No claim of an independently measured Hz.
  wr(h, CLOCK, 2, 0xff61);
  if (wait_bits(h, CLOCK, 2, 2, 2, 100, "clock timeout"))
    return -1;
  wr(h, CLOCK, 2, rd(h, CLOCK, 2) | 4);
  delay(h, 10);
  if (command(h, 0, 0) || command(h, 8, 0x1aa))
    return -1;
  if ((h->response[0] & 0xfff) != 0x1aa)
    return fail(h, "unsupported CMD8 response");
  uint64 start = h->now(h->ctx);
  for (;;) {
    if (command(h, 55, 0))
      return -1;
    if (!(h->response[0] & 0x20))
      return fail(h, "APP_CMD rejected");
    if (command(h, 41, 0x40300000))
      return -1;
    h->ocr = h->response[0];
    if (h->ocr & (1U << 31))
      break;
    if (expired(h, start, 3000))
      return fail(h, "ACMD41 power-up timeout");
    delay(h, 10);
  }
  if (!(h->ocr & (1U << 30)))
    return fail(h, "only SDHC/SDXC block addressing supported");
  if (command(h, 2, 0))
    return -1;
  for (uint i = 0; i < 4; i++)
    h->cid[i] = h->response[i];
  if (command(h, 3, 0))
    return -1;
  if ((h->response[0] & 0xe000) || !(h->response[0] >> 16))
    return fail(h, "invalid RCA response");
  h->rca = h->response[0] & 0xffff0000U;
  if (command(h, 9, h->rca))
    return -1;
  for (uint i = 0; i < 4; i++)
    h->csd[i] = h->response[i];
  if ((h->csd[0] >> 30) != 1)
    return fail(h, "unsupported CSD structure");
  uint csize = ((h->csd[1] & 0x3f) << 16) | (h->csd[2] >> 16);
  h->sectors = ((uint64)csize + 1) * 1024;
  if (command(h, 7, h->rca) || command(h, 13, h->rca))
    return -1;
  if ((h->response[0] & 0x1f00) != 0x900)
    return fail(h, "card not ready in transfer state");
  h->ready = 1;
  h->stage = "ready";
  return 0;
}

int sd_pio_read(struct sd_pio *h, uint64 lba, uchar sector[512])
{
  if (!h->ready || !sector || lba >= h->sectors || lba > 0xffffffffUL)
    return fail(h, "invalid read request");
  if (command(h, 17, (uint)lba))
    return -1;
  uint64 start = h->now(h->ctx);
  for (;;) {
    uint status = rd(h, STATUS, 4);
    if (status & ERROR)
      return fail(h, "PIO data status");
    if ((status & READ_READY) && (rd(h, PRESENT, 4) & (1U << 11)))
      break;
    if (expired(h, start, 1000))
      return fail(h, "PIO buffer timeout");
  }
  wr(h, STATUS, 4, READ_READY);
  for (uint i = 0; i < 512; i += 4) {
    uint word = rd(h, BUFFER, 4);
    for (uint j = 0; j < 4; j++)
      sector[i + j] = word >> (j * 8);
  }
  start = h->now(h->ctx);
  while (!(rd(h, STATUS, 4) & DATA_DONE)) {
    if (rd(h, STATUS, 4) & ERROR)
      return fail(h, "PIO completion status");
    if (expired(h, start, 1000))
      return fail(h, "PIO completion timeout");
  }
  if (rd(h, STATUS, 4) & ERROR)
    return fail(h, "PIO final status");
  wr(h, STATUS, 4, DATA_DONE);
  h->stage = "ready";
  return 0;
}

int sd_pio_allow_writes(struct sd_pio *h, uint64 first, uint64 count)
{
  // Also keep both GPT metadata regions inaccessible even if a caller errs.
  if (!h->ready || h->sectors < 68 || first < 34 || first >= h->sectors - 33 ||
      !count || count > h->sectors - 33 - first)
    return fail(h, "invalid write window");
  h->write_first = first;
  h->write_count = count;
  return 0;
}

int sd_pio_transfer_clock(struct sd_pio *h)
{
  if (!h->ready || wait_bits(h, PRESENT, 4, 3, 0, 1000, "clock change inhibit"))
    return -1;
  // /8 in K230 programmable mode: <=25 MHz for the <=200 MHz input contract.
  // Keep 1-bit/default-speed signalling; never switch the card to 1.8 V/UHS.
  wr(h, CLOCK, 2, 0);
  wr(h, CLOCK, 2, 0x721);
  if (wait_bits(h, CLOCK, 2, 2, 2, 100, "transfer clock timeout"))
    return -1;
  wr(h, CLOCK, 2, rd(h, CLOCK, 2) | 4);
  return 0;
}

int sd_pio_write(struct sd_pio *h, uint64 lba, const uchar sector[512])
{
  if (!h->ready || !sector || !h->write_count || lba < h->write_first ||
      lba - h->write_first >= h->write_count || lba >= h->sectors || lba > 0xffffffffUL)
    return fail(h, "write outside authorized window");
  if (command(h, 24, (uint)lba))
    return -1;
  uint64 start = h->now(h->ctx);
  for (;;) {
    uint status = rd(h, STATUS, 4);
    if (status & ERROR)
      return fail(h, "PIO write status");
    if ((status & 0x10) && (rd(h, PRESENT, 4) & (1U << 10)))
      break;
    if (expired(h, start, 1000))
      return fail(h, "PIO write buffer timeout");
  }
  wr(h, STATUS, 4, 0x10);
  for (uint i = 0; i < 512; i += 4) {
    uint word = 0;
    for (uint j = 0; j < 4; j++)
      word |= (uint)sector[i + j] << (j * 8);
    wr(h, BUFFER, 4, word);
  }
  start = h->now(h->ctx);
  while (!(rd(h, STATUS, 4) & DATA_DONE)) {
    if (rd(h, STATUS, 4) & ERROR)
      return fail(h, "PIO write completion status");
    if (expired(h, start, 1000))
      return fail(h, "PIO write completion timeout");
  }
  if (rd(h, STATUS, 4) & ERROR)
    return fail(h, "PIO write final status");
  wr(h, STATUS, 4, DATA_DONE);
  // Completion must include the card's programming phase, not just FIFO drain.
  start = h->now(h->ctx);
  do {
    if (command(h, 13, h->rca))
      return -1;
    if ((h->response[0] & 0x1f00) == 0x900) {
      h->stage = "ready";
      return 0;
    }
  } while (!expired(h, start, 2000));
  return fail(h, "card programming timeout");
}

uint sd_crc32(const uchar *data, uint length)
{
  uint crc = ~0U;
  for (uint i = 0; i < length; i++) {
    crc ^= data[i];
    for (uint j = 0; j < 8; j++)
      crc = (crc >> 1) ^ (0xedb88320U & (0U - (crc & 1)));
  }
  return ~crc;
}
