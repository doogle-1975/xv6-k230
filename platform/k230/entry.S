  .section .text.entry,"ax"
  .globl _entry
_entry:
  csrw sie, zero
  csrci sstatus, 2
  la t0, boot_claim
  li t1, 1
  amoswap.w.aq t2, t1, (t0)
  bnez t2, park
  la sp, boot_stack_top
  la t0, early_trap
  csrw stvec, t0
  li tp, 0
  la t0, bss_start
  la t1, bss_end
1:
  bgeu t0, t1, 2f
  sd zero, 0(t0)
  addi t0, t0, 8
  j 1b
2:
  call k230_start
park:
  wfi
  j park

  .balign 4
early_trap:
  csrr a0, scause
  csrr a1, sepc
  csrr a2, stval
  call k230_early_trap
  j park

  .section .data
  .balign 4
boot_claim:
  .word 0

  .section .bss.bootstrap,"aw",@nobits
  .balign 16
  .space 16384
boot_stack_top:
