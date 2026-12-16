# DualDeck T3 复核

这里是 T3 的离线构建和验收目录。交付说明见[先看这里](先看这里.md)，实测边界见[验证记录](验证记录.md)。与 T2 共用父目录的音频代码和 beat 的按键逻辑。T3 单独编译 SIX_TEST 分支，未更换 T1、T2 发布文件。

按本项目的 Python 3.12 环境配置 PYTHONPATH，依次包含 ..、../beat、../../离线研究/T1后续、../../离线研究/独立模式联测 以及已有 Unicorn 依赖目录。保留存档 IPL、官方文件、T1 和 T2 配套文件、Blackfin 工具和现代刷机工具。所有命令在本目录执行，不接设备。

- candidate.py 生成两个内存镜像并打印哈希。size_test.py 检查各段大小。side.py 和 side.S 提供 Blackfin 补丁。pack.S 和 local.inc 处理六路，load.S 处理启动档位，panel.S、meter.S、pulse.S 和 finish.S 处理测速。
- 依次执行 regress.py mcu、regress.py beat、regress.py stress、regress.py chain 和 regress.py replay。每项由 T2 的测试加载 T3 构建函数。保存同名日志，检查返回码。
- 运行 test_six.py、test_meter.py、extra.py、drums.py、upgrade.py，分别保存 six.log、meter.log、extra.log、drums.log、install.log。feed.S 只在模拟器生成输入时使用。
- release.py 仅读取固定哈希和通过记录，签名并核验配对，已存在交付目录时拒绝覆盖。后续复查直接执行 final_check.py、reopen.py、relay.py，分别保存 final.log、reopen.log、relay.log。archive.py 仅在首次交付时写入文档、核对清单和 ZIP，再解包验证。请保留原有交付物。
