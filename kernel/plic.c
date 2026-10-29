#include "types.h"
#include "param.h"
#include "memlayout.h"
#include "riscv.h"
#include "defs.h"
#ifdef K230
#include "platform/k230/board.h"
#define SENABLE   (PLIC + 0x2000 + k230_plic_context * 0x80)
#define SPRIORITY (PLIC + 0x200000 + k230_plic_context * 0x1000)
#define SCLAIM    (SPRIORITY + 4)
#else
#define SENABLE   PLIC_SENABLE(cpuid())
#define SPRIORITY PLIC_SPRIORITY(cpuid())
#define SCLAIM    PLIC_SCLAIM(cpuid())
#endif

//
// the riscv Platform Level Interrupt Controller (PLIC).
//

void
plicinit(void)
{
  // set desired IRQ priorities non-zero (otherwise disabled).
  *(volatile uint32 *)(PLIC + UART0_IRQ * 4) = 1;
#ifndef K230
  *(volatile uint32 *)(PLIC + VIRTIO0_IRQ * 4) = 1;
#endif
}

void
plicinithart(void)
{
  // set enable bits for this hart's S-mode
  // for the uart and virtio disk.
  *(volatile uint32 *)SENABLE = (1U << UART0_IRQ)
#ifndef K230
    | (1U << VIRTIO0_IRQ)
#endif
    ;

  // set this hart's S-mode priority threshold to 0.
  *(volatile uint32 *)SPRIORITY = 0;
}

// ask the PLIC what interrupt we should serve.
int
plic_claim(void)
{
  int irq = *(volatile uint32 *)SCLAIM;
  return irq;
}

// tell the PLIC we've served this IRQ.
void
plic_complete(int irq)
{
  *(volatile uint32 *)SCLAIM = irq;
}
