# KAOSS DJ 音频程序取证 · 2026-12-12

## 机器实际返回了什么

用户在 Standalone 位置按住 A、B 插线，报告屏幕未亮。Mac 在断开后重新发现 0944:0301，接口类别为 0xFF。设备响应了取证版的 KDJ3 只读请求。该响应可识别取证协议版本，不能区分使用同一签名的不同构建。

本次从地址 0x000000 至 0x0EFFFF 读取 983,040 字节。这是原厂校验覆盖的范围。先抽查四处，再从头到尾读两遍。两份内容逐字节相同，两遍结束后均复核了设备身份。运行时没有发送擦除或写入命令。

| 项目 | 实测结果 |
| --- | --- |
| SPI 存储器返回的 JEDEC ID | C2 20 15 |
| 两次抽读一致的起点，每处 60 字节 | 0x000000、0x000100、0x001000、0x0EFFC4 |
| SSI3 的 CR0、CR1、CPSR | 0x03C7、0x0002、0x0002 |
| GPIO D 的 DIR、AFSEL、DEN、PCTL、DATA | 0xD2、0x0D、0xDF、0x1101、0x9F |
| 原厂算法的小端 16 位累加和 | 0x0000 |
| 归档 SHA-256 | `efc8c62bd4dec34561f5abf87ceaa9c6a5e722b646eb52692f507184c2ae0a45` |

[本地原始读数](../incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin)

## 离线已核实

从偏移 0 开始解析，到 0x7FE14 结束（不含）。共 3,451 个 Blackfin 启动块，逐一检查了块头校验，1,665 块携带实际加载数据。两个启动阶段的块头分别在 0x000 和 0x39C，均指定入口 0xFFA00000。以下地址按第二阶段装载后的内存解释。

| 定位线索 | 内存地址 |
| --- | --- |
| 音频读写线程名 `kBfFrame_AudioIoThread` | 0x00E90780 |
| 效果线程名 `kBfFrame_AudioFxThread` | 0x00E907CC |
| `No Effect(Thru)` 效果名 | 0x00E80C74 |
| 两个串行音频口的配置指令 | 0x000027BE–0x00002818 |
| 读取当前收发缓冲区的程序 | 0xFFA09A6C |

程序里可以追到两组音频口和分别处理输入、输出的缓冲区。设备采集和程序解读均有可重复的证据。哪对输出在这块板上接到 Master 转换器、哪对可供 USB 主控采集，还要结合每个处理分支与已知真机测试确定。Master 旋钮对原厂 Audio Return 的测试结果不能直接外推到未来选定的取样点。

还查到了与物理 Master 联动的一对数字音频。独立模式下，处理函数从 0xFF900040 取立体声，用音量系数计算并把结果写入 0xFF900060，同时写入第一个串行音频发送口的两个位置（0xE9E730、0xE9E734）。使用 GNU Binutils 2.42 的 Blackfin objdump 复核了输出指令及 0xE9DAC0 的旋钮查表指令。用同一读数提取 0x00E83F80 的 128 个小端 32 位表项，确认单调上升。旋钮值 0、64、127 分别映射到 0、0x1FFFFFFF、0x7FFFFFFF。还需证明该处理点上游涵盖 A、B 和效果，以及如何把它送到 USB 读得到的位置。

[串行音频和混音线索](DSP串行音频与混音候选.md) · [音频芯片收到回送指令后做了什么](DSP回送命令取证.md)

## 用已保存的文件复核

在项目目录运行以下命令。第二条截取指定地址的程序，要求输出文件尚不存在。用带 Blackfin 后端的 GNU objdump 指定相同地址即可核对指令。

```sh
python3 -B standalone-usb-recording/inspect_spi_dump.py incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin
python3 -B standalone-usb-recording/extract_dsp_region.py incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin --address 0x26bc --size 0x256 --output /tmp/kaoss-sport-init.bin
bfin-elf-objdump -D -b binary -m bfin --adjust-vma=0x26bc /tmp/kaoss-sport-init.bin
```
