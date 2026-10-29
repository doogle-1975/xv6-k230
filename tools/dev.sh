#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
case ${1:-help} in
  prepare-toolchain) exec /usr/bin/python3 tools/toolchain/prepare.py "${@:2}" ;;
  prepare-qemu) exec /usr/bin/python3 tools/qemu/manage.py prepare "${@:2}" ;;
  test-qemu) exec /usr/bin/python3 tests/qemu/run.py "${@:2}" ;;
  test-model) exec /usr/bin/python3 tests/qemu/run.py --model-only "${@:2}" ;;
  test-host)
    "$0" test-sdpio
    "$0" test-gpt
    exec /usr/bin/python3 -m unittest discover -s tests/host -p 'test_*.py' -v
    ;;
  test-sd-card)
    source tools/env.sh
    exec /usr/bin/python3 tests/qemu/card_image.py --qemu "${SD_QEMU:-$qemu}" --firmware "$firmware" "${@:2}"
    ;;
  test-sdportable-full)
    source tools/env.sh
    "$0" build-sd-portable
    /usr/bin/python3 tools/image/sd_image.py .local/k230-sd-portable/full.img --fs .local/k230-sd-portable/fs.img
    exec /usr/bin/python3 tests/qemu/smoke.py --machine k230 --qemu "${SD_QEMU:-$qemu}" --firmware "$firmware" --kernel .local/k230-sd-portable/kernel.elf --dtb .local/k230-sd-portable/k230.dtb --sd-image .local/k230-sd-portable/full.img --log .local/k230-sd-portable/full.log --suite full
    ;;
  package-release) exec /usr/bin/python3 tools/image/package_release.py "${@:2}" ;;
  check-firmware|prepare-firmware)
    exec /usr/bin/python3 tools/firmware/bundle.py "${@:2}"
    ;;
  rebuild-firmware)
    source tools/env.sh
    export TOOLPREFIX="$toolprefix"
    exec /usr/bin/python3 tools/firmware/build.py "${@:2}"
    ;;
  probe|probe-smoke)
    source tools/env.sh
    probe_platform=${PLATFORM:-k230}
    if [[ $1 == probe-smoke ]]; then probe_platform=k230-qemu; fi
    make -f platform/k230/probe/Makefile "TOOLPREFIX=$toolprefix" "PLATFORM=$probe_platform"
    if [[ $1 == probe-smoke ]]; then
      exec /usr/bin/python3 tests/qemu/probe.py --qemu "$qemu" --firmware "$firmware"
    fi
    ;;
  build-sd-card)
    "$0" build-sd-portable
    exec /usr/bin/python3 tools/image/build_sd_card.py "${@:2}"
    ;;
  build-sd|build-sd-model|build-sd-portable)
    source tools/env.sh
    rootfs=${1#build-}
    exec make -j"${JOBS:-4}" -f platform/k230/Makefile "ROOTFS=$rootfs" "TOOLPREFIX=$toolprefix"
    ;;
  test-gpt) exec /usr/bin/python3 tests/host/run_gpt.py ;;
  test-sdportable)
    source tools/env.sh
    "$0" build-sd-portable
    exec /usr/bin/python3 tests/qemu/sdportable.py --qemu "${SD_QEMU:-$qemu}" --firmware "$firmware"
    ;;
  test-sdpio)
    mkdir -p .local/tests
    gcc -std=c11 -O2 -Wall -Wextra -Werror -I. -fsanitize=address,undefined -o .local/tests/sd-pio tests/host/sd_pio_test.c platform/k230/sd_pio.c
    ASAN_OPTIONS=detect_leaks=0 exec .local/tests/sd-pio
    ;;
  sdprobe|sdprobe-model)
    source tools/env.sh
    sd_platform=k230
    if [[ $1 == sdprobe-model ]]; then sd_platform=k230-qemu; fi
    make -f platform/k230/sdprobe/Makefile "TOOLPREFIX=$toolprefix" "PLATFORM=$sd_platform"
    if [[ $1 == sdprobe-model ]]; then
      exec /usr/bin/python3 tests/qemu/sdprobe.py --qemu "${SD_QEMU:-$qemu}" --firmware "$firmware"
    fi
    ;;
  test-boot-guards)
    source tools/env.sh
    "$0" build-k230
    exec /usr/bin/python3 tests/qemu/boot_guards.py --qemu "$qemu" --firmware "$firmware"
    ;;
  build-k230|smoke-k230|test-k230-full)
    source tools/env.sh
    make -j"${JOBS:-4}" -f platform/k230/Makefile "TOOLPREFIX=$toolprefix"
    if [[ $1 != build-k230 ]]; then
      suite=()
      if [[ $1 == test-k230-full ]]; then suite=(--suite full); fi
      exec /usr/bin/python3 tests/qemu/smoke.py --machine k230 --qemu "$qemu" --firmware "$firmware" --log .local/k230-smoke.log "${suite[@]}"
    fi
    ;;
  build|smoke)
    source tools/env.sh
    make -j"${JOBS:-4}" "TOOLPREFIX=$toolprefix" kernel/kernel fs.img
    if [[ $1 == smoke ]]; then
      exec /usr/bin/python3 tests/qemu/smoke.py --qemu "$qemu" --log .local/virt-smoke.log
    fi
    ;;
  help|-h|--help)
    cat <<'HELP'
Usage: ./tools/dev.sh COMMAND [OPTIONS]
  prepare-toolchain [--archive FILE]         Fixed Xuantie GCC in .local
  prepare-qemu [--archive FILE] [--jobs N]    Fixed QEMU with K230 SDHCI patch
  check-firmware [--firmware-dir DIR] [--require-sources]
  rebuild-firmware --output .local/NEW-DIR   Optional rebuild, bundled sources
  build | smoke                             Upstream virt build / UART smoke
  probe | probe-smoke                       S-mode probe build / model check
  build-k230 | smoke-k230 | test-k230-full   RAM disk kernel
  build-sd-portable                         Portable SD-root kernel + fs
  build-sd-card --output .local/NEW-DIR [--firmware-dir DIR]
  package-release --bundle DIR --output .local/releases/NAME
  test-host                                PIO/GPT/device discovery checks
  test-qemu [--full] [--bundle DIR] [--firmware-dir DIR]
                                           Native qtest + system checks
  test-model [--full] [--bundle DIR] [--firmware-dir DIR]
                                           Explicit system-only scope
  test-boot-guards | test-sdpio | test-gpt | sdprobe-model
  test-sdportable | test-sdportable-full | test-sd-card --bundle DIR
Overrides: TOOLPREFIX, QEMU, SD_QEMU, FW_JUMP_ELF, FIRMWARE_DIR, JOBS.
See docs/guides for dependencies, flashing, test scopes and hardware acceptance.
HELP
    ;;
  *) echo "Unknown command: $1 (use --help)" >&2; exit 2 ;;
esac
