# 耳机与主输出时间对照

**关闭效果，或效果已分配但手没有按下去，原厂 1.06、T4 和 T5 在 DSP 送出音频前都没有测到耳机提前。** 听到的差异仍需要确认。这里的时间终点是两路数字发送缓冲，模型看不到两个插孔和音箱发出的声音。没有给固件加固定延时。

按住低通滤波器时能够复现另一种现象。Cue 还是原来的声音，主输出已经变了，两者的波形最高点会错开。改变滤波器的位置，错开的量也变。耳机 Balance 拧到 Master 一端，听的就是处理后的同一份混音，模拟中依然同帧。对有变化的波形，相关峰的位置无法证明多排了几帧队。

## 在 GNU Blackfin 模型上实际运行的结果

| 场景 | 版本与覆盖 | 耳机 Cue 相对主输出 | 耳机 Master 相对主输出 |
| --- | --- | --- | --- |
| 效果关、效果分给两路但未触碰 52 号 | 1.06、T4、T5，A/B 单独送 RCA，12 组 | 0 帧 | 0 帧 |
| 同上，电脑开始录音 | T4、T5，RCA A/B，8 组 | 0 帧 | 0 帧 |
| 同上，电脑播放并录音 | T4、T5，四路及六路 USB 各自送 A/B，16 组 | 0 帧 | 0 帧 |
| 触发 01 号低通，X=64、Y=64 | 1.06、T4、T5 的 RCA 及 T4、T5 的 USB 四路与六路，14 组 | 波形相关峰早 36–46 帧，约 0.75–0.96 毫秒 | 0 帧 |
| 同一低通，X 改到 110 | 1.06、T5，RCA A，2 组 | 相关峰早 4 帧，约 0.08 毫秒 | 0 帧 |
| 同一低通，X 改到 25 | 1.06、T5，RCA A，2 组 | 相似度低，无法可信换算时间差 | 0 帧 |

- 相同条件下，各版本对应输出的波形哈希完全相同。原厂 1.06 独立模式没有本项目的 USB 播放和录音接口，跨原厂的比较只使用独立模拟输入。没有重刷原厂或接触真机。
- 36 组干声和未触碰用例各测左右声道。以实际写入主输出发送缓冲的波形为参考，Cue 最小绝对相关度 0.999999977。耳机分支在原厂输出指令内取负，比较时允许反相。无法据此断定两个模拟插孔的实际极性。触碰低通时，Cue 与关闭效果时的数字波形哈希仍一致。低通中央的相关度只有约 0.72–0.85。
- 用 48 kHz、每块 4 帧、每轮 320 块的连续运行。第 517–959 帧是左右不同的非周期标记。每组重跑没有标记的同一序列，减去启动信号余波，直接比较不同输出间的相对偏移。搜索范围为前后 240 帧。读出的左右声道未用播放原文件去推断绝对处理时间。输入 A 的模拟回送设置为 28 帧，沿用台架假设，不是本轮测得的硬件延迟。
- 原始回调在 0xE9EB4E。耳机音量、Balance、Cue 经过原厂控制例程，以稳定后的值开始。效果测试加载完整原厂预设，使用模拟搬运代替硬件 MDMA，跳过等待外设的调度。按下用例向音频算法送入满触压和指定坐标，未模拟面板扫描。USB 由历史实测启动标记和项目现有封包格式在 DSP 输入端重建，没有接入电脑实际 USB 传输。开录时每帧回传字与 Master 旋钮前的高 24 位一致。
- 反证用例包括关闭 Cue、关闭 Master、真正打开 52 号、切换固定和轮换 DMA，以及检测人工 0、1、4、28、97 帧位移。[验证记录](verify.log)

## 发送位置核实

用原厂及 T4、T5 镜像执行 0x26BC，读回[模拟寄存器和描述符](dma_config.json)。三版的 0x26BC 初始化区与 0xFFA09A6C 缓冲选择代码字节相同。两条 SPORT 发送控制为 0x4400 和 0x031F，每个 DMA 块都是 16 个 32 位字、三块轮转。测试台推进每条 DMA 的 NEXT_DESC 指针，由原厂代码实际选择目标。每次回调核对选择结果，随后按对象中真实指针读出音频。

| 用途 | 发送位置 | 核对依据 |
| --- | --- | --- |
| Master | SPORT0，DMA4，首描述符 FF800300，数据 FF8000C0 / FF800100 / FF800140，每帧 +4 和 +12 | 处理对象 +8，写出与 FF900060 旋钮后缓冲逐字一致，Master 归零后静音 |
| 耳机 | SPORT1，DMA6，首描述符 FF800360，数据 FF800240 / FF800280 / FF8002C0，每帧 +4 和 +12 | 处理对象 +12，来自原厂监听混合，Cue、Balance、耳机音量有效，Cue 不随 Master 归零 |
| USB 回录候选 | SPORT1 同一组，每帧 +0 和 +8 | 仅在录音会话生效后核对，位于 Master 旋钮之前 |

这些用途由代码路径和控制对照支持。真实两条 DMA 的相位、串行数据出现在引脚的时间、DAC 内部滤波、耳放和音箱的处理仍未测量。三缓冲相同不保证硬件同时发出，模型无法推导扬声器与人耳的距离。

## 现场差值怎么量

无需刷机。用同一块外置声卡同时录入两路相同的音乐。一边是 KAOSS DJ 的 Master 左声道，另一边是耳机左声道。请用适合声卡线路输入的线，耳机通道从低音量开始。保持效果关闭，避免把声卡录音监听再送回机器。第一轮将 Balance 拧到 Master，第二轮拧到 Cue 并选中放歌的 Deck。每轮保留几秒有鼓点和旋律的声音。两个文件必须从同一时间起录，不单独剪齐波形。

工具接受一个立体声 WAV，左为 Master，右为耳机。也接受同起点的两个 WAV，先 Master 后耳机。支持 16、24、32 位 PCM 和 32、64 位浮点，优先用 Python 3.12。按五个窗口检查，至少三段可靠且相差不超过两帧才给出结果。旧录音只有原文件和主输出，缺耳机这一路，无法替代该测量。

```sh
python3 check_wav.py 双通道录音.wav
python3 check_wav.py Master.wav 耳机.wav --json
```

## 复核

[主测量](measurement.json) · [RCA 录音开启](armed_rca.json) · [低通按下](touched.json) · [滤波位置对照](cutoffs.json) · [检查录音](check_wav.py)

在 standalone-usb-recording/six 运行，需先准备 t51/env.sh 指向的 GNU 模拟器、汇编器及 Python 依赖。

```sh
source t51/env.sh
bash t5/control/env.sh ../../t51/delay/measure.py --report ../../t51/delay/measurement.json
bash t5/control/env.sh ../../t51/delay/measure.py --versions T4 T5 --transports rca_rec --report ../../t51/delay/armed_rca.json
bash t5/control/env.sh ../../t51/delay/measure.py --routes hold1 --report ../../t51/delay/touched.json
bash t5/control/env.sh ../../t51/delay/measure.py --versions 1.06 T5 --transports rca --decks A --routes hold1,25,64 hold1,110,64 --report ../../t51/delay/cutoffs.json
bash t5/control/env.sh ../../t51/delay/check_dma.py
bash t5/control/env.sh ../../t51/delay/controls.py
python3 t51/delay/validate.py
python3.12 t51/delay/check_wav.py --selftest
```
