"""Install the fixed inactive recording layout and recover factory bytes on simulated NOR only."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
from unittest import TestCase

from check_dsp_master_runtime import (
    BLOCKS, DUMP, OPTIONS, assemble as assemble_dsp, banks, fixture, recording_overlay, run_elf, source,
)
from check_ep0 import request
from check_recording import HERE, assemble
from check_recovery_profile import STATE, WORKER, build_profile
from check_stock_sector_restore import (
    DONE, FAILED, compile_worker, connect_service, submitted, worker_job,
)
from offline_spi_nor import ERASE, PROGRAM, OfflineSectorNOR, SimulatedPowerLoss
from recovery_session import CAPABILITY, EXPECTED_IDENTITY, OUTSIDE_SHA, SECTOR, SIZE, outside_digest, read_twice

INSTALLER = pack("<4sIII", b"KDI1", 1, SECTOR, SIZE)
TARGET_SHA = "6afb2b1a7918235be156a0e9d1766ebf90d64721444b381b2e0587f2b007ce62"
FACTORY_REQUIRED = 12


def install_usb(vsb, application, pump, chip, original, target):
    """Test host for a particular native model. No system USB backend or file output."""
    usb, step, _, _ = connect_service(vsb, application, pump, chip)
    def control(*fields):
        return usb(request(*fields))
    assert control(0xc0,0xd7,0,0,16) == INSTALLER
    assert control(0x40,0xd8,0,0,0) is None  # factory-recovery request cannot start this service
    assert step() == (0,0,0,0) and not submitted(chip)
    parts = [control(0xc0,0xd6,part,0,size) for part,size in enumerate((56,44))]
    assert all(len(reply)==size for reply,size in zip(parts,(56,44)))
    assert parts[0][:8] == parts[1][:8] == b"KDP1" + EXPECTED_IDENTITY[1] + bytes(1)
    assert parts[0][8:12] == b"SFDP"
    quiet = lambda *_: None
    before = read_twice(control, quiet)
    if before == target:
        return
    if before != original:
        raise ValueError("模拟安装只接受完整原厂数据，受损扇区应先恢复")
    assert control(0x40,0xda,0,0,0) == b"" and not submitted(chip)
    for _ in range(320):
        result = step()
        if result[1] in (DONE,FAILED):
            break
    assert result == (0,DONE,0,0)
    assert read_twice(control, quiet) == target and chip.data == target
    assert [event[0] for event in submitted(chip)] == [ERASE] + [PROGRAM]*16


def run_readback(sim, asm, original, installed, restored):
    """Load the verified bytes of each NOR image, without reapplying the assembler overlay."""
    old_input, tagged = banks(17,8)
    def execute(archive, signal, *, patched=False, active=False):
        image, extension = source(archive)
        elf = fixture(image,extension,None,asm,signal,17,8,3,True,configured=active,installed=patched)
        return run_elf(sim, OPTIONS, elf, BLOCKS*192)
    stock = execute(original, old_input)
    assert execute(installed,old_input,patched=True) == execute(restored,old_input) == stock
    active = execute(installed,tagged,patched=True,active=True)
    for block in range(BLOCKS):
        old, new = (unpack_from("<48I", buf, block*192) for buf in (stock,active))
        assert old[:32] == new[:32] and old[33::2] == new[33::2]
        expected = tuple(x & 0xffffff00 for x in old[8:16]) if block >= 8 else old[32::2]
        assert new[32::2] == expected
    assert active != stock
    print("DSP executed the simulated flash readbacks: stock, inactive, active post-FX Master, then factory again.")


def check(sim, assembler, objcopy):
    original = DUMP.read_bytes()
    with TemporaryDirectory() as tmp:
        def compiler(source):
            return assemble_dsp(source, assembler, objcopy, Path(tmp))
        _, target = recording_overlay(original, compiler)
    assert sha256(target).hexdigest() == TARGET_SHA
    vsb = (HERE.parent / "official/KaossDJ_v0106.vsb").read_bytes()
    pump = assemble("recovery_foreground.S",(f"RECOVERY_STATE={STATE:#x}", f"RECOVERY_WORKER={WORKER:#x}"))
    rescue = build_profile(compile_worker(), pump)
    installer = build_profile(compile_worker(recording_install=True), pump, fixed_recording=target)
    case = TestCase()
    with case.assertRaises(ValueError):
        build_profile(fixed_recording=original)
    reversible = OfflineSectorNOR(original)
    install_usb(vsb, installer, pump, reversible, original, target)
    print("Native USB double reads matched the full factory image before and the fixed inactive layout after installation.",flush=True)
    unchanged = OfflineSectorNOR(reversible.data)
    assert worker_job(installer, unchanged).finish() == (DONE,0) and not submitted(unchanged)
    verify = OfflineSectorNOR(reversible.data)
    assert worker_job(rescue, verify).finish() == (DONE,0) and verify.data == original
    with TemporaryDirectory() as tmp:
        def compile_harness(source_text):
            return assemble_dsp(source_text, assembler, objcopy, Path(tmp))
        run_readback(sim,compile_harness,original,bytes(reversible.data),bytes(verify.data))
    # A distinct command and identity also separate both services in the other direction.
    other = OfflineSectorNOR(target)
    usb, step, _, _ = connect_service(vsb, rescue, pump, other)
    assert usb(request(0xc0,0xd7,length=16)) == CAPABILITY
    assert usb(request(0x40,0xda)) is None and step() == (0,0,0,0) and not submitted(other)
    for cut in range(1,18):
        chip = OfflineSectorNOR(original, cut_at=cut)
        with case.assertRaises(SimulatedPowerLoss):
            worker_job(installer, chip).finish()
        assert outside_digest(chip.data) == OUTSIDE_SHA
        assert chip.data != original and chip.data != target
        incomplete = OfflineSectorNOR(chip.data)
        assert worker_job(installer, incomplete).finish() == (FAILED,FACTORY_REQUIRED) and not submitted(incomplete)
        restored = OfflineSectorNOR(chip.data)
        assert worker_job(rescue, restored).finish() == (DONE,0) and restored.data == original
    print("All 17 torn installations refused a blind repeat; a fresh factory recovery restored the complete backup.")


if __name__ == "__main__":
    args = ArgumentParser(description=__doc__)
    args.add_argument("--sim", required=True)
    args.add_argument("--assembler", required=True)
    args.add_argument("--objcopy", required=True)
    options = args.parse_args()
    check(options.sim, options.assembler, options.objcopy)
