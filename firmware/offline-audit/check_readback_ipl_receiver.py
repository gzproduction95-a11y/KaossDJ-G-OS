"""Execute the read-back 1.06 IPL application writer with simulated packet arrival and NOR."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from
from zipfile import ZipFile

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                              UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
                              UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M4)

ROOT = Path(__file__).resolve().parents[1]
BOOT_SHA = "cb4dc5bc17fd99c09ddd06ebe5d190160cee07ad9fdb3e306a804c7bd2ed6b00"
START, END, PAGE, PACKET = 0x5000, 0x10000, 0x400, 0x100
WRITER, POLL, PANEL = 0x1540, 0x3a76, 0x3562
CONTEXT, BUFFER = 0x20000910, 0x20004000
RETURN = 0x01000800
IPL_PAGE = 0xc800


def machine(boot, application):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    cpu.mem_map(0, END)
    cpu.mem_write(0, boot+application)
    cpu.mem_map(0x20000000, 0x6000)
    cpu.mem_map(0x01000000, 0x1000)
    cpu.reg_write(UC_ARM_REG_SP, 0x20005ff8)
    return cpu


def replay(boot, original, packets, *, cut=None):
    cpu = machine(boot, original)
    cpu.mem_write(0x0100002c, pack("<I", 0x01000100))
    erase, program = 0x01000400, 0x01000402
    cpu.mem_write(0x01000100, pack("<I", program | 1))
    cpu.mem_write(0x0100010c, pack("<I", erase | 1))
    cpu.mem_write(erase, bytes.fromhex("70 47 70 47"))
    cpu.mem_write(CONTEXT+0x10, pack("<I", START))
    incoming = iter(packets)
    state = None
    trace = []
    n_packets = 0

    def peripheral(machine, address, _size, _data):
        nonlocal state, n_packets
        if address == POLL:
            item = next(incoming, None)
            if item is None:
                state = "waiting"
                machine.emu_stop()
                return
            at, data = item
            assert at % PACKET == 0 and len(data) == PACKET
            n_packets += 1
            machine.mem_write(BUFFER, data)
            machine.mem_write(CONTEXT, pack("<4I", 1, 0, BUFFER, at//PACKET))
        elif address == erase:
            at = machine.reg_read(UC_ARM_REG_R0)
            assert START <= at < END and at % PAGE == 0
            trace.append(("erase", at, n_packets))
            machine.mem_write(at, b"\xff" * PAGE)
            if cut == ("erase", at):
                state = "cut"
                machine.emu_stop()
                return
            machine.reg_write(UC_ARM_REG_R0, 0)
        elif address == program:
            source = machine.reg_read(UC_ARM_REG_R0)
            at = machine.reg_read(UC_ARM_REG_R1)
            size = machine.reg_read(UC_ARM_REG_R2)
            assert START <= at <= END-size and size == PAGE and at % PAGE == 0
            old = machine.mem_read(at, size)
            data = bytes(machine.mem_read(source, size))
            assert all(a & b == b for a, b in zip(old, data))
            trace.append(("program", at, n_packets))
            machine.mem_write(at, data)
            if cut == ("program", at):
                state = "cut"
                machine.emu_stop()
                return
            machine.reg_write(UC_ARM_REG_R0, 0)
        machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

    for address in (POLL, PANEL, erase, program):
        cpu.hook_add(UC_HOOK_CODE, peripheral, begin=address, end=address)
    cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
    cpu.emu_start(WRITER | 1, RETURN, count=2_000_000)
    if state is None:
        assert cpu.reg_read(UC_ARM_REG_PC) == RETURN
        state = "complete" if cpu.reg_read(UC_ARM_REG_R0) == 1 else "rejected"
    assert cpu.mem_read(0, START) == boot
    return state, bytes(cpu.mem_read(START, END-START)), trace


def boot_choice(boot, application, *, force_ipl=False):
    """Run the physical IPL's pre-launch validation and follow its actual branch."""
    cpu = machine(boot, application)
    gpio, delay = 0x01000400, 0x01000402
    cpu.mem_write(gpio, bytes.fromhex("70 47 70 47"))
    cpu.mem_write(0x01000020, pack("<I", 0x01000100))
    cpu.mem_write(0x01000100, pack("<I", gpio | 1))
    cpu.mem_write(0x01000044, pack("<I", 0x01000200))
    cpu.mem_write(0x01000288, pack("<I", delay | 1))
    for reg, value in ((UC_ARM_REG_R5, 0x01000020), (UC_ARM_REG_R6, 0x2000026c),
                       (UC_ARM_REG_R7, int(force_ipl)), (UC_ARM_REG_R8, 0), (UC_ARM_REG_R9, 0x40005000)):
        cpu.reg_write(reg, value)
    app_entry = unpack_from("<I", application)[0] & ~1
    branch = None

    def destination(dev, address, _size, _ctx):
        nonlocal branch
        if address == 0x18a2:  # Stock SPI version lookup after validation succeeds.
            dev.reg_write(UC_ARM_REG_R0, 0)
            dev.reg_write(UC_ARM_REG_PC, dev.reg_read(UC_ARM_REG_LR))
        else:
            branch = "IPL" if address == 0x22e0 else "application"
            dev.emu_stop()

    for address in (0x18a2, 0x22e0, app_entry):
        if address < END:
            cpu.hook_add(UC_HOOK_CODE, destination, begin=address, end=address)
    cpu.emu_start(0x2277, RETURN, count=180_000)
    assert branch is not None, hex(cpu.reg_read(UC_ARM_REG_PC))
    return branch


