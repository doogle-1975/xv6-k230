#define _POSIX_C_SOURCE 200809L
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include "platform/k230/gpt.h"

static int read_sector(void *ctx, uint64 lba, uchar *data)
{
  int fd = *(int *)ctx;
  return pread(fd, data, 512, (off_t)lba * 512) == 512 ? 0 : -1;
}
int main(int argc, char **argv)
{
  if (argc != 3)
    return 2;
  int fd = open(argv[1], O_RDONLY);
  if (fd < 0)
    return 2;
  struct sd_partition part;
  const char *error;
  int result = gpt_rootfs(read_sector, &fd, strtoul(argv[2], 0, 0), &part, &error);
  if (result)
    printf("REJECT: %s\n", error);
  else
    printf("PASS: rootfs=[0x%lx,0x%lx] primary=%08x backup=%08x array=%08x\n",
           part.first, part.last, part.primary_crc, part.backup_crc, part.array_crc);
  close(fd);
  return result ? 1 : 0;
}
