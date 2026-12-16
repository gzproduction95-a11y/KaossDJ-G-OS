# 独立模式的数字 Master 在哪里

**原厂音频程序里有一对受物理 Master 旋钮控制的立体声采样。** 独立模式每处理四帧，把这对声音写到 DSP 的 SPORT0 发送缓冲，每帧的两个偏移是 `+4`、`+0xC`。同一帧还有另一对采样，原厂把输入原样放在那里。这解释了为何主输出有混音，同时 Mac 可以只录到一路干声。下面的地址均为 DSP 加载后的地址。

## 两种模式执行不同的录音路由

主控对独立模式发 `B6 70 7F`，对 Controller 发 `B6 70 00`。音频端在 `0xE9DE68` 检查通道和值，再经 `0xE9EBE0 → 0xFFA09A4C` 选择处理对象。音频任务在 `0xFFA0027E–0xFFA0028A` 间读取当前对象和方法表，再调用其每块音频的处理函数。 [主控模式对照](阶段一记录.md) · [DSP 命令分发](DSP回送命令取证.md)

| 模式 | 对象和方法表 | 每块音频的实际处理函数 |
| --- | --- | --- |
| Standalone | `FF803D90`，表 `E80280`，函数指针在 `E80294` | `E9EB4E`，依次调用 `E9E792`、`E9E3FC`、`E9E63E` |
| Controller | `FF803ABC`，表 `E80198`，函数指针在 `E801AC` | `E9D1D4`，其两个分支都到达 `E9CFA0` |

Controller 的 `E9CFA0` 在 `E9CFD4–E9CFF6` 读取 `B6 71` 控制的 `FF803B64`。当值为零，选 `FF900040`；值为一，选 `FF903424`。在 `E9D0B6–E9D0C4`，左右样本清掉低八位后写到 SPORT1 TX 的 `+0/+8`。这与原厂 Audio Return 的用户实测一致，回录点在下文的 Master 增益之前。独立模式有自己的写入指令，每块在 `E9E91C–E9E942` 把各自 SPORT 接收的 `+4/+0xC` 直接复制至同一 SPORT 发送的 `+0/+8`。在这四处写入中没有查询 `B6 71`。改变这条命令并不能把原厂 Controller 的取样逻辑移植到独立模式。

## 从物理旋钮追到最后一对样本

| 原厂代码 | 指令显示的行为 |
| --- | --- |
| 主控 `0x5A40`；DSP `E9DC04 → E9DAC0` | 物理 Master 发送 `B6 16 value`。DSP 读取 `E83F80 + 4 × value` 的 32 位增益目标，写入 `FF803C0C`。位置 0、64、127 对应 `00000000`、`1FFFFFFF`、`7FFFFFFF`。 |
| 独立回调 `E9E3FC` | 按路由状态走四条分支，表 `E906AC` 指向 `E9E494/E9E4F4/E9E564/E9E5CE`。各分支把立体声结果放入 `FF900040`，调用混合函数 `FFA04DF8`，并按分支先后执行处理函数 `FFA03276`。如 `E9E5CE` 分支先混合，再将处理结果写到 `FF900040`。 |
| 交叉推子 `B6 17 → E9DC12 → E9DB36 → E9D3B0` | 和 Master 是不同的控制。通过 `E9D31A` 计算两路互补权重写到 `FF803B2C/3B30`。混合函数 `FFA04DF8` 的参数与初始化见 `E9E454–E9E4C0`、`E9D2DA`。 |
| `E9E6E0–E9E716` | 对 `FF900040` 的立体声调用左右峰值记录 `FFA09B34`。随后 `E9DAB2` 把两字写到 `FF803BFC/3C00`，调用末级 `FFA04F28`。 |
| `E9DADA`、`FFA04F28–FFA04F8C` | 初始化设置声道处理函数指针 `FFA031B0` 和平滑系数。末级先调用该处理函数，再用同一份当前增益乘左右声道，结果在 `FF803C04/3C08`。随后从 `FF803C0C` 读新的目标，与上一增益一起计算下一步的增益。 |
| `E9E720–E9E734` | 读取 `FF803C04/3C08`，同一对值同时写到块缓冲 `FF900060` 和 SPORT0 TX 每帧 `+4/+0xC`。另一对来自 `FF803CD0/CD4`，取负后写到 SPORT1 TX `+4/+0xC`。两对的来源可用实际写指令区分。 |

