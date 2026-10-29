  .section .text.entry,"ax"
  .globl _start
_start:
  csrw sie, zero
  csrci sstatus, 2
  /* First arriving hart owns the probe. Claim is in initialized data. */
  la t0, boot_claim
  li t1, 1
  amoswap.w.aq t2, t1, (t0)
  bnez t2, park
  la sp, __stack_top
  la t0, probe_trap
  csrw stvec, t0
  la t0, __bss_start
  la t1, __bss_end
1:
  bgeu t0, t1, 2f
  sd zero, 0(t0)
  addi t0, t0, 8
  j 1b
2:
  /* a0/a1 retain the boot hart ID and DTB address supplied by OpenSBI. */
  call probe_main
park:
  wfi
  j park

  .balign 4
probe_trap:
  addi sp, sp, -128
  sd ra, 0(sp)
  sd t0, 8(sp)
  sd t1, 16(sp)
  sd t2, 24(sp)
  sd t3, 32(sp)
  sd t4, 40(sp)
  sd t5, 48(sp)
  sd t6, 56(sp)
  sd a0, 64(sp)
  sd a1, 72(sp)
  sd a2, 80(sp)
  sd a3, 88(sp)
  sd a4, 96(sp)
  sd a5, 104(sp)
  sd a6, 112(sp)
  sd a7, 120(sp)
  csrr a0, scause
  csrr a1, sepc
  csrr a2, stval
  call probe_handle_trap
  ld ra, 0(sp)
  ld t0, 8(sp)
  ld t1, 16(sp)
  ld t2, 24(sp)
  ld t3, 32(sp)
  ld t4, 40(sp)
  ld t5, 48(sp)
  ld t6, 56(sp)
  ld a0, 64(sp)
  ld a1, 72(sp)
  ld a2, 80(sp)
  ld a3, 88(sp)
  ld a4, 96(sp)
  ld a5, 104(sp)
  ld a6, 112(sp)
  ld a7, 120(sp)
  addi sp, sp, 128
  sret

  .section .data
  .balign 4
boot_claim:
  .word 0
