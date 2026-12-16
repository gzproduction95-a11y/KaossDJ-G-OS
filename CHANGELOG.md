# 版本记录 / Changelog

## 2.0.4

独立模式下，在转盘或快捷键的尾音期间，第一次触碰中央 XY 板即可切换到中央效果。按住并移动时保持生效。[发布说明](docs/releases/v2.0.4.md) · [离线验证](research/2.0.4-validation.md)

In Standalone, the first center XY touch takes over from a fading wheel or shortcut effect and stays active through motion. [Release notes](docs/releases/v2.0.4.md) · [Offline validation](research/2.0.4-validation.md)

### 2.0.3 · 中间版本 / Intermediate build

转盘和快捷键松开后保留原厂延迟和混响的自然尾音。工具更名为 kaossdj-kantrol，支持自动选取同目录文件和拖放。

Delay and reverb tails continue naturally after releasing a wheel or shortcut. The updater is now kaossdj-kantrol, with automatic selection of adjacent files and drag and drop.

### 2.0.2 · 中间版本 / Intermediate build

修复转盘或已分配按键调用效果时，DSP 可能一直等待加载完成的问题。

Fixed a DSP loading stall when selecting an effect with a wheel or assigned button.

## 2.0.1

独立模式按键亮灯、换效果期间原声连续、kantrol 修改保存提示。详见[中英文发布说明](docs/releases/v2.0.1.md)。

Standalone button lamps, uninterrupted dry audio while switching effects, and clearer kantrol persistence status. See the [bilingual release notes](docs/releases/v2.0.1.md).

## 2.0

### 中文

- 从 R8 的旋钮前 USB 回录延伸到双 Deck USB 播放、独立 RCA/USB 切换，以及六出档独立耳机 5/6。
- 加入 USB MIDI Clock、中央 Looper 量化、Tap+A/B 分通道测速。
- 16 个单效果槽。两颗 Loop/Hot Cue 等效，原 Shift 成为可分配键。支持机身和 kantrol 分配，以及受支持设备上的保存。
- kantrol 2.3 将升级、实时监视、效果分配和只读维护放入同一界面。DSP 安装显示进度。
- T5.7 与 T5.6 的 Controller 对照及共用 DSP 字节比较通过。T5.7 真机验收待完成。

### English

- Extends R8 pre-Master recording with dual-deck USB playback, independent RCA/USB switching and dedicated headphone outputs 5/6 in six-output mode.
- Adds USB MIDI Clock, center-pad looper quantization and per-deck Tap+A/B tempo detection.
- Provides 16 single-effect slots. Both Loop/Hot Cue buttons act as Shift. Both former Shift keys are assignable. Program slots on the device or in kantrol, with persistence on supported hardware.
- kantrol 2.3 combines firmware installation, live monitoring, FX assignment and read-only maintenance, with DSP install progress.
- T5.7 passed Controller regression against T5.6, including byte comparison of shared DSP code. Hardware acceptance for T5.7 is pending.

## 1.1

R8 实机验证了独立模式下旋钮前的 USB Master 回录。1.1 是项目的上一个版本。

R8 verified pre-Master-knob USB recording in Standalone on hardware. Version 1.1 is the project's previous release.
