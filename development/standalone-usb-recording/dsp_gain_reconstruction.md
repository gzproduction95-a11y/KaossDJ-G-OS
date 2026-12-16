# 在音频芯片上重建一路原厂输入增益

把 Master 占用的一路 USB 回传改作录音时，独立混音器仍然需要该 Deck 按原厂音量处理过的采样。这一测试验证了其中的算术步骤。输入为原 ADC 的 24 位采样和主控返回的有符号 Q13 增益。144 字节的 Blackfin 函数输出原厂本机回送中会被 DSP 用到的高 24 位。调用前后在接口两端自行处理串行格式、对齐和极性。 [Blackfin 汇编](dsp_gain_reconstruction.S)

7,018 组输入各做三次独立计算。GNU Blackfin 模拟器运行新函数，Unicorn Cortex-M4 运行原厂 1.06 的 `0x8100 → 0xD54E`，Python 按 binary32 浮点规则计算参考值。三者的 24 位输出逐个相同。测试包含 128 组恰落在舍入中点的乘积。593 组用省略浮点舍入的简单整数乘法会得到不同结果，例如采样 −8191、增益 −8193 时简单算法输出 8191，原厂及新函数都输出 8192。 [复核脚本](check_dsp_gain_reconstruction.py)

该函数只在离线测试 ELF 中运行。音源和增益来自测试输入；实时能否将它们正确对齐、板上可用处理时间、USB 和本机输出是否都保持原样，均须另外验证。

## 模拟器与复跑

实测 macOS 的 64 位 `long` 会触发 GNU GDB 15.2 Blackfin 模拟器原版的立即数符号扩展问题。对 32 位操作数使用 `sizeof(long) * 8` 计算移位量超出目标位宽。两个极小的测试 ELF 向前／向后各 CALL 32 字节，本机的原版都超时。用 32 位掩码及 64 位中间差实现按目标位宽符号扩展后，两者均正常返回 47。该修改仅用于 Mac 上的 GNU 模拟器。 [模拟器源码修正](dsp_gain_reconstruction_sim.patch) · [GNU 模拟器下载与基础构建](GNU-Blackfin模拟器.md)

重新构建时，先在解包出的 GDB 15.2 源码根目录用 `patch -p1 < /path/to/dsp_gain_reconstruction_sim.patch` 应用这处修正，再在构建目录执行 `make -j8 MAKEINFO=true all-sim`。另需以 `--target=bfin-elf` 构建 GNU Binutils 2.42 的汇编器和 objcopy。完整三方对照还需能运行既有原厂 MCU 测试的 Unicorn Python 环境。

```sh
python3 -B standalone-usb-recording/check_dsp_gain_reconstruction.py \
  --assembler /path/to/bfin-elf-as \
  --objcopy /path/to/bfin-elf-objcopy \
  --sim /path/to/corrected/bfin-elf-run
```

每次正式比较前，脚本会先检查模拟器能否向前和向后正确 CALL。加上 `--dsp-only` 时仅运行 Blackfin 与 Python 对照。

## 四帧处理的时间预算

48 kHz 的四帧间隔为 83.333 微秒。固件自带的耗时统计代码在 `0xB0419C–0xB0422A` 引用两个 64 位常数（地址 `0xE9BF3C/44`），用 `0xFFA094D0` 乘 1,000,000,000，再用 `0xFFA08D8A` 除 516,096,000。结果传给带 `nsec` 的格式串。把相同常数交给这两个原厂函数在 GNU 模拟器执行，计数 0、516,096、516,096,000 分别得到 0、1,000,000、1,000,000,000 纳秒。由此可确定**固件估算耗时采用 516.096 MHz**。按这项标称值，四帧对应 43,008 个核心周期。

启动第一阶段 `0xFFA002C4–0xFFA00344` 两次调用 ROM `0xEF000038`，参数标志均为 `0x711`。按公开的 SysControl 结构，其 PLL_CTL 为 `0x2A00`，PLL_DIV 从 `5` 改为 `4`，核心一直取 PLL 的 21 倍输入时钟。这与 24.576 MHz × 21 相符。板上输入时钟、PLL 锁定及运行电平尚未实测。[SysControl 结构和参数位](https://git.ti.com/cgit/ti-linux-kernel/ti-linux-kernel-next/blame/arch/blackfin/include/asm/bfrom.h?h=ti-linux-4.14.y-next) · [PLL 倍频和分频位](https://kernel.googlesource.com/pub/scm/linux/kernel/git/jesper/cris/%2B/refs/heads/linux-next/arch/blackfin/include/asm/dpmc.h) · [Analog Devices 时钟说明](https://www.analog.com/media/en/technical-documentation/data-sheets/adsp-bf522_bf523_bf524_bf525_bf526_bf527.pdf#page=17)

修正过的 GNU BF527 模型运行两个候选内核，在区间前后读 `CYCLES` 并扣除相邻两次测量本身的一个模拟周期。复制内核的 72 字节按四帧展开，共 33 条指令、33 个模拟周期。下表的增益工作量含一次寄存器间接 CALL 及返回；每四帧要重建 8 个样本。指令数通过反汇编逐路径计数。[复制源码](dsp_master_copy.S)

| 输入例（采样，Q13 增益） | 单样本含 CALL/RTS 的指令 | 单样本模拟周期 | 八个同路径样本加复制的模拟周期 |
| --- | ---: | ---: | ---: |
| 静音，8192；或 −33，47 | 34 | 81 | 681 |
| 0x320123，8191（舍入后处于量程内） | 52 | 91 | 761 |
| −0x800000，32767（截幅） | 50 | 93 | 777 |

此内核输入相关的跳转只取决于是否需要舍入、舍入后是否截幅，小乘积无法截幅。三行覆盖全部可达控制流，两种符号共用条件传送指令。777 是这两个独立内核在该模拟器的最大分支成本，约为 43,008 的 1.81%。尚未计入参数装载、延迟识别和缓存、插入点保存现场、原厂效果算法、DMA 争用、不同存储区等待和其他线程，无法据此判定整机最坏负载下有多少余量。GNU CYCLES 模型默认每条普通指令一步，并另设分支等延迟，没有重现这块板实际的存储及中断时序。
