# 在 Mac 上运行原厂音频指令

在这台 Mac 上，GNU GDB 15.2 自带的 Blackfin 模拟器成功执行了真机读取的 Master 旋钮查表函数。测试按打乱的顺序输入全部 128 个位置，执行每次调用后都从 DSP 指定的内存读取结果。128 个结果与原厂表逐字相同。位置 0、64、127 的结果分别为 `0x00000000`、`0x1FFFFFFF`、`0x7FFFFFFF`。

这里使用 BF527 指令模型和 virtual 环境。CPU 实际执行原厂指令，测试程序提供内存及函数输入。此项测试覆盖调音量使用的数值。板上的插孔、时钟、USB、音频连线，以及数字音量到模拟电平的关系，需要各自的证据。

查表测试使用间接调用。混音程序还使用相对调用。上游 GNU GDB 15.2 的 Blackfin 模型在这台 64 位 Mac 上对部分立即数的符号扩展结果有误，造成相对调用测试挂起。混音和 USB 联合对照使用修正过这一个宏的模拟器，正向和反向调用均有独立回归。下方命令构建的是上游基线；混音测试另需应用项目保存的修正并重编。[修正补丁](dsp_gain_reconstruction_sim.patch) · [复现步骤及回归对照](dsp_gain_reconstruction.md)

## 复跑

以下命令从 `KAOSS-DJ-1.06` 执行。本次临时编译目录还在时，可以直接使用该路径。

```sh
python3 -B standalone-usb-recording/check_dsp_master_lookup.py /private/tmp/kaoss-gdb-sim.9xq0c4pa/build/sim/bfin/run
```

如需重建，在空目录下载 GNU 的源码归档，核对发布公告给出的 SHA-256 后解包、构建。最终程序在构建目录的 `sim/bfin/run`，无须全局安装。[GNU 发布公告与校验值](https://sourceware.org/pipermail/gdb-announce/2024/000141.html)

```sh
curl -fLO https://sourceware.org/pub/gdb/releases/gdb-15.2.tar.xz
echo '83350ccd35b5b5a0cba6b334c41294ea968158c573940904f00b92f76345314d  gdb-15.2.tar.xz' | shasum -a 256 -c -
tar -xf gdb-15.2.tar.xz
mkdir build
cd build
../gdb-15.2/configure --target=bfin-elf --disable-gdb --disable-gdbserver --disable-gprof --disable-gprofng --disable-nls --disable-werror --without-zstd --with-system-zlib
make -j8 MAKEINFO=true all-sim
sim/bfin/run --version
```
