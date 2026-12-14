# 开发与本地准备

仓库携带 1.1 的签名交付包和修改源码。安装、恢复以及重建需要从原项目放入以下本地文件。文件路径供现有安装和回归脚本使用。

| 本地路径 | 用途 |
| --- | --- |
| `firmware/official/KaossDJ_v0106.vsb` | 原厂 1.06 更新文件，安装时校验版本，恢复时写回 |
| `firmware/incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin` | 本机原厂外部闪存备份，用于安装、恢复和重建 |
| `firmware/incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip` | 启动区预检材料，用于离线重建 |
| `firmware/固件交付/通用诊断-一次安装测试/Master-47c42e0b-a398-447e-a73b-2dfb33f89481.json` | 原机 ADC 回放样本 |
| `firmware/固件交付/通用诊断-一次安装测试/Master-BE64B302-EAA6-41DB-9298-3E4B45FD5489.json` | 组合回归的第二份采样 |
| `firmware/固件交付/KDP8-R6/探针-20261214-024305-a4da64.json` | 帧标记回放样本 |

原厂更新文件和本机回滚镜像应通过现有脚本的 SHA-256 核验。测试环境需要 macOS 命令行开发工具、Python 3、Unicorn，以及 Blackfin 汇编器、objcopy 和指令模拟器。将下列工具路径替换为本机位置，即可进行离线构建检查。

```sh
cd firmware/standalone-usb-recording
python3 -B build_r8.py --assembler /path/to/bfin-as --objcopy /path/to/bfin-objcopy
python3 -B check_r8_audio.py --sim /path/to/bfin-sim --assembler /path/to/bfin-as --objcopy /path/to/bfin-objcopy
```

仓库根目录可执行 `shasum -a 256 -c SHA256SUMS` 校验交付文件。重新构建 GUI 使用 `sh firmware/modern-updater/build-gui.sh`。GUI 的原厂及诊断资源随已签名应用提供。发布签名私钥由维护者本地管理，构建后的镜像需要匹配 Git 版本中的签名才能用随附工具安装。

`main` 作为已确认版本基线。提交记录用于开发追踪，`v1.1` 标记本次可安装版本。
