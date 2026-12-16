# T5.1 第二路效果的 DSP 总线复核

交付版 DSP 的 SHA-256 是 `e92136e990e5eca6c396df3686d66afc02ad85e96969d4109ccafcdacdad776c`。脚本用交付文件逐字节核对重建的 DSP，然后在指令模拟器中跑第二路效果启动、持续运行和释放。证据是固件字节与指令访问地址。

## 最值得验证的故障路径

T5.1 已将 5 KiB WORK 移到片内，但 16 KiB DATA 在 `0xCC0000`，原厂数据页属性 `0x20013` 使这段外部 SDRAM 禁用缓存。每四帧只有约 8,602 个 SDRAM 时钟周期。这个预算由固件采用的 516.096 MHz 核心频率和启动 `PLL_DIV=5` 换算。启动 `0xFFA00070` 写 `EBIU_SDBCTL=0x11`，与 16 MiB 控制器配置相符。实际芯片型号、片上时钟和物理 SDRAM 时序仍缺读数。[BF52x 硬件参考手册第 2-15 页](https://www.analog.com/media/en/dsp-documentation/processor-manuals/ADSP-BF52x_hwr_rev1.2.pdf#page=87) · [时钟配置](https://www.analog.com/media/en/technical-documentation/data-sheets/ADSP-BF522_BF523_BF524_BF525_BF526_BF527.pdf#page=17)

以下只计对这 16 KiB 的 32 位 CPU 请求。每个程序统计开始对音频产生作用时的前八帧，数字折算为四帧。`每次读取可用 SCLK` 假定整段实时预算全给这一批读操作。处理器手册给出的 32 位核心直读示例耗时 10 SCLK。示例包含特定 SDRAM 行处理成本，表中结果只能说明读压力有能力耗尽实时预算，不能替代实际访问延迟。数据写、音频运算、其他内存区、指令填充和 DMA 也要占用时间。

| 效果号 | DATA 读 | DATA 写 | 每次读取可用 SCLK |
| --- | ---: | ---: | ---: |
| 01 | 1,268 | 313 | 6.78 |
| 22 | 2,604 | 441 | 3.30 |
| 52 | 1,468 | 345 | 5.86 |
| 75 | 1,104 | 297 | 7.79 |
| 79 | 1,564 | 361 | 5.50 |

释放之后，模拟路由回到模式 0，上述工作区的持续访问也归零。因此该压力直接对应激活期间的破音。若释放后仍破音或音频侧控制持续失灵，还需要确认释放是否到达 DSP、处理是否卡在 DMA 等待、或者进入了 DSP 原厂的停机异常路径。ARM 驱动的屏幕在 DSP 停机时仍可能活动。

- 优化后的图沿用原厂忙等，在 `0xCD818C` 和 `0xCD8202` 读取 MDMA 的 `DMA_RUN`，返回路径没有超时。指令测试用同步 DMA 和空闲状态替身，无法制造这个忙等或四帧延时。
- 原厂异常入口 `0xFFA05A50` 处理若干 CPLB 异常。其余异常可进入 `0xEA1468 → 0xFFA08B90`，保存 `0xFF8039C0/C4/C8/CC` 后关闭中断并停在 `IDLE`。如果具备现场 DSP 调试口，`PC` 加这四项和 `SEQSTAT`、`RETX` 可区分指令异常、DMA 忙等和持续运行但超时。
- 首次加载会从原厂程序复制并修正 183,910 字节。另外按预设清零 0 到 4 个 768,000 字节延迟区。01、22 清零 0 个，52 清零 1 个，75 清零 2 个，79 清零 4 个。该工作由控制任务执行，实机上与音频处理的抢占和 SDRAM 仲裁仍待测量。它和持续数据读压力是两个时间窗口。
- `DMEM_CONTROL=0x100B` 时 Bank B 可作为 SRAM。`0xFF906C00` 的片内工作区落在相应范围，`0xCC0000` 也有有效的 supervisor 可写页。当前没有证据支持这些地址在原厂 supervisor 路径上缺页或写保护。现有局部栈测量绕过 VDK 调度和嵌套中断。GNU 脚本采用 virtual 模式，未按实机权限或缓存执行。

## 缓存方案的适用条件

用原厂启用写穿的 `0xE74000` 作为 DATA，五个预设的上述 CPU 计数、模拟 DMA 操作和开关边界一致，先前台架的 86 项音频参考比较通过。DATA 区在本次窗口内没有 DMA 写。**DMA 仍会读 CPU 刚更新的部分字节。** 五个预设的重叠长度分别为 24、24、44、48、72 字节。写穿缓存有写缓冲，验证必须覆盖源数据存储与实际启动 DMA 的先后顺序。采用经过验证的启动前屏障，或把共享数据保持在可直接访问的片内/非缓存区，可单独检查这条约束。[ADI 缓存与 DMA 说明](https://www.analog.com/media/en/technical-documentation/application-notes/ee-271_rev2.pdf#page=20)

[ordered_dma.py](ordered_dma.py) 只在复制到 `0xCD8000` 的实时图加入两个 DMA 启动前的 `SSYNC`。首个跳转放在原坐标 `0xFFA033FE` 的独立指令，先执行原来的 `P4=[P5++]`，再同步后返回。第二个跳转放在 `0xFFA03498`，原条件分支和可选的状态写入在附加段中执行，随后同步并进入原启动块。原来的两次启动后同步照常执行。两段 DMA 启动块的字节保持不变。旧 `0xFFA02B7E` 等指令继续更新 DMA 要读取的描述符字段，原厂实时图和 L1 指令均未改。写穿数据配置下的模拟结果见 [ordered_dma.log](ordered_dma.log)。[Analog Devices SSYNC 说明](https://ez.analog.com/dsp/software-and-development-tools/visualdsp/f/q-a/70275/how-to-use-the-ssync-function/216133)

用带顺序屏障的缓存变体跟踪 01、22、52、66、75、77、79、80、83，含两个激活状态分别 64 帧、释放与释放后 64 帧。DMA 依然只读 DATA。WORK 是观察到的 DMA 写/CPU 读共享区，保留 Bank B 片内位置。四个延迟区和尾音区也会被 DMA 写入，当前窗口未发现 CPU 读到 DMA 写过的字节，现有布局全部保留。[DMA 归属记录](dma_ownership.log)

可以在相同程序下比较保留 T5.1 布局和只调整 DATA 的候选。在真机区分首触、持续按住、松手三个阶段，同步记录音频任务实际 `CYCLES`、DMA 等待和控制心跳，有现成 DSP 读数时同时读异常记录。单次离线缓存变体的测试通过不证明真机已经修复。

## 复现

在 `standalone-usb-recording/six` 下执行，输出见 [sdram_fx.log](sdram_fx.log)。同一进程内用两次独立链接上下文，避免地址表缓存把旧地址带入缓存变体。仓库文件以外仅使用临时 ELF，不接设备也不签名。

```sh
source t51/env.sh
bash t5/control/env.sh ../../t52/audit/sdram_fx.py
bash t5/control/env.sh ../../t52/audit/sdram_fx.py --frames 64
bash t5/control/env.sh ../../t52/audit/ordered_dma.py $(seq 1 86)
bash t5/control/env.sh ../../t52/audit/dma_ownership.py 64 1 22 52 66 75 77 79 80 83
```
