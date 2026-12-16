# 外部文件获取 / External inputs

| 文件 / Input | 去哪里获取 / Where to obtain it |
| --- | --- |
| 原厂 1.06 VSB / Factory 1.06 VSB | 从 [KORG 支持页](https://www.korg.com/us/support/download/software/0/439/2371/)下载 System Updater 1.0.6，解包提取 `KaossDJ_v0106.vsb`。开发工具读取 `development/official/KaossDJ_v0106.vsb`。 / Download System Updater 1.0.6 from [KORG support](https://www.korg.com/us/support/download/software/0/439/2371/). Extract that file and place it at the specified path. |
| 原厂说明书 / Factory manuals | 从 [KORG KAOSS DJ 下载页](https://www.korg.com/us/support/download/product/0/439/)获取 Owner’s Manual、Operation Guide 和更新说明。 / Obtain them from the [KORG KAOSS DJ downloads page](https://www.korg.com/us/support/download/product/0/439/). |
| 原厂 DSP / Factory DSP image | 这是原机 SPI 的读回文件，1.06 官方更新包不包含它。使用自己设备已有的完整原厂备份。原项目的 `read_spi_diagnostic.py` 需要已安装兼容的只读维护固件。已改装设备的当前读回不能代替原厂备份。 / Use a complete stock SPI backup from your own unit. Updater 1.06 does not contain this image. `read_spi_diagnostic.py` requires compatible read-only maintenance firmware. A dump from a modified unit is not a substitute for its stock backup. |
| 2.0.4 macOS 安装包 / macOS package | 从 [2.0.4 Release](https://github.com/gzproduction95-a11y/KaossDJ-G-OS/releases/tag/v2.0.4) 下载完整包。开发者可使用 [2.0.1 镜像重建 2.0.4](../tools/firmware-kit/Start%20Here.md)。 / Download the complete package from the release or [rebuild the images from 2.0.1](../tools/firmware-kit/Start%20Here.md). |
| 完整 2.0.1 VSB、DSP BIN 和签名安装器 / Complete 2.0.1 VSB, DSP BIN and signed installer | 从 [Release](https://github.com/gzproduction95-a11y/KaossDJ-G-OS/releases/tag/v2.0.1) 下载 macOS ZIP。开发者也可以按 [firmware-kit](../tools/firmware-kit/) 的说明用原厂 VSB 和 SPI 备份重建 2.0.1 镜像。 / Download the macOS ZIP from the [release](https://github.com/gzproduction95-a11y/KaossDJ-G-OS/releases/tag/v2.0.1). Developers can also use the factory VSB and SPI backup to reproduce the 2.0.1 pair locally with [firmware-kit](../tools/firmware-kit/). |
| 旧 T 系列和 R8 构建输入 / Earlier T-series and R8 build inputs | 需要原项目留存的已校验交付，自有备份优先。精确路径和散列见各版 `build*.py`。官方 1.06 不能直接代替这些阶段镜像。 / Use your own verified release archives. See each version's `build*.py` for the exact paths and hashes. Stock 1.06 is not a substitute for intermediate images. |
| 外部模拟与开发工具 / External emulation and development tools | [Unicorn](https://github.com/unicorn-engine/unicorn/releases)、[GDB 15.2](https://sourceware.org/pub/gdb/releases/)、[Binutils 2.42](https://ftp.gnu.org/gnu/binutils/)、[libusb](https://libusb.info/)、[Ghidra](https://github.com/NationalSecurityAgency/ghidra/releases)。构建方法见[开发说明](development.md)。 / See [Development](development.md) for build and setup details. |

没有这些设备镜像也可以构建 kaossdj-kantrol 和阅读使用说明。

You can build kaossdj-kantrol and read the manual without the device images.


## 模拟器的本地输入 / Local simulator inputs

[从 2.0.1 重建镜像](../tools/firmware-kit/Start%20Here.md)只需要公开的 2.0.1 包和工具链。只有运行整套历史测试时才需要下列本地文件。请使用自己留存、校验一致的备份。仓库不分发设备读回数据。

[Rebuilding from 2.0.1](../tools/firmware-kit/Start%20Here.md) only requires the published base package and the toolchain. The historical simulator suite also needs the following local inputs. Use your own verified backups. Device captures are excluded from the repository.

| 开发目录下的路径 / Path under `development/` | 用途 / Purpose |
| --- | --- |
| `incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin` | 原厂 SPI 备份，散列见下表。 / Stock SPI backup matching the digest below. |
| `incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip` | 历史 KDJ5 备份中的 `mcu-boot.bin`，由 [启动检查](../development/standalone-usb-recording/check_master_resident_startup.py)校验。 / Historical KDJ5 archive containing the boot image verified by the [startup test](../development/standalone-usb-recording/check_master_resident_startup.py). |
| `固件交付/` | 早期 T 系列本地测试基线及 `KaossDJ-G-2.0.1-Release/`、`KaossDJ-G-2.0.2/`、`KaossDJ-G-2.0.3/` 的成对镜像。后两组可用重建脚本生成。 / Historical T-series fixtures and the three named image directories. The rebuild script can generate the last two pairs. |

## 已验证输入 / Verified inputs

| 输入 / Input | 长度 / Bytes | SHA-256 |
| --- | ---: | --- |
| KORG 1.06 VSB | 45,312 | `a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5` |
| Stock DSP SPI | 983,040 | `efc8c62bd4dec34561f5abf87ceaa9c6a5e722b646eb52692f507184c2ae0a45` |

开发者已有兼容 USb 维护模式时，优先使用 kaossdj-kantrol 的「只读维护」读取 SPI 从 `0x0` 开始、长 `0xF0000`，连续两遍核对散列。检查结果与上表相同才可作为补丁输入。原厂 Controller USB 音频模式没有这个读回接口。

If compatible USb service firmware is already available, use kaossdj-kantrol's Diagnostics to read `0xF0000` SPI bytes starting at `0x0` twice. Use the backup as input only if both hashes match the table. The factory Controller USB audio interface does not expose that readback endpoint.
