# 重建固件 / Rebuild firmware

[安装 2.0.4 / Install 2.0.4](https://github.com/gzproduction95-a11y/KaossDJ-G-OS/releases/tag/v2.0.4) · [开发 / Development](../../docs/development.md)

## 中文

刷机直接下载 2.0.4 的 macOS ZIP。这里的工具供开发者离线重建与比对镜像，不访问 USB。

1. 下载上一版公开的 [2.0.1 macOS ZIP](https://github.com/gzproduction95-a11y/KaossDJ-G-OS/releases/download/v2.0.1/KaossDJ-G-2.0.1-macOS.zip)，放到仓库根目录。也可提供含原名 VSB 与 BIN 的解压目录。
2. 按[工具链说明](../../docs/Simulator.md)构建 Blackfin Binutils 2.42 的 `bin` 目标。这一步只需要汇编器和 objcopy，无需 GDB、Unicorn 或真机。
3. 在仓库根目录运行下方命令。将输出目录留空给脚本创建。脚本校验输入、汇编调度程序和效果控制程序、更新配对校验值，并核对两份输出的 SHA-256。它不生成发布签名或安装器。

## English

Download the macOS ZIP from the 2.0.4 release to install. These tools rebuild and compare firmware offline without accessing USB.

1. Put the previous [2.0.1 macOS ZIP](https://github.com/gzproduction95-a11y/KaossDJ-G-OS/releases/download/v2.0.1/KaossDJ-G-2.0.1-macOS.zip) in the repository root. An extracted directory containing the original VSB and BIN filenames also works.
2. Build the Blackfin Binutils 2.42 `bin` target in [Toolchain setup](../../docs/Simulator.md). Only the assembler and objcopy are needed here. GDB, Unicorn and hardware are optional for this step.
3. Run the following from the root with a new output path. The script checks the input, assembles the dispatch and controller, updates the paired checksums and verifies both SHA-256 hashes. Release signatures and installer generation are separate.

```sh
python3 tools/firmware-kit/rebuild_204.py KaossDJ-G-2.0.1-macOS.zip out204
```

| 文件 / File | SHA-256 |
| --- | --- |
| `KaossDJ-G_OS204.vsb` | `32e2a273db4b60208cbcc4441fd3fb69a6d7c70970b943689170f454f53894d0` |
| `KaossDJ-G_DS204.bin` | `020a5834d0df1d59feb387a7c0b687f3e935204691f17f8ec65331ba49bd98a5` |

## 可选复核 / Optional checks

以下命令分别生成中间版本，并在 Mac 上用旧 BIN 验证 2.0.4 安装器能拒绝错配。请先将两个发布 ZIP 放在仓库根目录。最后一步需要 Xcode 命令行工具和 libusb。

These commands reproduce the intermediate pairs and verify that the 2.0.4 package rejects a mismatched BIN. Put both release ZIPs in the root first. The last check requires a Mac with Command Line Tools and libusb.

```sh
python3 tools/firmware-kit/rebuild_204.py KaossDJ-G-2.0.1-macOS.zip out202 --version 202
python3 tools/firmware-kit/rebuild_204.py KaossDJ-G-2.0.1-macOS.zip out203 --version 203
python3 development/standalone-usb-recording/six/t61/verify_204.py KaossDJ-G-2.0.4-macOS.zip out203/KaossDJ-G_DS203.bin
```

如已有[两份原厂输入](../../docs/External-Inputs.md)，也可先运行 `python3 tools/firmware-kit/prepare.py FACTORY.vsb ORIGINAL.spi out201`，再把 `out201` 作为重建脚本的第一个参数。`prepare.py`、`make_patch.py` 与 `compact_release.py` 属于 2.0.1 的历史工具。

With [both factory inputs](../../docs/External-Inputs.md), you can instead run `python3 tools/firmware-kit/prepare.py FACTORY.vsb ORIGINAL.spi out201` and use `out201` as the first argument to the rebuild script. `prepare.py`, `make_patch.py` and `compact_release.py` are the historical 2.0.1 tools.
