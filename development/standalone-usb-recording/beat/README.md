# DualDeck T2 复核

本目录用于本地构建、离线测试和发布。用户说明见[先看这里](先看这里.md)，范围见[验证记录](验证记录.md)。上一版在 ../dualdeck。主控入口和公共音频实现位于父目录，T2 单独定义 BEAT_PANEL。trace.py 是针对已交付 T1 的观察脚本。

用项目 Python 3.12，设置 PYTHONPATH 包含父目录、../../离线研究/独立模式联测 和项目已有的 Unicorn 路径。需要原工程的设备预检归档、1.06 ELF、R10.3、T1、Blackfin 模拟器及编译工具。REA/Ghidra 查询结果及独立串口实验见[后续调查](../../离线研究/T1后续/README.md)。

1. 运行 build.py，核对长度、变更页和两个 SHA-256。check.py、check_beat.py、stress.py、chain.py、replay.py、install_test.py 的输出依次保存为 mcu.log、beat.log、stress.log、chain.log、replay.log、install.log。检查每次进程成功退出。stress.py 为积压的原厂 MIDI 分派单次模拟调用放宽了指令数上限，未改变固件。中断寄存器和端点均为模拟外围设备。
2. package.py 仅用于首次发布，固定哈希、读取通过记录、签名并用 VerifyPair.swift 复核。已有同名交付目录会拒绝覆盖。已有发布可直接运行 final_check.py 核对实际二进制和反复开关录音。不要通过删除已交付目录来重新打包。
3. 使用 archive.py 收入说明、证据和回退工具，生成只读核对清单及 ZIP。将压缩包解到临时目录，验证所有文件、两份工具签名和配对。该脚本也拒绝覆盖已有 ZIP。