def report(archive):
    with ZipFile(archive) as source:
        boot = source.read("mcu-boot.bin")
    assert len(boot) == START and sha256(boot).hexdigest() == BOOT_SHA
    baseline = (ROOT / "固件交付/只读预检-存储与IPL/KaossDJ_1.06_KDJ5_Boot_Preflight_TEST.vsb").read_bytes()[256:]
    target = (ROOT / "official/KaossDJ_v0106.vsb").read_bytes()[256:]
    assert len(baseline) == len(target) == END-START
    packets = [(address, target[address-START:address-START+PACKET]) for address in range(START, END, PACKET)]
    ipl = slice(IPL_PAGE-START, IPL_PAGE-START+PAGE)
    assert baseline[ipl] == target[ipl]

    for count in range(4):
        assert replay(boot, baseline, packets[:count]) == ("waiting", baseline, [])
    assert baseline[:PAGE] != target[:PAGE]
    partial = target[:PAGE] + baseline[PAGE:]
    assert replay(boot, baseline, packets[:4]) == ("waiting", partial,
                                                   [("erase", START, 4), ("program", START, 4)])
    assert replay(boot, baseline, packets, cut=("erase", START)) == (
        "cut", b"\xff"*PAGE + baseline[PAGE:], [("erase", START, 4)])
    result, image, trace = replay(boot, baseline, packets)
    expected = [(action, at, (at-START)//PACKET+4) for at in range(START, END, PAGE)
                if target[at-START:at-START+PAGE] != baseline[at-START:at-START+PAGE]
                for action in ("erase", "program")]
    assert (result, image, trace) == ("complete", target, expected)
    assert replay(boot, target, packets) == ("complete", target, [])
    omitted = [packet for packet in packets if not IPL_PAGE <= packet[0] < IPL_PAGE+PAGE]
    result, image, trace_without = replay(boot, baseline, omitted)
    assert result == "rejected" and image[ipl] == baseline[ipl]
    assert trace_without == [event for event in trace if event[1] < IPL_PAGE]
    assert boot_choice(boot, baseline) == boot_choice(boot, target) == "application"
    assert boot_choice(boot, baseline, force_ipl=True) == "IPL"
    assert boot_choice(boot, b"\xff"*(END-START)) == "IPL"
    assert boot_choice(boot, bytes(END-START)) == "IPL"
    for kind, address, _ in expected:
        state, after_cut, _ = replay(boot, baseline, packets, cut=(kind, address))
        assert state == "cut"
        want = "application" if after_cut == target else "IPL"
        assert boot_choice(boot, after_cut) == want, (kind, hex(address), want)
    print("First 0–3 packets do not erase flash; the fourth can erase/program the changed 1 KiB page.")
    print(f"Full KDJ5 to stock restore: {len(trace)//2} changed pages; the identical IPL-entry page stayed untouched.")
    print("A same-image transfer erased zero pages. Omitting the unchanged IPL packets failed the native receiver.")
    print("A modeled cut immediately after application erase left the read-back low 20 KiB byte-identical.")
    print(f"Native cold-boot validation chose the expected path at all {len(expected)} erase/program boundaries.")
    print("The writer and sequential buffering are native. USB packet ingress, ROM flash and power interruption are modeled.")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    report(parser.parse_args().archive)
