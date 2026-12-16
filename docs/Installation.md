# 安装步骤 / Installation

## 中文

1. 在 macOS 12 或更新版本上安装命令行工具与 libusb。用 Homebrew 时运行 `xcode-select --install` 和 `brew install libusb`。退出所有把 KAOSS DJ 作为声卡的软件。
2. 解压发布包。把 kantrol、VSB 和 BIN 留在同一文件夹。打开 kantrol，确认已经选中两份文件。支持完整安装了 T5.3–T5.7 的设备，以及 DSP 与已验证原厂镜像一致的 1.06 设备。kantrol 会核对升级起点。
3. 拨到 Standalone。按住 Browse 旁的 **A+B** 和中央 **Touch Pad Mode** 插回 USB。显示 **IPL** 后松手，点击「安装主控和 DSP…」。
4. 等 kantrol 提示第二步，再拔插 USB。这次只按 **A+B**，显示 **USb** 后松手。点「确认，安装 DSP」，等进度和读回校验完成。写入和校验期间保持连接。
5. 正常拔插一次，无需按键。若只完成了主控，在同一套文件中选「继续 DSP 安装…」。

## English

1. Use macOS 12 or later with the command line tools and libusb. With Homebrew, run `xcode-select --install` and `brew install libusb`. Quit apps using KAOSS DJ as an audio interface.
2. Extract the release ZIP. Keep kantrol, the VSB and the BIN together. Open kantrol and confirm both files are selected. The installer checks for a complete T5.3–T5.7 installation or a 1.06 device whose DSP matches the verified factory image.
3. Set Standalone. While reconnecting USB, hold **A+B** beside Browse and the central **Touch Pad Mode** button. Release at **IPL** and click **Install MCU and DSP**.
4. Reconnect only when kantrol prompts for the second stage. Hold just **A+B** this time and release at **USb**. Click **Confirm, install DSP** and wait for progress and readback verification to finish. Keep USB connected during writes and verification.
5. Reconnect normally without holding buttons. If only the MCU stage finished, use **Resume DSP** with the same pair.
