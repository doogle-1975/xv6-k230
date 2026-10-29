// GPT wire layout verified against SDK U-Boot include/part_efi.h.
#include "gpt.h"

static uint le32(const uchar *p)
{
  return (uint)p[0] | ((uint)p[1] << 8) | ((uint)p[2] << 16) | ((uint)p[3] << 24);
}
static uint64 le64(const uchar *p)
{
  return le32(p) | ((uint64)le32(p + 4) << 32);
}
static int equal(const uchar *a, const uchar *b, uint n)
{
  for (uint i = 0; i < n; i++)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static int nonzero(const uchar *p, uint n)
{
  for (uint i = 0; i < n; i++)
    if (p[i])
      return 1;
  return 0;
}
static uint extend_crc(uint crc, const uchar *p, uint n)
{
  crc = ~crc;
  for (uint i = 0; i < n; i++) {
    crc ^= p[i];
    for (uint j = 0; j < 8; j++)
      crc = (crc >> 1) ^ (0xedb88320U & (0U - (crc & 1)));
  }
  return ~crc;
}
static int reject(const char **error, const char *reason)
{
  *error = reason;
  return -1;
}
static int header(uchar *p, uint64 at, uint64 other, const char **error)
{
  static const uchar signature[] = {'E','F','I',' ','P','A','R','T'};
  uint size = le32(p + 12), crc = le32(p + 16);
  if (!equal(p, signature, 8) || le32(p + 8) != 0x10000 ||
      size < 92 || size > 512 || le32(p + 20) ||
      le64(p + 24) != at || le64(p + 32) != other || !nonzero(p + 56, 16))
    return reject(error, "invalid GPT header");
  for (uint i = 16; i < 20; i++)
    p[i] = 0;
  uint actual = sd_crc32(p, size);
  for (uint i = 0; i < 4; i++)
    p[16 + i] = crc >> (i * 8);
  if (actual != crc)
    return reject(error, "GPT header CRC mismatch");
  return 0;
}

int gpt_rootfs(int (*read)(void *, uint64, uchar *), void *ctx, uint64 sectors,
               struct sd_partition *out, const char **error)
{
  uchar primary[512], backup[512], a[512], b[512];
  struct { uint64 first, last; uchar guid[16]; } used[128];
  struct sd_partition selected = {0};
  uint nused = 0;
  *error = "GPT read failure";
  if (sectors < 68 || read(ctx, 0, a))
    return -1;
  uint protective = 0;
  if (a[510] != 0x55 || a[511] != 0xaa)
    return reject(error, "invalid protective MBR");
  for (uint i = 0; i < 4; i++) {
    const uchar *p = a + 446 + i * 16;
    if (p[4] == 0xee && le32(p + 8) == 1 &&
        le32(p + 12) == (sectors - 1 > 0xffffffffUL ? 0xffffffffU : (uint)(sectors - 1)))
      protective++;
    else if (p[4] || le32(p + 8) || le32(p + 12))
      return reject(error, "hybrid or unsupported MBR");
  }
  if (protective != 1)
    return reject(error, "missing protective GPT entry");
  if (read(ctx, 1, primary) || read(ctx, sectors - 1, backup))
    return -1;
  if (header(primary, 1, sectors - 1, error) || header(backup, sectors - 1, 1, error))
    return -1;
  uint count = le32(primary + 80), size = le32(primary + 84);
  if (count < 2 || count > 128 || size != 128 || count != le32(backup + 80) ||
      size != le32(backup + 84) || le32(primary + 88) != le32(backup + 88) ||
      !equal(primary + 40, backup + 40, 32))
    return reject(error, "inconsistent GPT copies or unsupported entries");
  uint blocks = (count * size + 511) / 512;
  uint64 first = le64(primary + 40), last = le64(primary + 48);
  uint64 pa = le64(primary + 72), ba = le64(backup + 72);
  if (first > last || last >= sectors - 1 || pa < 2 || pa > first ||
      blocks > first - pa || ba <= last || ba >= sectors - 1 ||
      blocks > sectors - 1 - ba)
    return reject(error, "GPT metadata or usable range out of bounds");
  uint crc = 0;
  for (uint block = 0; block < blocks; block++) {
    if (read(ctx, pa + block, a) || read(ctx, ba + block, b)) {
      *error = "GPT table read failure";
      return -1;
    }
    uint bytes = count * size - block * 512;
    if (bytes > 512)
      bytes = 512;
    if (!equal(a, b, bytes))
      return reject(error, "GPT partition arrays differ");
    crc = extend_crc(crc, a, bytes);
    for (uint offset = 0; offset < bytes; offset += 128) {
      const uchar *p = a + offset;
      uint index = block * 4 + offset / 128;
      if (!nonzero(p, 16)) {
        if (index == 1)
          return reject(error, "rootfs partition missing");
        continue;
      }
      uint64 lo = le64(p + 32), hi = le64(p + 40);
      if (lo > hi || lo < first || hi > last || !nonzero(p + 16, 16))
        return reject(error, "GPT partition out of bounds or missing GUID");
      for (uint i = 0; i < nused; i++)
        if ((lo <= used[i].last && hi >= used[i].first) || equal(p + 16, used[i].guid, 16))
          return reject(error, "overlapping partitions or duplicate GUID");
      used[nused].first = lo;
      used[nused].last = hi;
      for (uint i = 0; i < 16; i++)
        used[nused].guid[i] = p[16 + i];
      nused++;
      if (index == 1) {
        static const uchar linux_data[16] = {
          0xaf,0x3d,0xc6,0x0f,0x83,0x84,0x72,0x47,0x8e,0x79,0x3d,0x69,0xd8,0x47,0x7d,0xe4
        };
        const char *name = "rootfs";
        if (!equal(p, linux_data, 16) || le64(p + 48))
          return reject(error, "rootfs type or attributes mismatch");
        for (uint i = 0; i <= 6; i++)
          if (p[56 + i * 2] != (uchar)name[i] || p[57 + i * 2])
            return reject(error, "rootfs name mismatch");
        selected.first = lo;
        selected.last = hi;
        for (uint i = 0; i < 16; i++) {
          selected.guid[i] = p[16 + i];
          selected.disk_guid[i] = primary[56 + i];
        }
      }
    }
  }
  if (crc != le32(primary + 88))
    return reject(error, "GPT partition array CRC mismatch");
  if (!selected.first)
    return reject(error, "rootfs partition missing");
  selected.primary_crc = le32(primary + 16);
  selected.backup_crc = le32(backup + 16);
  selected.array_crc = crc;
  *out = selected;
  *error = "OK";
  return 0;
}