四帧小块内，`FF803C04/3C08` 每帧会被覆盖，`FF900060` 则保留四帧依次排列的八个 32 位字。做逐块离线对照时，后者能作为旋钮后参考，`FF900040` 对应末级之前。物理两路输入、不同效果插入位置与每个效果算法的声音仍待有区分度的输入向量复核。

## 串行口和实际缓冲区

`0x2558–0x2560` 将基址 `FF800000` 传入 `0x26BC`。`0x27BE–0x2818` 配置两个 SPORT，每个接收控制寄存器 1 为 `4404`、发送控制寄存器 1 为 `4400`，控制寄存器 2 均为 `031F`。其中 `001F` 为 32 位字宽，`0100` 启用第二条数据线，`0200` 启用立体声帧同步。`0x281A–0x2910` 设定四个 DMA 通道，每次传 16 个 32 位字，地址步进 4 字节。一块含四个立体声帧，每帧两组立体声，共四个字。 [Analog Devices Blackfin 硬件参考](https://www.analog.com/media/en/dsp-documentation/processor-manuals/ADSP-BF52x_hwr_rev1.2.pdf) · [SPORT 寄存器位定义](https://git.zx2c4.com/linux-dev/tree/arch/blackfin/include/uapi/asm/bfin_sport.h?id=7b47c66cfa203288c43851260edeeb0fae56f692)

| DMA | SPORT 方向 | 首描述符 | 三块数据的起点 | 处理对象的指针偏移 |
| --- | --- | --- | --- | --- |
| 3 | 0 接收 | FF800330 | FF800000、FF800040、FF800080 | +0 |
| 4 | 0 发送 | FF800300 | FF8000C0、FF800100、FF800140 | +8 |
| 5 | 1 接收 | FF800390 | FF800180、FF8001C0、FF800200 | +4 |
| 6 | 1 发送 | FF800360 | FF800240、FF800280、FF8002C0 | +0xC |

每个回调先调用 `FFA09A6C`。它读四个 DMA 硬件寄存器 `NEXT_DESC_PTR`，再取各描述符 `+0xC` 的软件缓冲指针；这一步将具体 SPORT 与各处理函数的真实读写联系起来。

## 送给 USB 还差哪一步

原厂 Controller 把可切换的录音来源送到 SPORT1 TX `+0/+8`，主控从 SSI2 取其 Audio Return。结合已有实机测试，这是目标回传通道的首要候选。独立模式在同一组槽位送出原输入。主控又把收到的采样用于本机回送，直接改写这对槽位可能改变送进混音器的声音。现有证据支持把 `FF900060` 作为数字 Master 参考，离线同时对比本地混音、另一组输出及 USB 回传；尚未证明原有两路模拟输入能在改写该通道后维持原样。IC7 第六脚的电气连接也未由照片连续追通。 [主控音频桥对照](check_dac_boundary.py)

## 如何复核

使用真机两次读取一致的 [SPI 文件](../incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin)，SHA-256 为 `efc8c62bd4dec34561f5abf87ceaa9c6a5e722b646eb52692f507184c2ae0a45`。从项目根目录运行，输出文件应为新路径。需要带 Blackfin 后端的 GNU objdump，以下示例截取独立模式的末级函数。

```sh
python3 -B standalone-usb-recording/extract_dsp_region.py incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin --stage 2 --address 0xe9e63e --size 0x136 --output /tmp/kaoss-dsp-master-stage.bin
bfin-elf-objdump -D -b binary -m bfin --adjust-vma=0xe9e63e /tmp/kaoss-dsp-master-stage.bin
```

同样截取 `0xE9DAC0` 长 `0x4E`、`0xFFA04F28` 长 `0x70` 可复核增益更新与乘法，截取 `0xFFA09A6C` 长 `0x40` 可复核 DMA 映射。本次证据来自对实机保存文件的离线指令和数据读取；没有写入设备、测量板上电气信号或验证 iPhone 录音。
