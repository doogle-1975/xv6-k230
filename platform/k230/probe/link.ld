OUTPUT_ARCH(riscv)
ENTRY(_start)
PHDRS
{
  text PT_LOAD FLAGS(5);
  data PT_LOAD FLAGS(6);
}
SECTIONS
{
  . = PROBE_BASE;
  .text : { KEEP(*(.text.entry)) *(.text .text.*) } :text
  .rodata : ALIGN(16) { *(.rodata .rodata.*) } :text
  .data : ALIGN(4096) { *(.data .data.*) } :data
  .bss (NOLOAD) : ALIGN(16) {
    __bss_start = .;
    *(.bss .bss.*) *(COMMON)
    . = ALIGN(16);
    __bss_end = .;
  } :data
  .stack (NOLOAD) : ALIGN(16) {
    . += 16384;
    __stack_top = .;
  } :data
  __probe_end = .;
  ASSERT(__probe_end - PROBE_BASE < 0x10000, "probe exceeds 64 KiB")
}
