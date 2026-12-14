"""Exercise fixed three- and five-sector factory restores with CPU and NOR models."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory
from unittest import TestCase

from build_spi_diagnostic import diagnostic_layout
from check_dsp_background_layout import build_layout, build_resident_layout
from check_dsp_mix import DUMP, DUMP_SHA
from check_dsp_trace_observer import assemble as assemble_dsp
from check_dsp_trace_resident import trial_image
from check_ep0 import request
from check_integrated import test_update_entry
from check_recording import HERE, VSB_SHA, assemble
from check_recovery_profile import (PUMP, RESIDENT_EP0, RESIDENT_PUMP, STATE, WORKER,
                                    build_profile, check_boot_routing, check_cold_entry)
from check_stock_sector_restore import DONE, FAILED, compile_worker, connect_service, submitted, worker_job
from offline_spi_nor import ERASE, PROGRAM, OfflineSectorNOR, SimulatedPowerLoss
from recovery_resident_data import RESIDENT_SECTORS
from recovery_session import (CAPABILITY_RESIDENT, CAPABILITY_THREE, OUTSIDE_RESIDENT_SHA,
                              OUTSIDE_THREE_SHA, THREE_SECTORS, outside_digest, recover_original)

REFERENCES = ((0x5100,0x5f10),(0x7800,0x8820),(0xf300,0xf510))
PAGE, SECTOR = 256,4096
START = request(0x40,0xde)
STATUS = request(0xc0,0xd9,length=20)


def mutation_plan(current, original, sectors=THREE_SECTORS):
    transactions = []
    for sector in sectors:
        last = sector+SECTOR
        if current[sector:last] == original[sector:last]:
            continue
        transactions.append(bytes([ERASE])+sector.to_bytes(3,"big"))
        for page in range(sector,last,PAGE):
            data = original[page:page+PAGE]
            if data != b"\xff"*PAGE:
                transactions.append(bytes([PROGRAM])+page.to_bytes(3,"big")+data)
    return transactions


def test_mutations(app, current, original, *, resident=False):
    case = TestCase()
    sectors = RESIDENT_SECTORS if resident else THREE_SECTORS
    profile = dict(three=not resident,resident=resident)
    expected = mutation_plan(current,original,sectors)
    outside = OUTSIDE_RESIDENT_SHA if resident else OUTSIDE_THREE_SHA
    assert expected
    chip = OfflineSectorNOR(current,**profile)
    assert worker_job(app,chip).finish() == (DONE,0)
    assert chip.data == original and submitted(chip) == expected
    for position in range(1,len(expected)+1):
        chip = OfflineSectorNOR(current,cut_at=position,**profile)
        with case.assertRaises(SimulatedPowerLoss):
            worker_job(app,chip).finish()
        assert submitted(chip) == expected[:position]
        assert outside_digest(chip.data,**profile) == outside
        restarted = OfflineSectorNOR(chip.data,**profile)
        assert worker_job(app,restarted).finish() == (DONE,0)
        assert submitted(restarted) == mutation_plan(chip.data,original,sectors)
        assert restarted.data == original
    for at in (0xf300,0x5100,0x7800,0x6000):
        broken = bytearray(app)
        broken[at-0x5000] ^= 1
        chip = OfflineSectorNOR(current,**profile)
        assert worker_job(bytes(broken),chip).finish() == (FAILED,2) and not submitted(chip)
    doubtful = bytearray(current)
    doubtful[sectors[-1]+SECTOR] ^= 1
    chip = OfflineSectorNOR(doubtful,**profile)
    assert worker_job(app,chip).finish() == (FAILED,6) and not submitted(chip)
    stale = OfflineSectorNOR(current,**profile)
    job = worker_job(app,stale)
    job.tick()
    job.pipe.cpu.mem_write(STATE+24,pack("<I",len(sectors)))
    assert job.finish() == (FAILED,10) and not submitted(stale)
    print(f"{len(expected)} power-cut positions recovered the whole archive. Corrupt references and neighbors stopped before writes.",flush=True)
    return expected


def test_usb(stock, app, pump, current, original, expected, *, full_host, resident=False):
    sectors = RESIDENT_SECTORS if resident else THREE_SECTORS
    profile = dict(three=not resident,resident=resident)
    interrupted = sectors[-2] if resident else sectors[1]
    start = request(0x40,0xe2) if resident else START
    capability = CAPABILITY_RESIDENT if resident else CAPABILITY_THREE
    pump_at = RESIDENT_PUMP if resident else PUMP
    cut_at = next(n for n,p in enumerate(expected,1)
                  if p[0] == PROGRAM and int.from_bytes(p[1:4],"big")//SECTOR*SECTOR == interrupted)
    chip = OfflineSectorNOR(current,cut_at=cut_at,**profile)
    usb, step, _, _ = connect_service(stock,app,pump,chip,state_bytes=28,pump_address=pump_at)
    assert usb(request(0xc0,0xd7,length=len(capability))) == capability
    assert usb(request(0xc0,0xd7,length=24 if resident else 32)) is None
    assert usb(request(0xc0,0xd7,length=16)) is None
    assert usb(request(0xc0,0xd9,length=16)) is None
    for rejected in (request(0x40,0xd8),request(0x40,0xda),request(0x40,0xde,value=1),
                     request(0x40,0xde,index=1),request(0xc0,0xde)):
        assert usb(rejected) is None
    assert usb(request(0x40,0xde if resident else 0xe2)) is None
    assert usb(STATUS) == bytes(20) and usb(start) == b"" and not submitted(chip)
    assert usb(request(0xc0,0xa1,length=4)) is None
    with TestCase().assertRaises(SimulatedPowerLoss):
        for _ in range(800):
            step()
    assert submitted(chip) == expected[:cut_at]
    for sector in sectors:
        if sector != interrupted:
            reference = original if sector < interrupted else current
            assert chip.data[sector:sector+SECTOR] == reference[sector:sector+SECTOR]
    resumed = OfflineSectorNOR(chip.data,**profile)
    usb, step, delays, _ = connect_service(stock,app,pump,resumed,state_bytes=28,pump_address=pump_at)
    def control(*fields):
        return usb(request(*fields))
    assert usb(STATUS) == bytes(20)
    if full_host:
        def progress(_pass,offset,total):
            if offset == total:
                print(f"USB readback of {total} bytes completed.",flush=True)
        assert recover_original(control,original,wait=step,progress=progress,
                                clock=lambda:len(delays)/1000,**profile) == "verified_original"
    else:
        assert usb(start) == b""
        for _ in range(800):
            step()
            _, phase, _, _, index = unpack("<5I",usb(STATUS))
            if phase in (DONE,FAILED):
                break
        assert (phase,index) == (DONE,len(sectors)-1)
    assert resumed.data == original
    assert submitted(resumed) == mutation_plan(chip.data,original,sectors)
    print(f"USB request and cold restart during sector {interrupted:#x} recovered both outstanding sectors.",
          flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--assembler",required=True)
    parser.add_argument("--objcopy",required=True)
    parser.add_argument("--full-host",action="store_true")
    parser.add_argument("--resident",action="store_true",help="use the five-sector DSP readback layout")
    args = parser.parse_args()
    original = DUMP.read_bytes()
    assert sha256(original).hexdigest() == DUMP_SHA
    with TemporaryDirectory(prefix="kaoss-three-recovery-") as folder:
        def asm(source):
            return assemble_dsp(source,args.assembler,args.objcopy,Path(folder))
        builder = build_resident_layout if args.resident else build_layout
        current, _, _ = builder(trial_image(original,asm),asm)
    sectors = RESIDENT_SECTORS if args.resident else THREE_SECTORS
    profile = dict(three=not args.resident,resident=args.resident)
    assert {i//SECTOR*SECTOR for i,(a,b) in enumerate(zip(original,current)) if a!=b} == set(sectors)
    vsb = (HERE.parent/"official/KaossDJ_v0106.vsb").read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    worker = compile_worker(**profile)
    pump = assemble("recovery_foreground.S",("RECOVERY_THREE",f"RECOVERY_STATE={STATE:#x}",f"RECOVERY_WORKER={WORKER:#x}"))
    app = build_profile(worker,pump,**profile)
    spans = REFERENCES+((RESIDENT_EP0,0xf660),) if args.resident else REFERENCES
    check_cold_entry(app,extra_reference_spans=spans)
    _,(boot,_),*_ = diagnostic_layout(vsb[256:],standalone=True,registers=True,early_keys=True)
    check_boot_routing(vsb[256:],app,boot,extra_reference_spans=spans)
    test_update_entry(vsb[256:],app)
    plan = mutation_plan(current,original,sectors)
    test_usb(vsb,app,pump,current,original,plan,full_host=args.full_host,resident=args.resident)
    assert test_mutations(app,current,original,resident=args.resident) == plan


if __name__ == "__main__":
    main()
