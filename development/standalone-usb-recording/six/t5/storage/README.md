# T5 固件装载与离线复核

## DSP 与主控

T4 正常启动流的最后一个头位于 `0x7ffe8`。T5 在该位置放入 16 字节的 Blackfin IGNORE 记录，跳过 `0x7fff8–0x80fff`，从 `0x81000` 继续读取普通 LOAD 或零填充记录，再遇到原样的结束记录。镜像保留 `0x7fffe` 全片校验字。首扇区、原有两个入口和原有加载记录的物理位置保留。厂方定义 IGNORE 的字节数用于移动源指针。设备上的启动 ROM 行为和跨地址读取时序仍待实机验证。[ADI BF52x 硬件参考手册](https://www.analog.com/media/en/dsp-documentation/processor-manuals/ADSP-BF52x_hwr_rev1.2.pdf) · [ADI IGNORE 说明](https://ez.analog.com/dsp/blackfin-processors/f/q-a/56445/issue-with-ignore-flag-and-byte-count-in-block-header)

| 用途 | 地址范围（末地址不含） | 说明 |
|---|---|---|
| DSP SPI 追加区 | `0x81000–0x8b000` | 40 KiB 总预算。一个 LOAD 净载量 40,928 字节 |
| DSP SDRAM 扩展区 | `0xcc0000–0xd00000` | 两个 T4 启动流均无加载记录覆盖，运行地址归属由效果引擎验证 |
| DSP SDRAM 堆尾 | `0xe72000–0xe78000` | 有此区内的记录时，第 3 号堆只缩到最早的新增地址。原生分配器和 24 KiB 哨兵验证覆盖边界 |
| ARM SPI 载荷 | `0x8b000–0x8d000` | 5,864 字节，面板区和原主控常驻区一起校验。原始 T4 区块依然在 `0x80000` |
| ARM 面板运行区 | `0x20004370–0x200049f0` | 1,664 字节，含面板状态。T4 ARM 回放观察到该范围零 CPU 访问 |

ARM 冷启动沿用 T4 的原生 `0xd7f4` 读函数和六路开机配置。把 5,864 字节一次读到 `0x20004370`，用 CRC 校验整个载荷。通过后旧就绪字 `0x20004a40` 为 1，面板标记 `0x200049f0` 来自 CRC 覆盖范围。面板两个入口必须同时检查二者等于 1。校验失败会擦除两段 RAM，Controller 开机跳过 SPI 读取。模拟通过了合成 Thumb 指令执行、错误字节、空载荷及 Controller 分支。

## 安装顺序

A+B 维护写入器复用 T4 指令。目标和回退 VSB 各有固定完整的扇区表及双向 CRC，最多 43 项。安装 T5 时先写新增 DSP 数据，再启用新启动流，最后写 ARM 载荷。恢复原厂时先撤销 ARM 载荷，再撤销启动流并清除外部新增数据。T4 回退使用生成的配套 VSB 与原 T4 BIN，旧的维护表不覆盖 T5 新增扇区。仿真以整个 983,040 字节镜像校验交付和回退内容，并验证中断后重新进入维护模式恢复。

## API

在 `standalone-usb-recording` 中执行。所有命令使用本地工具和归档，无设备 I/O。涉及 Unicorn 时需要允许本地 JIT。

```sh
bash six/t4/env.sh -m t5.storage.qualify all
bash six/t4/env.sh -m t5.storage.regression panel mcu beat stress six probe btt recovery package
bash six/t4/env.sh -m t5.storage.arm_watch --scan mcu stress
```

`release.build(blocks, patches)` 返回内存里的 `Candidate`。字典键是 Blackfin 绝对地址，`blocks` 可传 bytes 或零填充的字节数，`patches` 在原有 LOAD 中做等长替换。将返回值交给 `regression.run(candidate, suites=...)` 即可使用该版本字节复核。候选功能测试通过以后，`pair.package` 可用现有项目签名流程打包，回归的 `package` 只检查临时辅助工具和配对数据。面板设置为易失数据。

`regression.verify_fixture(candidate, blocks, patches)` 检查继承的音频测试实际生成的 ELF，确认新增字节和补丁确实进入模拟器。该测试框架用直通或 Tremolo 适配器替换了 `0xffa03276` 的原厂效果调度，适用于检查 USB、Cue、测速、探针和旁路。双原厂效果串联由新 DSP 引擎的原生测试验证。
