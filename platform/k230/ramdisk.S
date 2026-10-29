  .section .ramdisk,"aw"
  .balign 4096
  .globl ramdisk_start, ramdisk_end
ramdisk_start:
  .incbin ".local/k230/fs.img"
ramdisk_end:
