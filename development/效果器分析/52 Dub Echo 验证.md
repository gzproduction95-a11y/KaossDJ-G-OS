# 52 Dub Echo 在 Blackfin 模拟器中的控制和参数

2026-12-14。以保存的原厂 1.06 SPI 备份为输入，运行原厂预设加载、触摸处理和参数计算代码。采集结果来自 DSP 工作内存。设备和固件镜像都没有写入。

[逐点数据](52%20Dub%20Echo%20XY逐点.csv) · [可复跑测试](check_dub_echo.py) · [完整原厂参数索引](原厂参数明细.csv) · [Korg 操作指南第 11 页](https://www.korg.com/download/jp/products/kaoss_dj/KAOSS_DJ_OG_j1.pdf#page=11)

后续已接入原厂效果处理的 DMA 搬运，并用同一段鼓导出原版、低反馈和一直按住的对照音频。 [鼓组试听与尾音测量](Dub%20Echo%20试听/试听说明.md)

## X 控制节拍延迟

X 是 DSP 收到的 0–127 坐标。X 越大，回声的目标延迟越短。两条延迟线收到同一个目标值。原厂预设中的 `SyncOn=1`，`S.Note1=S.Note2=17`，`Time1=Time2=19`。X 改写参数 `TimeRatio`。它先按定点数从 22 降至 15，延迟算法再舍入到整数查表，所以最终有八档。

| X | 舍入后的 TimeRatio | 相对四分音符 | 120 BPM 的目标时间 | 48 kHz 样本数 |
|---|---:|---:|---:|---:|
| 0–9 | 22 | 2 | 1,000 ms | 48,000 |
| 10–27 | 21 | 3/2 | 750 ms | 36,000 |
| 28–45 | 20 | 1 | 500 ms | 24,000 |
| 46–63 | 19 | 3/4 | 375 ms | 18,000 |
| 64–81 | 18 | 2/3 | 333.33 ms | 16,000 |
| 82–99 | 17 | 1/2 | 250 ms | 12,000 |
| 100–117 | 16 | 1/4 | 125 ms | 6,000 |
| 118–127 | 15 | 1/8 | 62.5 ms | 3,000 |

在 48 kHz 下，90 BPM 的两端读出 64,000 和 4,000 样本，140 BPM 读出 41,140 和 2,571 样本。44.1 kHz、120 BPM 读出 44,100 和 2,756 样本。表中是原厂系数计算出的目标值，连续音频中的平滑、调制及实际首个回声位置还需音频验证。

把 `SyncOn` 在临时副本中设为 0 后，48 kHz 下三个测试位置的两路目标都变为 13,680 样本，也就是 285 ms。在 90 和 120 BPM 下逐字一致。该实验保留 `Time1=Time2=19` 和其余时间参数。此时 X 仍写 `TimeRatio`，自由时间分支实际使用的是 `Time1/Time2`。

## Y 同时写四个参数

下表是 DSP 收到的 Y 从 0 增到 127 的结果。参数值以存储字除以 256 表示。Feedback 一栏和对应的内部反馈系数有各自的刻度，Fc 和 Resonance 也保留内部单位。

| DSP 参数 | Y=0 | Y=64 | Y=127 | 行为 |
|---|---:|---:|---:|---|
| TapeEcho Feedback | 50 | 64.109 | 78 | 连续上升，同时写两路反馈系数 |
| St Filter Fc | 61 | 78.637 | 96 | 连续上升 |
| St Filter Resonance | 77 | 75.484 | 74 | 略微下降 |
| TapeEcho Trim | 0 | 100 | 100 | 下半区推高，Y=64 起保持满值 |

以有符号 Q31 的比例表示，两条延迟线读到的 Feedback 系数从约 0.155 升至 0.377。Trim 在 Y=0 时系数为零。Y 因而既改变回授，也改变进入回声处理的电平。52 的滤波器预设把 BPF Level 设为 127，HPF、LPF、LPF24 Level 设为 0。

128 个实测点全部符合下列原始字公式。整数除法向下取整。

```text
TapeEcho TimeRatio   = 15*256 + (127-X)*(7*256)//127
TapeEcho Feedback    = 50*256 + Y*(28*256)//127
St Filter Fc         = 61*256 + Y*(35*256)//127
St Filter Resonance  = 74*256 + (127-Y)*(3*256)//127
TapeEcho Trim        = min(100*256, 2*Y*(100*256)//127)
```

固定 Y 扫遍 128 个 X，再固定 X 扫遍 128 个 Y。另测量包含中线两侧、边角和中心在内的 36 个组合位置。上述五个直接参数和延迟目标在所有这些位置符合各自的轴。轴的物理朝向仍需要面板或主控触摸采样验证。

## 触摸、松手及 Hold

原厂 `0xADE58E` 接收 X/Y 和触摸标志。普通松手时，有效触摸值降到零，效果图请求从 `0xF0` 切到 `0x0F`。反馈、延迟、Fc、Resonance 和 Trim 保留最后一笔计算值。再次按下回到 `0xF0`。启用 Hold 时，模拟中的有效触摸值和效果图请求跨过松手保持，直至控制状态发生变化。

原厂指南把 52 的 BPM Sync 标为支持、FX Release 标为关闭。上面的测试验证了触摸状态和切换请求，回声怎样退出、是否有短暂残留及其长度需要连续 PCM 才能判定。[Korg 原厂程序列表](https://www.korg.com/download/jp/products/kaoss_dj/KAOSS_DJ_OG_j1.pdf#page=11)

## 可复现的自定义实验

我在模拟器内存中把 Y 的 Feedback 两端从 50–78 改到 42–64，六组映射表均作同样调整。重新扫完 128 个 Y 后，每一点的回授系数都下降。相同坐标的延迟、Fc、Resonance、Trim、触摸状态和效果图请求逐项一致。这是对反馈映射的定点修改验证。42–64 是实验选择，尚未试听。

下面是两组模块的 43 个原厂参数。数值为存储值，带单位的标定仅在上文有实测结果。Y 和 X 标出的字段会被触摸逻辑覆盖。其余字段保留预设读数，部分还参与 DSP 内部调制。

| 模块 | 原厂字段和值 |
|---|---|
| St Filter 基础 | Dry:Wet 100，Trim 64，Fc 100 **（Y）**，Resonance 85 **（Y）** |
| St Filter 调制及驱动 | Mod Source 4，Mod Lag 54，Fc Mod Int 63，Drive 88，Drive Mod Int 63，Drive Tone 95 |
| St Filter 输出 | HPF Level 0，BPF Level 127，LPF Level 0，LPF24 Level 0，Thru Out Ch 0，HPF Out Ch 0，BPF Out Ch 0，LPF Out Ch 0，LPF24 Out Ch 0 |
| TapeEcho 时间 | TimeRatio 17 **（X）**，SyncOn 1，S.Note1 17，S.Note2 17，Time1 19，Time2 19，DelayLag 0 |
| TapeEcho 混合与回授 | Dry:Wet 100，OutLevel 55，Tap1 Level 90，Tap2 Level 90，Feedback 69 **（Y）**，Hi Damp 89，Lo Damp 44，Trim 100 **（Y）** |
| TapeEcho 饱和及输入 | Saturation 127，Gain 50，GainShift 4，PreLPF 101 |
| TapeEcho 调制 | LFO Wave 2，LFO Depth 60，LFO Speed 28，LfoReset 0，Spread 100 |

## 指令和复跑

- 原厂程序索引 51 载入第二阶段地址 `0xAED75E` 的 1024 字节记录。St Filter 槽的描述符为 `0xAD6774`，TapeEcho 槽为 `0xAD6364`。槽布局为滤波、磁带回声、三个静音槽。此布局本身不能确定音频连线。
- `0xFFA0B066–0xFFA0B0BE` 有七位坐标扩展和真实触摸入口调用。每个坐标扩展为 `(v << 9) + (v << 2)`。模拟从被调入口 `0xADE58E` 开始，使用同一个扩展。
- `0xADE4CC` 生成主轴事件 `0x42/0x43`。`0xADDFAE` 将轴各分半区，其中 `0x47` 给了 52 的 Trim。原厂映射处理器 `0xADDDD0` 查每条 28 字节映射记录并插值。
- 相对预设起点，`+0x106` 是 X 到 TapeEcho TimeRatio，编码端点 44→30，经目标字段的刻度换算后是 22→15。`+0x122` 是 Y 到 Feedback，端点 50→78。`+0x13E` 是 Y 下半区到 Trim。Y 到 Filter Fc 与 Resonance 分别在 `+0x192` 和 `+0x1AE`。每条记录存了六组端点，52 的上述五条映射各组端点相同。脚本在六个索引下分别复核了三个交叉位置。
- `+0x15A` 对应内部控制 `0x4C`，由 `0xE9D6A6 → 0xADE4AA` 的独立效果电平路径写入。它不属于上述手势直接控制的五个字段。`0x4D/0x4E` 以及触摸事件 `0x41` 另有映射记录。本文复核范围为普通 XY、触摸与 Hold。
- 时间回调 `0xB13718 → 0xAD8454 → 0xAD835A` 为两条延迟线计算 Q12 样本数。反馈回调 `0xB138A4 → 0xAD6B9A` 写两路 Q31 系数。Trim 回调在 `0xB13A40`，Fc 和 Resonance 的回调分别在 `0xB1C062` 和 `0xB1C040`。

在本目录执行 `python3 -B check_dub_echo.py --sim /path/to/run-target-signext --csv '52 Dub Echo XY逐点.csv'`。

台架取原厂代码执行加载、控制和系数计算。系统等待、互斥和硬件就绪条件由单线程台架提供。原厂音频任务没有接管待处理的效果图切换。尝试单独运行 TapeEcho 样本处理时未得到可用于判定的回声输出，所以没有将音频渲染计为通过。完整实时信号链、参数到 Hz 的标定、调制加入后实际声音、松手尾音和实机操作仍待验证。
