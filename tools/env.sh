#!/usr/bin/env bash
# Sourced by the developer entry point; callers may override every external tool.
toolprefix=${TOOLPREFIX:-}
if [[ -z $toolprefix && -f .local/toolchains/paths.json ]]; then
  toolprefix=$(/usr/bin/python3 -c 'import json,pathlib; print(pathlib.Path(".local/toolchains").resolve()/json.load(open(".local/toolchains/paths.json"))["relative_prefix"])')
fi
toolprefix=${toolprefix:-riscv64-linux-gnu-}
if ! command -v "${toolprefix}gcc" >/dev/null; then
  echo 'Set TOOLPREFIX to the prefix of a RISC-V GCC/binutils toolchain.' >&2
  exit 1
fi
qemu=${QEMU:-qemu-system-riscv64}
if [[ -z ${QEMU:-} && -f .local/qemu/paths.json ]]; then
  qemu=$(/usr/bin/python3 -c 'import json; print(json.load(open(".local/qemu/paths.json"))["binary"])')
fi
firmware_dir=${FIRMWARE_DIR:-$PWD/firmware/k230-dongshanpi}
firmware=${FW_JUMP_ELF:-$firmware_dir/fw_jump.elf}
