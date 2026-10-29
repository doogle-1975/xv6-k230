# A freestanding S-mode probe; the ordinary xv6 Makefile stays unchanged.
TOOLPREFIX ?= riscv64-linux-gnu-
PLATFORM ?= k230
OUT := .local/probe-$(PLATFORM)
SRC := platform/k230/probe
CC := $(TOOLPREFIX)gcc
LD := $(TOOLPREFIX)ld
OBJCOPY := $(TOOLPREFIX)objcopy
OBJDUMP := $(TOOLPREFIX)objdump

ifeq ($(PLATFORM),k230)
BASE := 0x200000
PLATFLAGS := -DUART_BASE=0x91400000UL -DUART_REG_WIDTH=4 -DTIMEBASE=27000000UL
else ifeq ($(PLATFORM),k230-qemu)
BASE := 0x200000
PLATFLAGS := -DUART_BASE=0x91400000UL -DUART_REG_WIDTH=4 -DTIMEBASE=10000000UL
else ifeq ($(PLATFORM),virt)
BASE := 0x80200000
PLATFLAGS := -DUART_BASE=0x10000000UL -DUART_REG_WIDTH=1 -DTIMEBASE=10000000UL
else
$(error Unknown PLATFORM $(PLATFORM))
endif

CFLAGS := -march=rv64imac_zicsr_zifencei -mabi=lp64 -mcmodel=medany -mno-relax \
          -ffreestanding -fno-builtin -fno-pie -fno-stack-protector \
          -msmall-data-limit=0 -nostdlib -Wall -Wextra -Werror -O2 -g $(PLATFLAGS)

.PHONY: all
all: $(OUT)/probe.elf $(OUT)/probe.bin $(if $(filter k230-qemu,$(PLATFORM)),$(OUT)/k230.dtb)

$(OUT):
	mkdir -p $@

$(OUT)/start.o: $(SRC)/start.S | $(OUT)
	$(CC) $(CFLAGS) -c $< -o $@

$(OUT)/main.o: $(SRC)/main.c | $(OUT)
	$(CC) $(CFLAGS) -c $< -o $@

$(OUT)/probe.elf: $(OUT)/start.o $(OUT)/main.o $(SRC)/link.ld
	$(LD) -T $(SRC)/link.ld --defsym=PROBE_BASE=$(BASE) -Map=$(OUT)/probe.map -o $@ $(OUT)/start.o $(OUT)/main.o
	$(OBJDUMP) -d $@ > $(OUT)/probe.asm

$(OUT)/probe.bin: $(OUT)/probe.elf
	$(OBJCOPY) -O binary $< $@

$(OUT)/k230.dtb: platform/k230/qemu.dts | $(OUT)
	dtc -I dts -O dtb -o $@ $<

.PHONY: FORCE_BUILD_CONFIG
$(OUT)/build-config.json: FORCE_BUILD_CONFIG
	@/usr/bin/python3 tools/build_config.py $@ "$(CC)" "$(CFLAGS)" "--defsym=PROBE_BASE=$(BASE)"

$(OUT)/start.o $(OUT)/main.o: $(SRC)/Makefile $(OUT)/build-config.json
