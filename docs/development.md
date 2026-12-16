# 开发与模拟 / Development and simulation

## 中文

- **kantrol**。运行 `bash development/modern-updater/build-gui.sh build`。需要 macOS、Xcode 命令行工具和 Python 3。生成 arm64/x86_64 通用应用和监视运行包。使用 USB 监视或安装还需本机 libusb。
- **固件**。T5.8 源码和回归入口位于 `development/standalone-usb-recording/six/t58/`。从 `six/` 运行 `bash t58/check.sh delta lamps continuity controller_check`，需要[外部文件](External-Inputs.md)中的精确镜像、Python 3.12、Unicorn、Clang 和 Blackfin 工具链。脚本沿用历史目录名与校验值，部分回归还需要私有设备样本。发布签名密钥由发布者本地保管。
- **模拟器**。ARM 使用 Unicorn。Blackfin 使用 GNU GDB 15.2 的指令模拟器和本项目的一处[符号扩展修正](../development/standalone-usb-recording/dsp_gain_reconstruction_sim.patch)。编译见[模拟器说明](../development/standalone-usb-recording/GNU-Blackfin模拟器.md)。USB、SSI 和 EEPROM 由测试程序提供模型，测试台不模拟整台硬件。旧脚本里的原机记录、录音、旧生成物与机器特定路径只用于历史复现。
- **重建 PDF**。从仓库根目录运行 `swift tools/render-manual.swift docs/manual.json docs/KaossDJ-G-2.0.1-User-Guide.pdf`。

## English

- **kantrol**. Run `bash development/modern-updater/build-gui.sh build` on macOS with Xcode command line tools and Python 3. This builds a universal arm64/x86_64 app and its monitoring bundle. USB monitoring and installation also require a local libusb.
- **Firmware**. T5.8 source and regressions are in `development/standalone-usb-recording/six/t58/`. From `six/`, run `bash t58/check.sh delta lamps continuity controller_check` after obtaining the exact [external inputs](External-Inputs.md), Python 3.12, Unicorn, Clang and the Blackfin toolchain. The scripts preserve historical paths and hashes. Some regressions also depend on private hardware captures. Release signing keys are kept by the publisher.
- **Simulation**. ARM uses Unicorn. Blackfin uses the GNU GDB 15.2 simulator with a [sign-extension fix](../development/standalone-usb-recording/dsp_gain_reconstruction_sim.patch). See the [simulator build notes](../development/standalone-usb-recording/GNU-Blackfin模拟器.md). Tests model USB, SSI and EEPROM around CPU instruction execution. Historical logs and scripts may refer to local recordings and generated fixtures.
- **Rebuild the manual**. From the root, run `swift tools/render-manual.swift docs/manual.json docs/KaossDJ-G-2.0.1-User-Guide.pdf`.
