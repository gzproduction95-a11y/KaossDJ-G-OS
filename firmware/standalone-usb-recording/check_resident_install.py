"""Install the fixed five-sector DSP readback build and revert it on simulated hardware."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase
import wave

from build_spi_diagnostic import diagnostic_layout
from calibration_maintenance import TRACE_IMAGE, calibration_control
from check_dsp_background_layout import INTERLEAVED_CONTEXT_SIZE, build_resident_layout, interleaved_fixture
from check_dsp_mix import DUMP
from check_dsp_trace_observer import assemble as assemble_dsp
from check_dsp_trace_resident import ROWS, sessions, trial_image
from check_ep0 import request
from check_integrated import controller_packets, test_update_entry
from check_master_installation import PREFLIGHT_VSB, PREFLIGHT_VSB_SHA, check_ipl_transitions
from check_master_resident_startup import ROOT, read_boot
from check_mcu_snapshot_layout import build_snapshot_layout, check_maps, check_mode_initialization
from check_recording import HERE, VSB_SHA, assemble
from check_recovery_profile import (GUARD, INSTALL_GUARD, INSTALL_PUMP, RESIDENT_EP0, RESIDENT_PUMP, STATE, WORKER,
                                    build_profile, check_boot_routing, check_cold_entry)
from check_stock_sector_restore import DONE, FAILED, compile_worker, connect_service, submitted, worker_job
from check_three_sector_recovery import mutation_plan
from check_usb_timing import prepare_capture
from deck_alignment import RATE, stimulus
from offline_spi_nor import ERASE, PROGRAM, OfflineSectorNOR, SimulatedPowerLoss
from recovery_resident_data import BACKUP_SHA, RESIDENT_SECTORS, RESIDENT_SHA
from recovery_session import (CAPABILITY_INSTALL, CAPABILITY_RESIDENT, OUTSIDE_RESIDENT_SHA,
                              install_resident, outside_digest, recover_original)
from same_session_dsp import read_usb

FACTORY_REQUIRED = 12
INSTALL_REQUEST = request(0x40,0xe3)
RESTORE_REQUEST = request(0x40,0xe2)


def verify_startup(vsb, app):
    stock = vsb[256:]
    _, (boot,_), *_ = diagnostic_layout(stock,standalone=True,registers=True,early_keys=True)
    displaced = ((0x5100,0x5f10),(0x7800,INSTALL_PUMP),(0x7900,0x8820),
                 (0xf300,0xf510),(RESIDENT_EP0,0xf660))
    check_cold_entry(app,extra_reference_spans=displaced)
    check_boot_routing(stock,app,boot,extra_reference_spans=displaced,guard_address=INSTALL_GUARD)
    test_update_entry(stock,app)


def transfer(vsb, app, pump, chip, original, target, *, restore=False, full_host=False):
    state_size,address = (28,RESIDENT_PUMP) if restore else (36,INSTALL_PUMP)
    capability = CAPABILITY_RESIDENT if restore else CAPABILITY_INSTALL
    own, other = (RESTORE_REQUEST,INSTALL_REQUEST) if restore else (INSTALL_REQUEST,RESTORE_REQUEST)
    usb,step,clock,_ = connect_service(vsb,app,pump,chip,state_bytes=state_size,pump_address=address)
    assert usb(request(0xc0,0xd7,length=32)) == capability
    assert usb(other) is None and step() == (0,0,0,0) and not submitted(chip)
    for kind,value,index,length in ((0xc0,0,0,0),(0x40,1,0,0),(0x40,0,1,0),(0x40,0,0,1)):
        assert usb(request(kind,own[1],value,index,length)) is None
    if full_host:
        starts = 0
        def control(*fields):
            nonlocal starts
            setup = request(*fields)
            result = usb(setup)
            if setup == own:
                starts += 1
                if not restore and starts == 1:
                    assert result == b""
                    raise TimeoutError("simulated lost installation acknowledgement")
            return result
        def progress(_pass,offset,total):
            if offset == total:
                print(f"Read {total} bytes through native USB.",flush=True)
        common = dict(wait=step,progress=progress,clock=lambda:len(clock)/1000)
        action = "restore" if restore else "install"
        host = calibration_control(control,action)
        for invalid in ((0x40,other[1],0,0,0),(0x40,own[1],1,0,0),(0xc0,0xa1,0xffff,14,2)):
            with TestCase().assertRaises(ValueError):
                host(*invalid)
        if restore:
            assert recover_original(host,original,resident=True,**common) == "verified_original"
        else:
            assert install_resident(host,original,target,**common) == "verified_installed"
        assert starts == 1
    else:
        assert usb(own) == b"" and not submitted(chip)
        for _ in range(850):
            result = step()
            if result[1] in (DONE,FAILED):
                break
        assert result == (0,DONE,0,0)
    expected = original if restore else target
    assert chip.data == expected
    assert submitted(chip) == mutation_plan(target if restore else original,expected,RESIDENT_SECTORS)
    return bytes(chip.data)


def check_install_refusals(installer, original, target):
    untouched = OfflineSectorNOR(target,resident=True)
    assert worker_job(installer,untouched).finish() == (DONE,0) and not submitted(untouched)
    for offset in (RESIDENT_SECTORS[0]+512,RESIDENT_SECTORS[-1]+512):
        unknown = bytearray(original)
        unknown[offset] ^= 1
        chip = OfflineSectorNOR(unknown,resident=True)
        assert worker_job(installer,chip).finish() == (FAILED,FACTORY_REQUIRED) and not submitted(chip)
    for sector in (RESIDENT_SECTORS[0],RESIDENT_SECTORS[-1]):
        mixed = bytearray(original)
        mixed[sector:sector+4096] = target[sector:sector+4096]
        chip = OfflineSectorNOR(mixed,resident=True)
        assert worker_job(installer,chip).finish() == (FAILED,FACTORY_REQUIRED) and not submitted(chip)
    broken = bytearray(installer)
    broken[0x5120-0x5000+16] ^= 1  # Last factory source CRC, not the target packet.
    chip = OfflineSectorNOR(original,resident=True)
    assert worker_job(bytes(broken),chip).finish() == (FAILED,FACTORY_REQUIRED) and not submitted(chip)
    print("Native installer requires one complete factory or target state before any erase.",flush=True)


def check_cuts(installer, rescue, original, target, *, exhaustive):
    plan = mutation_plan(original,target,RESIDENT_SECTORS)
    case = TestCase()
    if exhaustive:
        points = range(1,len(plan)+1)
    else:
        erases = {i for i,p in enumerate(plan,1) if p[0] == ERASE}
        pages = {max(i for i,p in enumerate(plan,1) if p[0] == PROGRAM
                     and int.from_bytes(p[1:4],"big")//4096*4096 == a) for a in RESIDENT_SECTORS}
        points = sorted(erases | pages)
    for at in points:
        cut = OfflineSectorNOR(original,resident=True,cut_at=at)
        with case.assertRaises(SimulatedPowerLoss):
            worker_job(installer,cut).finish()
        assert submitted(cut) == plan[:at]
        assert outside_digest(cut.data,resident=True) == OUTSIDE_RESIDENT_SHA
        retry = OfflineSectorNOR(cut.data,resident=True)
        assert worker_job(installer,retry).finish() == (FAILED,FACTORY_REQUIRED) and not submitted(retry)
        restored = OfflineSectorNOR(cut.data,resident=True)
        assert worker_job(rescue,restored).finish() == (DONE,0) and restored.data == original
        assert submitted(restored) == mutation_plan(cut.data,original,RESIDENT_SECTORS)
    print(f"{len(points)} of {len(plan)} interrupted installations refused a repeat and recovered exactly.",flush=True)


def run_readback(sim, asm, original, installed, restored, sender_size):
    rows = (ROWS*12)[:4*1700]
    wire_size = 51398
    fixture = interleaved_fixture(installed,asm,sender_size,wire_size)
    stock = sessions(original,asm,sim,"before install",patched=False,tremolo=True,rows=rows)
    audio, retained, archive = sessions(installed,asm,sim,"after USB install",patched=True,
                                        tremolo=True,rows=rows,report=True,background=fixture)
    assert audio == stock
    assert read_usb(archive[INTERLEAVED_CONTEXT_SIZE:]) == (retained[:12],retained[12:-4])
    assert sessions(restored,asm,sim,"after USB restore",patched=False,tremolo=True,rows=rows) == stock
    print("The DSP used the bytes read back from installed NOR, exported its trace, and matched stock output.",flush=True)


def verify_calibration_application(vsb, install, rescue):
    stock = vsb[256:]
    baseline = (HERE/"KaossDJ_1.06_Standalone_SSI0_48k_DIAGNOSTIC.vsb").read_bytes()
    observer, _ = build_snapshot_layout(baseline,deferred=True,transport=True)
    check_maps(baseline[256:],observer)
    check_mode_initialization(baseline[256:],observer)
    a,b = (prepare_capture(stock,body,controller=True) for body in (stock,observer))
    assert controller_packets(a) == controller_packets(b)
    test_update_entry(stock,observer)
    _, (entry,_), *_ = diagnostic_layout(stock,standalone=True,registers=True,early_keys=True)
    spans = ((0x5100,0x5f10),(0x7800,0x8820),(0xf300,0xf510),(RESIDENT_EP0,0xf660))
    check_cold_entry(rescue,extra_reference_spans=spans)
    check_boot_routing(stock,rescue,entry,extra_reference_spans=spans,guard_address=GUARD)
    archived_boot = read_boot(ROOT/"incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip")
    preflight = PREFLIGHT_VSB.read_bytes()
    assert sha256(preflight).hexdigest() == PREFLIGHT_VSB_SHA
    check_ipl_transitions(archived_boot,preflight[256:],install,observer,rescue,stock)
    return observer


def write_bundle(directory, header, install, observer, restore, trace_image):
    directory.mkdir()
    (directory/"操作步骤.md").write_bytes((HERE/"真机校准操作.md").read_bytes())
    for name, body in (("01_安装校准服务.vsb", install), ("02_校准取样.vsb", observer),
                       ("03_还原原厂存储.vsb", restore)):
        data = header+body
        (directory/name).write_bytes(data)
        print(f"{sha256(data).hexdigest()}  {name}",flush=True)
    support = directory/".support"
    support.mkdir()
    (support/TRACE_IMAGE).write_bytes(trace_image)
    shell = '#!/bin/sh\nset -eu\ndir=$(CDPATH= cd -- "$(dirname "$0")" && pwd)\n'
    for name, command in (
        ("安装校准数据.command", 'calibration_maintenance.py install "$dir"'),
        ("录一次校准.command", 'calibration_readback.py "$dir/校准-$(/usr/bin/uuidgen).json"'),
        ("还原原厂存储.command", 'calibration_maintenance.py restore "$dir"'),
    ):
        launcher = directory/name
        script, args = command.split(" ",1)
        launcher.write_text(shell+f'exec /usr/bin/python3 -B "$dir/../../standalone-usb-recording/{script}" {args}\n',
                            encoding="utf-8")
        launcher.chmod(0o755)
    with wave.open(str(directory/"校准音源.wav"),"wb") as wav:
        wav.setparams((2,2,RATE,0,"NONE","not compressed"))
        wav.writeframes(b"".join(pack("<2h",*pair) for pair in stimulus(30*RATE)))


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("sim","assembler","objcopy"):
        parser.add_argument("--"+name,required=True)
    parser.add_argument("--full-host",action="store_true")
    parser.add_argument("--all-cuts",action="store_true")
    parser.add_argument("--bundle",type=Path,help="只在完成整套离线验证后写出校准测试文件")
    args = parser.parse_args()
    if args.bundle is not None and not args.full_host:
        parser.error("--bundle 需要 --full-host")
    if args.bundle is not None and args.bundle.exists():
        parser.error("--bundle 需要尚不存在的目录")
    original = DUMP.read_bytes()
    assert sha256(original).hexdigest() == BACKUP_SHA
    vsb = (HERE.parent/"official"/"KaossDJ_v0106.vsb").read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    with TemporaryDirectory(prefix="kaoss-resident-install-") as folder:
        def asm(text):
            return assemble_dsp(text,args.assembler,args.objcopy,Path(folder))
        target, _, sender_size = build_resident_layout(trial_image(original,asm),asm)
        assert sha256(target).hexdigest() == RESIDENT_SHA
        defines = ("RECOVERY_THREE",f"RECOVERY_STATE={STATE:#x}",f"RECOVERY_WORKER={WORKER:#x}")
        pump = assemble("recovery_foreground.S",defines)
        install_pump = assemble("recovery_foreground.S",(*defines,"RESIDENT_INSTALL"))
        rescue = build_profile(compile_worker(resident=True),pump,resident=True)
        installer = build_profile(compile_worker(resident=True,resident_install=True),install_pump,
                                  resident=True,resident_target=target)
        verify_startup(vsb,installer)
        check_install_refusals(installer,original,target)
        installed = transfer(vsb,installer,install_pump,OfflineSectorNOR(original,resident=True),
                             original,target,full_host=args.full_host)
        restored = transfer(vsb,rescue,pump,OfflineSectorNOR(installed,resident=True),
                            original,target,restore=True,full_host=args.full_host)
        run_readback(args.sim,asm,original,installed,restored,sender_size)
        check_cuts(installer,rescue,original,target,exhaustive=args.all_cuts)
        if args.bundle is not None:
            observer = verify_calibration_application(vsb,installer,rescue)
            write_bundle(args.bundle,vsb[:256],installer,observer,rescue,target)


if __name__ == "__main__":
    main()
