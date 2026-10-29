#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
case ${1:-help} in
  prepare-qemu) exec /usr/bin/python3 tools/qemu/manage.py prepare "${@:2}" ;;
  test-qemu) exec /usr/bin/python3 tools/qemu/manage.py qtest "${@:2}" ;;
  prepare-toolchain) exec /usr/bin/python3 tools/toolchain/prepare.py "${@:2}" ;;
  build|smoke)
    source tools/env.sh
    make -j"${JOBS:-4}" "TOOLPREFIX=$toolprefix" kernel/kernel fs.img
    if [[ $1 == smoke ]]; then
      exec /usr/bin/python3 tests/qemu/smoke.py --qemu "$qemu" --log .local/virt-smoke.log
    fi
    ;;
  check-firmware|prepare-firmware)
    exec /usr/bin/python3 tools/firmware/bundle.py "${@:2}"
    ;;
  rebuild-firmware)
    source tools/env.sh
    export TOOLPREFIX="$toolprefix"
    exec /usr/bin/python3 tools/firmware/build.py "${@:2}"
    ;;
  help|-h|--help)
    cat <<'HELP'
Development entries available at this checkpoint:
  prepare-qemu
  test-qemu
  prepare-toolchain
  build / smoke
  check-firmware / prepare-firmware
  rebuild-firmware
See README.md for this checkpoint.
HELP
    ;;
  *) echo "Unknown command: $1 (use --help)" >&2; exit 2 ;;
esac
