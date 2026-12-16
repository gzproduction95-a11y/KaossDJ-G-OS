# T5.1 复核与交接

原厂 1.06、T4、T5 的数字发送时差对照见 [delay](delay/README.md)，第二套效果工作区的证据和替代方案见 [dspaudit](dspaudit/README.md)。[使用说明](先看这里.md)和[验证边界](验证记录.md)随交付包同步。所有构建脚本均不访问机器。

- [candidate51.py](control/candidate51.py) 在临时目录使用 T5 面板源码，独立模式接管走带与转盘，保留 Pitch。用 [layout51](dspaudit/layout51.py) 隔离标志并重定位 WORK，保留原 DATA 区。只有内存中的候选受到修改。
- [tempo](tempo/__init__.py) 在原位置替换自动测速显示，结果期四拍。实现与断言见 [bpm.S](tempo/bpm.S) 和 [verify_tempo.py](tempo/verify_tempo.py)。
- [tx.S](control/tx.S) 原位替换 0xB50C..0xB543。原厂按消息长度比较剩余空间的规则不变。空间不足时独立模式跳过本条 USB MIDI 输出，继续本机处理，Controller 仍调用两个原厂服务重试。没有改变 MIDI Clock 的收发函数。控制器和正常队列按字节做了对比，不能据此外推所有主机的端口行为。边界条件是原厂空位计数包含环形队列保留格，恰好相等时的末字节行为仍沿用原厂，不保证拥塞时普通 MIDI 消息完整送达。
- 冷启动后的第一下空键未在正常队列复现。人为填满队列能看到旧固件卡在相同发送位置，不能由此断定实机也处在同一条件。故障报告中的音频失真与面板仍工作的组合尚未由整机模拟复现。
- [accept.log](proof/accept.log) 为正式配对的运行记录。测试框架沿用 T5 输出文字，身份按哈希识别。[arm51.log](proof/arm51.log) 包括同一 DSP、旧 MIDI 发送器的故障注入恢复，主控哈希 769c9d5d 开头。日志中的旧版 stopped 行为主动停止模拟等待。proof/investigation 保留早期现场记录，包括回放台架缺少主机接收和过严的已停止声部断言，后续已用有效标志重新核验。
- 使用同一份 DSP 做了 24 组时差复核和 6 组实际串联。原始计数包含模拟的同步 DMA 复制，重载下超出四帧标称预算，不能折算成硬件余量。未声称实机故障已治愈。

在 standalone-usb-recording/six 运行。主控模拟需要 macOS 允许本机 Unicorn JIT。构建环境 Python 3.12、unicorn 2.1.4、capstone 5.0.9、pyelftools 0.33 位于独立 work/deps。编译工具的可运行文件在 work/tools。若重做编译或重建内存追踪版，先用 bash t51/build-tools.sh bin 和 bash t51/build-tools.sh sim 恢复构建树。两个 GNU 源码包保留为 work/*.tar.xz.mirror，脚本先验 SHA-256，再给 GDB 应用项目的符号扩展补丁。归档来源为 [GNU 镜像](https://mirrors.tuna.tsinghua.edu.cn/gnu/)，参见 [GDB 15.2 公告](https://sourceware.org/pipermail/gdb-announce/2024/000141.html) 和 [Binutils 2.42 公告](https://sourceware.org/pipermail/binutils/2024-January/132213.html)。

```sh
source t51/env.sh
bash t5/control/env.sh "$K51/control/candidate51.py"
bash t5/control/env.sh "$K51/control/busy_panel.py"
bash t5/control/env.sh "$K51/control/verify_arm51.py"
bash t5/control/env.sh "$K51/control/accept51.py"
bash t5/control/env.sh "$K51/control/verify_dsp51.py" align series
python3.12 t51/delay/validate.py
python3.12 t51/delay/check_wav.py --selftest
```

本机发布脚本 [package51.py](control/package51.py) 仅接受已固定的三个哈希。stage 生成签名、检查主包和回退包，publish 在最终记录到齐后生成压缩包、解包核对 Swift 加载器和权限，然后移到固件交付目录。不会覆盖已有交付。
