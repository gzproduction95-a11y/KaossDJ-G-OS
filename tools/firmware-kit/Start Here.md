# 固件重建 / Firmware reproduction

刷机请从 [Release](https://github.com/gzproduction95-a11y/KaossDJ-G-OS/releases/tag/v2.0.1) 下载 macOS ZIP。开发者可用这里的脚本验证发布镜像能从已校验输入重建。

1. 按[外部文件说明](../../docs/External-Inputs.md)准备 KORG 1.06 VSB 和完整原厂 DSP SPI 备份。
2. 运行 `python3 prepare.py --help` 查看参数。工具校验两份输入，生成与发布版 VSB 和 BIN 字节一致的镜像。

To install, download the macOS ZIP from the [release](https://github.com/gzproduction95-a11y/KaossDJ-G-OS/releases/tag/v2.0.1). To reproduce its firmware images, obtain both verified stock inputs in [External inputs](../../docs/External-Inputs.md), then run `python3 prepare.py --help`. The tool verifies both inputs and produces a byte-for-byte match for the released VSB and DSP BIN.
