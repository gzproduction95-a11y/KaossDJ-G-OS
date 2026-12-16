"""Verify the Master trace and dual-receive snapshot through the native model and USB decoder."""
from argparse import ArgumentParser
from base64 import b64decode
from dataclasses import replace
from hashlib import sha256
from json import loads
from struct import iter_unpack, pack
from unittest import TestCase

from calibration_readback import read_pair
from calibration_route import MissingAnchor, Unknown
from capture_profile import capture_configuration
from check_calibration_session import FRAMES, RequestedFeed, SerialFeed, run_audio
from check_ep0 import enumerate_device
from check_master_gain_bridge import BASELINE_SHA
from check_mcu_snapshot_layout import build_snapshot_layout
from check_recording import HERE, MODE, VSB_SHA, read
from check_return_mode_matrix import AudioLink, word
from check_ssi_tx_measure import adc_samples
from firmware_layout import FLASH_CALLBACK
from live_diagnostic import encode_capture
from master_trace_route import MasterInput, locate_master_input
from mcu_snapshot import SLOT, SnapshotReader
from same_session_dsp import capture_rows


SESSION = 821
TRIGGER_FRAME = 36
WIRE_DELAY = 9
START_TICK = 5
COMMAND = bytes.fromhex("b6707e")


def verify_mcu(stock, app, record, *, route_master, pipe=None):
    runtime = pipe is not None
    receiver = AudioLink(app,pipe=pipe)
    pipe = receiver.pipe
    if runtime:
        assert receiver.configure_bridge(0) == 0x8101
        callback = 0x8101
    else:
        enumerate_device(pipe,capture_configuration(stock,stock_alternate=2))
        callback = FLASH_CALLBACK|1
        pipe.cpu.mem_write(SLOT,pack("<I",callback))
    reader = SnapshotReader(pipe.transfer,dual_receive=True)
    assert read(pipe.cpu,MODE,1) == bytes(1)
    assert reader.start(SESSION).committed == 0
    try:
        receiver.feed(bytes.fromhex("b07000"),2)
        receiver.wire.clear()
        sport = tuple((left>>8,right>>8) for _,left,_,right in iter_unpack("<4i",record.sport0_output))
        assert len(sport) == FRAMES

        def inputs(frame):
            dry = adc_samples(frame+9000)
            index = frame-TRIGGER_FRAME-WIRE_DELAY
            if route_master and 0 <= index < len(sport):
                left,right = sport[index]
                return right, dry[1], -left, dry[3]
            return dry

        # These are deliberately two modeled wiring choices. The first can
        # find a split/SWAPPED stereo route across the SSI banks; the second
        # models four dry lanes while the DSP's Master is active.
        run_audio(receiver,stock,0,0,(0,1),(1,1),inputs,ticks=56,send_at=START_TICK)
        assert receiver.wire == COMMAND
        blocks = reader.receive_blocks(SESSION)
        for block in blocks:
            floor = block.frame + 4*START_TICK
            assert block.lanes == tuple(zip(*(inputs(floor+i) for i in range(4))))
        with TestCase().assertRaises(ValueError):
            SnapshotReader(pipe.transfer).status(SESSION)
        if route_master:
            feed = (RequestedFeed if runtime else SerialFeed)(receiver,record.wire)
            timing = dict(resident=True,clock=feed.clock) if runtime else {}
            pair = read_pair(feed.control,SESSION,FRAMES,wait=feed.wait,master_trace=True,**timing)
            window = pair.dsp
            assert pair.mcu_blocks == blocks
            assert next(feed.frames,None) is None
            if runtime:
                assert feed.bound and feed.bind_attempts == 2 and not feed.queue
                assert window.fragments == len(feed.replies)+1  # Lost bind/piece and delayed duplicate.
            assert window.descriptor == record.sealed[:12] and window.payload == record.sealed[12:-4]
            result = pair.route()
            expected_offset = 4*START_TICK-TRIGGER_FRAME-WIRE_DELAY
            assert result == MasterInput(2,0,-1,1,expected_offset)
            archive = loads(encode_capture(pair))
            assert b64decode(archive["dsp_pcm_b64"],validate=True) == window.payload
            assert archive["master_input"]["window_offset"] == expected_offset
            duplicated = tuple(replace(b,lanes=(b.lanes[0],b.lanes[0],*b.lanes[2:])) for b in blocks)
            with TestCase().assertRaisesRegex(Unknown,"ambiguous"):
                locate_master_input(window.descriptor,window.payload,duplicated)
            untagged = bytes((window.descriptor[0] & ~1,)) + window.descriptor[1:]
            with TestCase().assertRaisesRegex(ValueError,"DSP trace profile"):
                locate_master_input(untagged,window.payload,blocks)
            print(f"Live model: {window.fragments} native DSP fragments over USB; "
                  f"three snapshots of all four MCU RX lanes, Master aligned at {expected_offset:+d} frames.")
        else:
            with TestCase().assertRaises(MissingAnchor):
                locate_master_input(record.sealed[:12],record.sealed[12:-4],blocks)
            print("Dry-only serial wiring: four MCU lanes read correctly and no false Master match.")
    finally:
        reader.close(SESSION)
        assert word(pipe.cpu,SLOT) == callback


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("sim","assembler","objcopy"):
        parser.add_argument("--"+name,required=True)
    tools = vars(parser.parse_args())
    stock = (HERE.parent/"official/KaossDJ_v0106.vsb").read_bytes()
    baseline = (HERE/"KaossDJ_1.06_Standalone_SSI0_48k_DIAGNOSTIC.vsb").read_bytes()
    assert sha256(stock).hexdigest() == VSB_SHA and sha256(baseline).hexdigest() == BASELINE_SHA
    app, (_,_,free) = build_snapshot_layout(baseline,deferred=True,transport=True,dual_receive=True)
    print(f"Dual receive capture fits the 48 kHz application with {free} bytes spare in its allocation.")
    rows = [tuple(sample<<8 for sample in adc_samples(i)+adc_samples(i+500))
            for i in range(TRIGGER_FRAME+FRAMES)]
    trace = capture_rows(rows,SESSION,resident_trigger=(TRIGGER_FRAME,COMMAND),master_trace=True,**tools)
    muted = capture_rows(rows,SESSION,resident_trigger=(TRIGGER_FRAME,COMMAND),master_trace=True,master=0,**tools)
    change_at = 160
    adjusted = capture_rows(rows,SESSION,resident_trigger=(TRIGGER_FRAME,COMMAND),master_trace=True,
                            knob_change=(TRIGGER_FRAME+change_at,0),**tools)
    high_rows = tuple(iter_unpack("<8i",trace.sealed[12:-4]))
    muted_rows = tuple(iter_unpack("<8i",muted.sealed[12:-4]))
    assert any(row[4] and row[5] for row in high_rows)
    assert any(row[6] and row[7] for row in high_rows)
    assert all(hi[:4]+hi[6:] == lo[:4]+lo[6:] for hi,lo in zip(high_rows,muted_rows))
    assert all(lo[4:6] == (0,0) for lo in muted_rows)
    print("The knob at zero silences the retained post-Master. ADC and pre-Master are byte-identical.")
    changed_rows = tuple(iter_unpack("<8i",adjusted.sealed[12:-4]))
    assert changed_rows[:change_at] == high_rows[:change_at]
    assert all(hi[:4]+hi[6:] == adj[:4]+adj[6:] for hi,adj in zip(high_rows,changed_rows))
    assert any(hi[4:6] != adj[4:6] for hi,adj in zip(high_rows[change_at:],changed_rows[change_at:]))
    print("A native Master control message changed only post-Master during a running capture.")
    verify_mcu(stock[256:],app,adjusted,route_master=True)
    verify_mcu(stock[256:],app,trace,route_master=False)


if __name__ == "__main__":
    main()
