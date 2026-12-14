# GZver 1.1 实机与离线验证

用户实测确认 R8 可以在 Mac 和 iPhone 录下 Standalone 混音。录音包含 A、B 与效果，取样点在 Master 旋钮前。

## 模拟 Master 延迟

各对音频在 48 kHz 下用波形对齐，核对多个鼓点。开启 USB 录音时由 REAPER 打开 KAOSS DJ 作为输入，Ableton Live 继续从模拟 Master 输出录入。

| 实机连接 | 源轨至回录 |
| --- | ---: |
| 声卡输出直接回录 | 约 21.82 ms |
| 经过 KAOSS DJ，关闭 USB 录音 | 约 23.52 ms |
| 经过 KAOSS DJ，开启 USB 录音 | 约 23.52 ms |

相对声卡直连，经过 KAOSS DJ 的路径多约 1.7 ms。两次经 KAOSS DJ 的测试延迟在 48 kHz 的一个采样点精度内一致。

离线回归涵盖原厂 Controller 路径、音频处理、录音开停、维护显示和模拟恢复。真机掉电恢复尚未验证。[R8 离线验证](../firmware/standalone-usb-recording/KDP8-R8验证.md)
