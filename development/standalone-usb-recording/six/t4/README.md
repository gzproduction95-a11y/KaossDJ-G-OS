# DualDeck T4 工程复核

交付目录为 [DualDeck-T4](../../../固件交付/DualDeck-T4/)。操作与限制见 [先看这里](先看这里.md) 和 [验证记录](验证记录.md)。ZIP 校验记录见 [logs/publish.log](logs/publish.log)。

## 构建与边界

integrated.py 重建并核对 T3.3 后应用本目录补丁。ui.S 复用面板原预设选择和显示流程，52 号按住 Mode 顺时针一格只发一次串联命令。monitor.S 处理 40 字节的固定查询，前台只在请求时发送 DSP 采集命令。probe.S 在混音路径内冻结一组 DSP 数据。t4_reader.py 校验数据标识、会话和分片，再解出报告。各子模块的说明如下。

- [fx](fx/README.md) 记录双效果上下文、历史区、锁定参数和切换边界。
- [btt](btt/README.md) 记录音源、轻量算法、时间窗和返回校验。legacy.py 从 T3.3 的测试源中提取鼓和节奏生成函数，复核新 DSP 及主控的最终测速值。
- [storage](storage/README.md) 记录装载空间、堆边界、配对、分区和回退要求。

## 在项目原目录复核

需保留 T3.3、归档 IPL、主控和 DSP 原始文件、BTT 测试素材、ARM 和 Blackfin 工具链、GNU 模拟器及 Python 3.12 环境。若临时依赖目录已变，先将 KDJ_DEPS 设为已有项目 Python 依赖路径。以下从 six/t4 执行，不打开真机。主测试建议分别输出到另一个日志目录，保留冻结记录。

```sh
export T4_STAGE="$PWD/../../../固件交付/DualDeck-T4"
bash env.sh -c 'from publish import *; qualify(FINAL); checksum(FINAL); check(FINAL)'
bash env.sh btt/regression.py "$T4_STAGE"
bash env.sh btt/legacy.py
bash env.sh btt/overlap.py
bash fx/env.sh qualify.py
bash env.sh test_ui.py
bash env.sh test_probe.py
bash env.sh test_reader.py
bash env.sh storage/qualification.py
bash env.sh storage/native_read.py
for item in mcu beat chain stress replay extra six snap final reopen
do
    bash env.sh validate.py "$item" || exit 1
done
```

package_t4.py 仅用于首次生成指定散列的候选交付目录。publish.py 需要全部候选测试日志，先解包比对并验证，再移入最终目录。这两个入口都会保护已存在的交付目录。后续版本使用新目录并独立复核，避免修改本版配套的安装或回退文件。
