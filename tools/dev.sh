#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
case ${1:-help} in
  prepare-qemu) exec /usr/bin/python3 tools/qemu/manage.py prepare "${@:2}" ;;
  test-qemu) exec /usr/bin/python3 tools/qemu/manage.py qtest "${@:2}" ;;
  help|-h|--help)
    cat <<'HELP'
Development entries available at this checkpoint:
  prepare-qemu
  test-qemu
See README.md for this checkpoint.
HELP
    ;;
  *) echo "Unknown command: $1 (use --help)" >&2; exit 2 ;;
esac
