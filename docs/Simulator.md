# 构建模拟器 / Build the simulator

## 中文

模拟测试台用 **Unicorn 执行 ARM 主控指令**，用 **GNU GDB 15.2 的 Blackfin 模拟器执行 BF527 DSP 指令**。项目提供 USB、SSI、EEPROM 模型和测试脚本。工具链可以独立构建，运行原机代码和完整回归还需要[本地设备镜像](External-Inputs.md)。

1. 安装 macOS 的 Xcode Command Line Tools、Python 3.12 和 GNU 编译所需工具。用 Homebrew 时可安装 `gmp mpfr libmpc`。
2. 下载 [GDB 15.2](https://sourceware.org/pub/gdb/releases/gdb-15.2.tar.xz) 和 [Binutils 2.42](https://ftp.gnu.org/gnu/binutils/binutils-2.42.tar.xz)。
3. 从仓库根目录执行下方命令。脚本核对上游 SHA-256，自动应用项目的 Blackfin 符号扩展补丁，并把产物放入 `six/t51/work/tools/`。

## English

The test bench uses **Unicorn for ARM instructions** and the **GNU GDB 15.2 Blackfin simulator for BF527 DSP instructions**. Project tests supply modeled USB, SSI and EEPROM behavior. Toolchain builds are independent of the device images. The full target regressions also need the [local inputs](External-Inputs.md).

1. Install Xcode Command Line Tools, Python 3.12 and the GNU build prerequisites. Homebrew can provide `gmp mpfr libmpc`.
2. Download [GDB 15.2](https://sourceware.org/pub/gdb/releases/gdb-15.2.tar.xz) and [Binutils 2.42](https://ftp.gnu.org/gnu/binutils/binutils-2.42.tar.xz).
3. Run the commands below from the repository root. The scripts check both upstream hashes, apply the project's Blackfin sign-extension fix and place local executables in `six/t51/work/tools/`.

```sh
workline=development/standalone-usb-recording/six/t51
bash "$workline/build-tools.sh" sim "/path/to/gdb-15.2.tar.xz"
bash "$workline/build-tools.sh" bin "/path/to/binutils-2.42.tar.xz"
python3.12 -m pip install --target "$workline/work/deps" unicorn==2.1.4 capstone==5.0.9 pyelftools==0.33
"$workline/work/tools/run" --version
"$workline/work/tools/as-new" --version
```

2.0.4 的离线结果和模拟边界见[测试报告](../research/2.0.4-validation.md)。

See the [test report](../research/2.0.4-validation.md) for 2.0.4 results and simulation limits.
