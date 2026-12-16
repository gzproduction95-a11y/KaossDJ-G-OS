此目录保存未发布的第一步舍入实验。两步规则的正式测试包见 ../t33。

# T3.2 自动测速按第二位四舍五入，保留一位小数

revision.py 先重建并核对 T3 文件，再把 snap.S 的三段代码写入两个已重定向的中断帮助函数尾部和自动测速提交入口，重算主控校验和。写入前核对 T3 按键代码长度及两个 SHA-256。DSP 必须和 T3 一致。

在 six/t32 下使用项目 Python 3.12，PYTHONPATH 依次包含上级 six、beat、standalone-usb-recording、离线研究/T1后续、离线研究/独立模式联测 和已有 Unicorn 依赖。test_snap.py 测边界和舍入全范围。fraction.py 运行两路带小数的合成节奏测试。test_meter_32.py、drums_32.py 复跑原有样本，区分测得的速度与实际应用的速度。run.py 复用 T3 的其余测试，参数为 install、mcu、beat、stress、chain、replay、six、extra。保存测试日志后 release.py 执行首次配对。交付后用 run.py 的 final、reopen、relay 核对实际文件，archive.py 生成并复核压缩包。已有版本保留不覆盖。
