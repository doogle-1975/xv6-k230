# K230 SDHCI v1 on QEMU 11.1.2

Original author: Xin Xie <xinxie908@gmail.com>, public QEMU mailing list series dated 2026-07-29, Message-ID 20260729105904.272939-1-xinxie908@gmail.com. The original source files retain GPL-2.0-or-later copyright/license headers. Original patch bodies and Signed-off-by/Reviewed-by metadata are retained in 01.patch, 02.patch, 03.patch.

Sources:

- https://lore.kernel.org/qemu-devel/20260729105904.272939-1-xinxie908@gmail.com/
- https://patchew.org/QEMU/20260729105904.272939-1-xinxie908%40gmail.com/

Downloaded series.mbox SHA-256: cfa83ceb6799e9905f0c665ce6cf1e8b2090d9bf1515a7c56410e328afc833de.

The series applies to our signed QEMU 11.1.2 source with only MAINTAINERS context adjusted around the existing functional-test entry. Controller, board wiring and qtest code are unchanged. qemu-11.1.2-backport.patch contains the resulting 11-file change (656 insertions, 9 deletions); SHA-256 907d11385851e22ce7f61e50ecca101cbff62a1345299a935759fe1bec8847bf. source-files.json fingerprints every resulting changed file.

Reproduce via ./tools/dev.sh prepare-qemu; see [environment and QEMU](../../docs/guides/build.md#qemu). Current preparation owns .cache/qemu sources and .local/qemu builds inside the project. Earlier experiment directories in historical logs are not runtime dependencies. This is a local backport, not a claim of upstream release inclusion. The native qtests cover registers, card detection and card I/O; they do not establish physical board behavior.
