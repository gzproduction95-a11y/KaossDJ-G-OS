"""Identify an unmodified copy of the DSP's post-knob stereo on the MCU inputs."""
from dataclasses import dataclass
from struct import iter_unpack

from calibration_route import MissingAnchor, Unknown
from dsp_trace_capture import decode_capture


@dataclass(frozen=True)
class MasterInput:
    # Lanes 0/1 are SSI2 L/R. Lanes 2/3 are SSI0 L/R.
    left: int
    right: int
    left_sign: int
    right_sign: int
    # Index in the DSP window minus the MCU's record index. The capture
    # origins differ, so this is an alignment offset, not physical latency.
    window_offset: int


def locate_master_input(descriptor, dsp_payload, blocks):
    """Require unique, exact, time-consistent 24-bit matches in both channels."""
    if len(dsp_payload) != 576*32 or len(blocks) < 2:
        raise Unknown("incomplete capture")
    decode_capture(descriptor, dsp_payload, master_trace=True)
    lr = tuple((row[4] >> 8, row[5] >> 8) for row in iter_unpack("<8i", dsp_payload))
    history = tuple(zip(*lr))
    previous = -1
    for block in blocks:
        if block.frame <= previous or len(block.lanes) != 4 or any(len(ch) != 4 for ch in block.lanes):
            raise Unknown("incomplete or out-of-order MCU blocks")
        previous = block.frame
    matches = [[], []]
    for lane in range(4):
        # The same time offset must explain every snapshot. This lets a
        # brief mono or opposite-polarity passage coexist with stereo later.
        observations = [(block.frame, block.lanes[lane]) for block in blocks]
        anchor = max((max(ch)-min(ch) for _,ch in observations))
        if anchor < 2048:
            continue
        for side, source in enumerate(history):
            for sign in (-1,1):
                wanted = [(frame,tuple(sign*x for x in samples)) for frame,samples in observations]
                for offset in range(-blocks[0].frame, len(lr)-blocks[-1].frame-3):
                    if all(source[frame+offset:frame+offset+4] == samples for frame,samples in wanted):
                        matches[side].append((lane,sign,offset))
    pairs = [MasterInput(left,right,left_sign,right_sign,offset)
             for left,left_sign,offset in matches[0]
             for right,right_sign,right_offset in matches[1]
             if left != right and offset == right_offset]
    if not pairs:
        raise MissingAnchor("no complete stereo Master match")
    if len(pairs) != 1:
        raise Unknown("Master stereo match is ambiguous")
    return pairs[0]
