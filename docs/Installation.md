# KaossDJ-G 2.0.4

## 安装

1. 退出所有把 KAOSS DJ 当作声卡的软件。使用 macOS 12 或更新版本。若这台 Mac 已能用 kaossdj-kantrol 安装 DSP，跳过环境准备。首次使用需要命令行工具提供的 Python 3 和 USB 通信库 libusb。已安装 Homebrew 时，缺哪项就运行对应命令 `xcode-select --install` 或 `brew install libusb`。
2. 解压后打开同一文件夹里的 **kaossdj-kantrol**。确认选中 **KaossDJ-G_OS204.vsb** 和 **KaossDJ-G_DS204.bin**。从 2.0.3 升级也要完成两步。不要混用旧文件。
3. 把开关拨到 Standalone。按住 Browse 两侧的 **A + B** 和中央 **Touch Pad Mode**，再插 USB。屏幕显示 **IPL** 后松手，点「安装主控和 DSP…」。
4. 等 kaossdj-kantrol 提示第二步，再拔 USB。这次只按住 **A + B** 插回，看到 **USb** 后松手。点「确认，安装 DSP」。写入和读回校验期间不要拔线。
5. 提示安装完成后，正常拔插一次，不按键。若只完成了本版主控安装，用同一套文件点「继续 DSP 安装…」。

## Installation

1. Quit all apps using KAOSS DJ as an audio interface. Use macOS 12 or later. If kaossdj-kantrol already installs DSP images on this Mac, skip the setup. A first install needs Python 3 from Command Line Tools and libusb for USB communication. If missing, use `xcode-select --install` for the tools and `brew install libusb` with Homebrew for libusb.
2. Extract the ZIP and open **kaossdj-kantrol** in this folder. Check that **KaossDJ-G_OS204.vsb** and **KaossDJ-G_DS204.bin** are selected. Complete both stages even when upgrading from 2.0.3. Keep this pair together.
3. Set the switch to Standalone. Hold **A + B** beside Browse and **Touch Pad Mode** while connecting USB. Release at **IPL** and click **Install MCU and DSP**.
4. Wait for the second-stage prompt before unplugging USB. Reconnect while holding just **A + B**. Release at **USb** and click **Confirm, install DSP**. Stay connected until writing and readback verification finish.
5. After installation completes, reconnect without holding any buttons. If only this version's MCU was installed, choose **Resume DSP** using the same files.
