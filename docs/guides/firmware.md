# 默认固件与可选重建

默认DongshanPi固件、完整对应源码、配置和许可证已内置，不需要K230 SDK或Linux仓库。

```sh
./tools/dev.sh check-firmware --require-sources
./tools/dev.sh rebuild-firmware --output .local/my-firmware
/usr/bin/python3 -m unittest discover -s tests/host -p test_firmware.py -v
```

目录与manifest格式见firmware/k230-dongshanpi；允许用--firmware-dir或FIRMWARE_DIR选择相同启动约定的自定义目录。重建依赖bison、flex、libssl-dev、bc、python3-setuptools、python3-pycryptodome、swig和dtc，普通xv6开发不需要重建固件。新固件保持NOT RUN，后续整卡/发布流程另行引入。
