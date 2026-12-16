# 独立混音采样与 USB 读回

目标仍是独立模式插一根 USB 线，Mac 或 iPhone 就能录下 A、B 混合并经过效果器的立体声 Master，本机输出和 Controller 照常工作。上轮在模拟器里从实际原厂混音和一个原厂效果取得了旋钮后的数字样本。本轮解决的是怎样测出板上两路信号的顺序和返回延迟，避免把干声误送 USB 或引入回授。[Master 混音对照](Master到USB双处理器对照.md)

| 证据 | 观察 |
|---|---|
| 真机，既有结果 | 用户确认 48 kHz 测试版能干净录到单个 Deck。已通过用户机器两次读出相同的 DSP 程序。真机始终缺少 A、B 和效果同时进入 USB 的验证。 |
| DSP 指令模拟 | 在原厂独立音频回调内截取 576 个连续帧，相当于 48 kHz 下的 12 毫秒。八种场景各跑 146 次回调，包括原厂 St Tremolo 效果。每种场景检查的 28,032 个输出及混音缓冲字节都与对应的原厂运行相同。用于记录的额外内存不足时，原厂回调继续工作。[完整回调及分配验证](DSP取证空间与装载约束.md) |
| DSP 到 USB 的分段指令模拟 | DSP 在同一块缓冲计算 CRC32，将 18,432 字节音频连同描述符和校验值分为 1,318 个短包。接收端在同一个主控模拟实例中实际经过原厂 UART 中断、解析器及 USB 控制端点。主机测试程序拼回的描述符和音频与起点逐字节一致。面板消息先到时有优先权。未读的消息会保留，重读、重复确认、序号回绕和拒收过期确认均通过。[DSP 发送](DSP后台分片发送.md) · [主控接收](check_trace_uart_mailbox.py) · [USB 读回](check_trace_mailbox_ep0.py) |
| 声道识别，合成信号 | 一次给一个 Deck 接独立的立体声测试信号，可以分别识别这次连接的左右声道、极性和延迟。两次都接同一个输入、两路太像或无法唯一识别时会拒绝给出结果。测例里设定的延迟不能当作真机测量值。[两次采样的识别工具](deck_alignment.py) |
| 模拟音频程序损坏，原主控取证版 | 在两份内存副本上分别抹空混音代码所在的 4 KiB 和 DSP 启动区首个 4 KiB。让两根帧时钟停在相反电平。两种情况下，原主控 A+B 取证程序均通过真实时钟等待函数，然后经模拟 USB 两次读回目标和周边字节。仅出现读 ID 和读数据指令。电气总线能否在实际故障时让出、能否写回和断电恢复仍待验证。[恢复入口只读故障测试](check_recovery_readback.py) |

**目前的交付边界。** 这套短时记录用来校准接线。连续的 Master 录音仍走 48 kHz 数字音频通路。模型里的内部控制串口光发送一次原始校准记录就需要至少 16.45 秒，实际还要给面板消息让路。测试按偏移驱动 DSP 发送，尚未实现两颗处理器在真实调度下发起、确认和重传整个会话；接收程序和 USB 例程的模拟地址也尚未落实到联合固件。真机走线、CPU 时限、耳机和 iPhone 录音仍需验证。

对已存的原厂命令和公开更新资料进行复核后，尚未找到能通过 USB 把新程序暂时载入 DSP、断电即恢复的厂方入口。已识别的原厂批量数据命令用于音符与参数。已实测的早期 A+B 模式能读取外部存储。现有 GUI 经 IPL 安装主控应用。两者都尚未证明可以恢复写坏的 DSP 程序。本轮未向设备发送命令，也未生成新的刷机包。[原厂更新范围和临时装载核查](DSP回传与原厂更新边界.md)

只计采集回调与原厂初始化改写，两处代码都在已备份的 `0x70000–0x70FFF`。与原厂逐位比较，有 322 位需要从 0 变 1、513 位从 1 变 0。按 NOR 模型，这种改动需要擦除。单独放入这两段后原厂全区字和从 `0000` 变成 `5a01`。这个比较只在内存进行；后台发送、校准、主控安装布局以及整份镜像校验均另计。恢复工作必须覆盖完整擦除单元。[比较脚本](check_dsp_trace_observer.py)

## 从头复跑分段对照

在本目录运行。以下命令仅使用归档文件和模拟器。GNU Blackfin 模拟器、汇编器、objcopy 路径由三个环境变量提供；最后两条需要 Python Unicorn。临时文件保存的是模拟数据。

```sh
work_dir=$(mktemp -d)
python3 -B check_dsp_trace_observer.py --sim "$BFIN_SIM" --assembler "$BFIN_AS" --objcopy "$BFIN_OBJCOPY" --export "$work_dir/observer.bin"
python3 -B check_dsp_trace_tx.py --sim "$BFIN_SIM" --assembler "$BFIN_AS" --objcopy "$BFIN_OBJCOPY" --allocation "$work_dir/observer.bin" --wire-output "$work_dir/wire.syx"
python3 -B check_trace_mailbox_ep0.py "$work_dir/wire.syx" --observer-object "$work_dir/observer.bin"
python3 -B check_recovery_readback.py
```

本次完整回调的 18,448 字节冻结记录含描述符、PCM 和尾部 CRC32。CRC32 为 `3db4ef74`，整个记录的 SHA-256 为 `a1c8e844a69fe9f246ae292fe3b95e14ccea135ab9ecadbdf62cacca27ba2167`。DSP 与主控在各自的指令模拟器运行，中间传递实际生成的字节。DSP 连续发送测试全程复用同一块采样内存和同一环形队列，每段的 DMA 完成由夹具模拟。两颗处理器的物理串口、时钟、同时运行的调度和 Mac/iPhone 驱动不在该测量范围。
