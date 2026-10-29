TOOLPREFIX ?= riscv64-linux-gnu-
PLATFORM ?= k230
ifeq ($(PLATFORM),k230)
OUT := .local/sdprobe
else ifeq ($(PLATFORM),k230-qemu)
OUT := .local/sdprobe-qemu
PLATFLAGS := -DSD_PROBE_QEMU
else
$(error Unsupported SD probe platform $(PLATFORM))
endif
CC := $(TOOLPREFIX)gcc
CFLAGS := -I. -march=rv64imac_zicsr_zifencei -mabi=lp64 -mcmodel=medany \
          -mno-relax -msmall-data-limit=0 -ffreestanding -fno-builtin -fno-pie \
          -fno-stack-protector -nostdlib -Wall -Wextra -Werror -O2 -g $(PLATFLAGS)
OBJS := $(OUT)/start.o $(OUT)/main.o $(OUT)/sd_pio.o $(OUT)/gpt.o
$(OBJS): platform/k230/sdprobe/Makefile
.DEFAULT_GOAL := all
.PHONY: all
all: $(OUT)/sdprobe.elf $(OUT)/sdprobe.bin $(if $(filter k230-qemu,$(PLATFORM)),$(OUT)/k230.dtb)
$(OUT):
	mkdir -p $@
$(OUT)/start.o: platform/k230/probe/start.S | $(OUT)
	$(CC) $(CFLAGS) -c $< -o $@
$(OUT)/main.o: platform/k230/sdprobe/main.c platform/k230/sd_pio.h platform/k230/gpt.h | $(OUT)
	$(CC) $(CFLAGS) -c $< -o $@
$(OUT)/sd_pio.o: platform/k230/sd_pio.c platform/k230/sd_pio.h | $(OUT)
	$(CC) $(CFLAGS) -c $< -o $@
$(OUT)/gpt.o: platform/k230/gpt.c platform/k230/gpt.h | $(OUT)
	$(CC) $(CFLAGS) -c $< -o $@
$(OUT)/sdprobe.elf: $(OBJS) platform/k230/probe/link.ld
	$(TOOLPREFIX)ld -T platform/k230/probe/link.ld --defsym=PROBE_BASE=0x200000 -Map=$(OUT)/sdprobe.map -o $@ $(OBJS)
	$(TOOLPREFIX)objdump -d $@ > $(OUT)/sdprobe.asm
$(OUT)/sdprobe.bin: $(OUT)/sdprobe.elf
	$(TOOLPREFIX)objcopy -O binary $< $@
$(OUT)/k230.dtb: platform/k230/qemu.dts | $(OUT)
	dtc -I dts -O dtb -o $@ $<

.PHONY: FORCE_BUILD_CONFIG
$(OUT)/build-config.json: FORCE_BUILD_CONFIG
	@/usr/bin/python3 tools/build_config.py $@ "$(CC)" "$(CFLAGS)" "--defsym=PROBE_BASE=0x200000"

$(OBJS): $(OUT)/build-config.json
