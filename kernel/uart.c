//
// low-level driver for 16550a UART.
//

#include "types.h"
#include "param.h"
#include "memlayout.h"
#include "riscv.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "proc.h"
#include "defs.h"

// the UART control registers are memory-mapped
// at address UART0. this macro returns the
// address of one of the registers.
#ifdef K230
#define Reg(reg) ((volatile uint32 *)(UART0 + ((reg) << 2)))
#else
#define Reg(reg) ((volatile unsigned char *)(UART0 + (reg)))
#endif

#ifdef K230
#define ReadReg(reg)     (io_fence(), *(Reg(reg)))
#define WriteReg(reg, v) (io_fence(), *(Reg(reg)) = (v), io_fence())
#else
#define ReadReg(reg)     (*(Reg(reg)))
#define WriteReg(reg, v) (*(Reg(reg)) = (v))
#endif

// the UART control registers.
// some have different meanings for read vs write.
// see http://byterunner.com/16550.html
#define RHR             0        // receive holding register (for input bytes)
#define THR             0        // transmit holding register (for output bytes)
#define IER             1        // interrupt enable register
#define IER_RX_ENABLE   (1 << 0) // receiver interrupts
#define IER_TX_ENABLE   (1 << 1) // transmit interrupts
#define FCR             2        // FIFO control register
#define FCR_FIFO_ENABLE (1 << 0)
#define FCR_FIFO_CLEAR  (3 << 1) // clear the content of the two FIFOs
#define ISR             2        // interrupt status register
#define LCR             3        // line control register
#define LCR_EIGHT_BITS  (3 << 0)
#define LCR_BAUD_LATCH  (1 << 7) // special mode to set baud rate
#define LSR             5        // line status register
#define LSR_RX_READY    (1 << 0) // input is waiting to be read from RHR
#define LSR_TX_IDLE     (1 << 5) // THR can accept another character to send
#ifdef K230
#define DW_USR         31       // 0x7c: reading clears Busy Detect
#define DW_IIR_BUSY    7
uint k230_uart_boot_iir;
uint k230_uart_busy_clears;
uint k230_uart_irq_count;
#endif

// for transmission.
static struct spinlock tx_lock;
static int tx_busy; // is the UART busy sending?
static int tx_chan; // &tx_chan is the "wait channel"

extern volatile int panicking; // from printk.c
extern volatile int panicked;  // from printk.c

void
uartinit(void)
{
  // disable interrupts.
  WriteReg(IER, 0x00);

#ifndef K230
  // special mode to set baud rate.
  WriteReg(LCR, LCR_BAUD_LATCH);

  // LSB for baud rate of 38.4K.
  WriteReg(0, 0x03);

  // MSB for baud rate of 38.4K.
  WriteReg(1, 0x00);
#endif

#ifndef K230
  // leave set-baud mode,
  // and set word length to 8 bits, no parity.
  WriteReg(LCR, LCR_EIGHT_BITS);
#endif

  // reset and enable FIFOs.
  WriteReg(FCR, FCR_FIFO_ENABLE | FCR_FIFO_CLEAR);

#ifdef K230
  // Keep the firmware's LCR/divisor: writing LCR while DW UART is busy can
  // latch a Busy Detect interrupt. Clear a pre-existing latch via USR.
  k230_uart_boot_iir = ReadReg(ISR);
  ReadReg(DW_USR);
  if ((k230_uart_boot_iir & 0xf) == DW_IIR_BUSY)
    k230_uart_busy_clears++;
  // THRE is enabled only for an outstanding asynchronous character.
  WriteReg(IER, IER_RX_ENABLE);
#else
  // enable transmit and receive interrupts.
  WriteReg(IER, IER_TX_ENABLE | IER_RX_ENABLE);
#endif

  initlock(&tx_lock, "uart");
}

// transmit buf[] to the uart. it blocks if the
// uart is busy, so it cannot be called from
// interrupts, only from write() system calls.
void
uartwrite(char buf[], int n)
{
  acquire(&tx_lock);

  int i = 0;
  while (i < n) {
    while(tx_busy != 0){
      // wait for a UART interrupt to set tx_busy to 0.
      sleep_prepare(&tx_chan);
      release(&tx_lock);
      sleep();
      acquire(&tx_lock);
    }
    tx_busy = 1;
    WriteReg(THR, buf[i]);
#ifdef K230
    WriteReg(IER, IER_RX_ENABLE | IER_TX_ENABLE);
#endif
    i += 1;
  }

  release(&tx_lock);
}

// write a byte to the uart without using
// interrupts, for use by kernel printk() and
// to echo characters. it spins waiting for the uart's
// output register to be empty.
void
uartputc_sync(int c)
{
  if (panicking == 0)
    push_off();

  if (panicked) {
    for (;;)
      ;
  }

  // wait for UART to set Transmit Holding Empty in LSR.
  while ((ReadReg(LSR) & LSR_TX_IDLE) == 0)
    ;
  WriteReg(THR, c);

  if (panicking == 0)
    pop_off();
}

// try to read one input character from the UART.
// return -1 if none is waiting.
static int
uartgetc(void)
{
  // is input ready?
  if (ReadReg(LSR) & LSR_RX_READY) {
    return ReadReg(RHR);
  } else {
    return -1;
  }
}

// handle a uart interrupt, raised because input has
// arrived, or the uart is ready for more output, or
// both. called from devintr().
void
uartintr(void)
{
#ifdef K230
  uint iir = ReadReg(ISR);
  k230_uart_irq_count++;
  if ((iir & 0xf) == DW_IIR_BUSY) {
    ReadReg(DW_USR);
    k230_uart_busy_clears++;
  }
#else
  ReadReg(ISR); // acknowledge the interrupt
#endif

  acquire(&tx_lock);
  if (ReadReg(LSR) & LSR_TX_IDLE) {
#ifdef K230
    WriteReg(IER, IER_RX_ENABLE);
#endif
    // UART finished transmitting; wake up sending thread.
    tx_busy = 0;
    wakeup(&tx_chan);
  }
  release(&tx_lock);

  // read and process incoming characters, if any.
  while (1) {
    int c = uartgetc();
    if (c == -1)
      break;
    consoleintr(c);
  }
}
