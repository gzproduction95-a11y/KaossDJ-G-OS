# DualDeck T5 工程复核

本工程基于同一项目的 DualDeck T4 文件生成。交付目录在 [DualDeck-T5](../../../固件交付/DualDeck-T5/)，[操作指南](先看这里.md)和[验证范围](验证记录.md)与包内一致。只认可当前 control/delivery.py 固定的两个 SHA-256 和同目录的回退配对。早期实验在 workbench，所有允许同号串联的测试版本均已作废。

## 实现

- [主控](panel/README.md)在原面板分发与串口出口跟踪有效触摸。两个槽记录实际发声的来源和编号，分配有独立的 14 个位置。中央、转盘和走带调用不能同时使用相同编号。
- [DSP 控制](panel/dsp/controller.S)在原生消息接收和前台队列之间合并快速 XY 消息。判断已提交的主级、第二级、中央 Hold 和实际装载编号。拒绝重复开始并清空对应待办。原生切换期间保留已有转盘，选到音色时退回原厂路径。
- [装载器](control/loader.py)与 [重定位](control/shadow.py)从项目内基线生成第二套控制上下文和独立的延迟区，首次调用在 DSP 上还原重定位内容。[音频调度](engine/README.md)按实际触发顺序串接两级。engine 内同号的计时记录仅用于工程开发时的上限分析。交付版主控和 DSP 阻止同号调用。
- [循环历史](control/rolling.py)保留可用的预触发音频，供指定回看型 Looper 快速启动。主控和 DSP 写入、扇区验证与恢复见 [存储模块](storage/README.md)。
- [发布检查](control/delivery.py)以本机原有工具签名，解包校验 GUI、入口权限、安装器、固件文件和回退包。脚本不运行真机安装。已有交付不会被覆盖。

## 复核入口

在本目录的 control 中使用项目已有的 Python、ARM 汇编、GNU Blackfin 模拟和本机 Swift 环境。可用 KDJ_DEPS 指向已有的 Python 依赖。以下命令打印测试输出。Unicorn 仿真需要本地 JIT。

```sh
bash env.sh unique.py
bash env.sh duplicate_audio.py
bash env.sh -m t5.panel.dsp.check_controller
bash env.sh verify.py
bash env.sh verify.py --warm --rate 44100
bash env.sh verify.py --frames 8192 14 15 24 63 73 78 79 81 84 85 86
bash env.sh test_rolling.py
bash env.sh matrix.py
bash env.sh history_matrix.py
bash env.sh rank.py
bash env.sh joint.py
bash env.sh joint.py 79 33 3 32768
bash env.sh joint.py 33 79 3 32768
bash env.sh legacy.py
bash env.sh legacy.py --dynamic
bash env.sh regress.py panel
bash env.sh regress.py recovery read package mcu beat stress six chain replay extra snap probe btt
bash env.sh sessions.py
bash env.sh origins.py
bash env.sh delivery.py gate
```

`proof` 中的原始日志对应本次构建。`sessions.py` 和 `origins.py` 优先核对签名暂存目录，发布后读取正式目录。包装只由 `delivery.py stage` 和 `delivery.py publish` 显式触发，要求目标目录和 ZIP 尚不存在。现有交付的复核不需要重新签名。
