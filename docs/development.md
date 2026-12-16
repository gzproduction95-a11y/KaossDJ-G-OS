# 开发与模拟 / Development and simulation

## 中文

- **kaossdj-kantrol**。运行 `bash development/modern-updater/build-gui.sh build`。需要 macOS、Xcode 命令行工具和 Python 3。生成 arm64/x86_64 通用应用和监视运行包。使用 USB 监视或安装还需本机 libusb。
- 按[固件重建说明](../tools/firmware-kit/Start%20Here.md)使用 2.0.1 发布包和 Blackfin Binutils 重建 2.0.4 的 VSB 和 BIN。也可以核对中间版本和 Mac 上的签名配对。发布密钥由发布者本地保管。
- [2.0.4 模拟测试](../development/standalone-usb-recording/six/t61/)复用 t59 的调度和 t60 的尾音测试。备齐[历史镜像和外部文件](External-Inputs.md)、Python 3.12、Unicorn、Clang 和 Blackfin 工具链后，在 `development/standalone-usb-recording/six/` 运行 `bash t61/check.sh delta first ring gestures controller_check`。部分回归需要历史设备样本。设置 `KDJ_RELEASE` 为 2.0.4 解压目录的绝对路径后，可运行 `bash t61/check.sh host_panel install61`。参考[离线检查结果](../research/2.0.4-validation.md)。
- **模拟器**。ARM 使用 Unicorn。Blackfin 使用 GNU GDB 15.2 的指令模拟器和本项目的一处[符号扩展修正](../development/standalone-usb-recording/dsp_gain_reconstruction_sim.patch)。编译见[构建模拟器](Simulator.md)。USB、SSI 和 EEPROM 由测试程序提供模型，测试台不模拟整台硬件。旧脚本里的原机记录、录音、旧生成物与机器特定路径只用于历史复现。
- **重建 PDF**。从仓库根目录运行 `swift tools/render-manual.swift docs/manual.json KaossDJ-G-2.0.4-User-Guide.pdf`。

## English

- **kaossdj-kantrol**. Run `bash development/modern-updater/build-gui.sh build` on macOS with Xcode command line tools and Python 3. This builds a universal arm64/x86_64 app and its monitoring bundle. USB monitoring and installation also require a local libusb.
- [Rebuild both firmware images](../tools/firmware-kit/Start%20Here.md) using the 2.0.1 release and Blackfin Binutils. The same guide covers intermediate builds and signed pairing checks on macOS. Release keys stay with the publisher.
- [2.0.4 simulator tests](../development/standalone-usb-recording/six/t61/) reuse t59 dispatch and t60 tail tests. With the [historical images and external inputs](External-Inputs.md), Python 3.12, Unicorn, Clang and the Blackfin toolchain, run `bash t61/check.sh delta first ring gestures controller_check` from `development/standalone-usb-recording/six/`. Some regressions also require historical hardware captures. Set `KDJ_RELEASE` to the absolute path of the extracted 2.0.4 folder to run `bash t61/check.sh host_panel install61`. See [offline results](../research/2.0.4-validation.md).
- **Simulation**. ARM uses Unicorn. Blackfin uses the GNU GDB 15.2 simulator with a [sign-extension fix](../development/standalone-usb-recording/dsp_gain_reconstruction_sim.patch). See the [simulator build instructions](Simulator.md). Tests model USB, SSI and EEPROM around CPU instruction execution. Historical logs and scripts may refer to local recordings and generated fixtures.
- **Rebuild the manual**. From the root, run `swift tools/render-manual.swift docs/manual.json KaossDJ-G-2.0.4-User-Guide.pdf`.
