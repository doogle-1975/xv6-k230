OUTPUT_ARCH(riscv)
ENTRY(_entry)
PHDRS {
  text PT_LOAD FLAGS(5);
  data PT_LOAD FLAGS(6);
}
SECTIONS {
  . = 0x200000;
  .text : {
    KEEP(*(.text.entry))
    *(.text .text.*)
    . = ALIGN(0x1000);
    _trampoline = .;
    *(trampsec)
    . = ALIGN(0x1000);
    ASSERT(. - _trampoline == 0x1000, "trampoline exceeds one page");
    PROVIDE(etext = .);
  } :text
  .rodata : { *(.srodata .srodata.* .rodata .rodata.*) } :text
  .data : ALIGN(4096) {
    *(.sdata .sdata.* .data .data.*)
    . = ALIGN(4096);
    KEEP(*(.ramdisk))
  } :data
  .bss (NOLOAD) : ALIGN(16) {
    bss_start = .;
    *(.sbss .sbss.* .bss .bss.*) *(COMMON)
    . = ALIGN(16);
    bss_end = .;
  } :data
  . = ALIGN(4096);
  PROVIDE(end = .);
  ASSERT(end < 0x1000000, "kernel overlaps the 16 MiB compressed transfer staging area")
}
