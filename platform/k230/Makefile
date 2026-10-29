TOOLPREFIX ?= riscv64-linux-gnu-
ROOTFS ?= ramdisk
ifeq ($(ROOTFS),ramdisk)
OUT := .local/k230
DISK_OBJS := $(OUT)/ramdisk.o
else ifeq ($(ROOTFS),sd)
OUT := .local/k230-sd
PLATFLAGS := -DK230_SD_ROOT
DISK_OBJS := $(OUT)/sd_pio.o $(OUT)/gpt.o $(OUT)/sd_disk.o
else ifeq ($(ROOTFS),sd-model)
OUT := .local/k230-sd-model
PLATFLAGS := -DK230_SD_ROOT -DK230_SD_MODEL
DISK_OBJS := $(OUT)/sd_pio.o $(OUT)/gpt.o $(OUT)/sd_disk.o
else ifeq ($(ROOTFS),sd-portable)
OUT := .local/k230-sd-portable
PLATFLAGS := -DK230_SD_ROOT -DK230_SD_PORTABLE
DISK_OBJS := $(OUT)/sd_pio.o $(OUT)/gpt.o $(OUT)/sd_disk.o
else
$(error Unknown ROOTFS $(ROOTFS))
endif
COMMON := console printk uart kalloc spinlock string main vm proc swtch \
          trampoline trap syscall sysproc bio disk fs log sleeplock file pipe \
          exec sysfile kernelvec plic
OBJS := $(addprefix $(OUT)/kernel/,$(addsuffix .o,$(COMMON))) \
        $(OUT)/entry.o $(OUT)/boot.o $(DISK_OBJS)
CFLAGS := -DK230 -I. -march=rv64imac_zicsr_zifencei -mabi=lp64 \
          -mcmodel=medany -mno-relax -msmall-data-limit=0 -O -g \
          -ffreestanding -fno-builtin -fno-common -fno-pie -fno-stack-protector \
          -fno-omit-frame-pointer -fno-delete-null-pointer-checks \
          -Wall -Werror -Wno-main -MD -MP $(PLATFLAGS)
CC := $(TOOLPREFIX)gcc
LD := $(TOOLPREFIX)ld
PROGRAMS := cat echo forktest grep init kill ln ls mkdir rm sh stressfs \
            usertests grind wc zombie logstress forphan dorphan sync
ULIB := $(addprefix $(OUT)/user/,ulib.o usys.o printf.o umalloc.o)
UPROGS := $(addprefix $(OUT)/user/_,$(PROGRAMS))
$(OBJS) $(ULIB) $(addprefix $(OUT)/user/,$(addsuffix .o,$(PROGRAMS))): platform/k230/Makefile

.PHONY: all
.DEFAULT_GOAL := all
all: $(OUT)/kernel.elf $(OUT)/kernel.bin $(OUT)/k230.dtb $(OUT)/fs.img

$(OUT)/kernel.elf: $(OBJS) platform/k230/kernel.ld
	$(LD) -z max-page-size=4096 -T platform/k230/kernel.ld -Map=$(OUT)/kernel.map -o $@ $(OBJS)
	$(TOOLPREFIX)objdump -d $@ > $(OUT)/kernel.asm

$(OUT)/kernel.bin: $(OUT)/kernel.elf
	$(TOOLPREFIX)objcopy -O binary $< $@

$(OUT)/k230.dtb: platform/k230/qemu.dts
	@mkdir -p $(dir $@)
	dtc -I dts -O dtb -o $@ $<

$(OUT)/kernel/%.o: kernel/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/kernel/%.o: kernel/%.S
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/%.o: platform/k230/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/%.o: platform/k230/%.S
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/ramdisk.o: $(OUT)/fs.img

$(OUT)/user/%.o: user/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/user/usys.S: user/usys.pl
	@mkdir -p $(dir $@)
	perl $< > $@

$(OUT)/user/usys.o: $(OUT)/user/usys.S
	$(CC) $(CFLAGS) -c -o $@ $<

$(OUT)/user/_%: $(OUT)/user/%.o $(ULIB) user/user.ld
	$(LD) -z max-page-size=4096 -T user/user.ld -o $@ $< $(ULIB)

$(OUT)/user/_forktest: $(OUT)/user/forktest.o $(OUT)/user/ulib.o $(OUT)/user/usys.o
	$(LD) -z max-page-size=4096 -N -e main -Ttext 0 -o $@ $^

$(OUT)/mkfs: mkfs/mkfs.c kernel/fs.h kernel/param.h
	@mkdir -p $(dir $@)
	gcc -I. -o $@ $<

$(OUT)/README: README
	@mkdir -p $(dir $@)
	cp $< $@

$(OUT)/fs.img: $(OUT)/mkfs $(OUT)/README $(UPROGS)
	cd $(OUT) && ./mkfs fs.img README $(addprefix user/_,$(PROGRAMS))

.SECONDARY:
-include $(OBJS:.o=.d) $(wildcard $(OUT)/user/*.d)

.PHONY: FORCE_BUILD_CONFIG
$(OUT)/build-config.json: FORCE_BUILD_CONFIG
	@/usr/bin/python3 tools/build_config.py $@ "$(CC)" "$(CFLAGS)" "-z max-page-size=4096"

$(OBJS) $(ULIB) $(addprefix $(OUT)/user/,$(addsuffix .o,$(PROGRAMS))): $(OUT)/build-config.json
