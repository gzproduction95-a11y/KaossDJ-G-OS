"""Identify the two MCU lanes in a synchronous archive of original DSP audio. Standard library only."""
from dataclasses import dataclass


class Unknown(ValueError):
    pass


class MissingAnchor(Unknown):
    pass


def correlate(history, anchor):
    if max(anchor)-min(anchor) < 2048:
        raise Unknown("anchor too quiet or constant")
    matches = []
    for lane in range(4):
        samples = [f[lane] for f in history]
        for sign in (-1,1):
            wanted = [v*sign for v in anchor]
            for t in range(len(samples)-3):
                if samples[t:t+4] == wanted:
                    matches.append((lane,sign,t))
    if not matches:
        raise MissingAnchor("anchor absent")
    if len(matches) != 1:
        raise Unknown("anchor ambiguous")
    return matches[0]


@dataclass(frozen=True)
class Block:
    frame: int
    adc: tuple
    output: tuple


@dataclass(frozen=True)
class Route:
    adc_slot: int
    adc_sign: int
    return_slot: int
    return_sign: int
    frames: int


def locate(adc_history, return_history, block_ids, snapshots):
    """Additionally check a receiver that has supplied independent block IDs."""
    if (len(block_ids)*4 != len(adc_history)
            or any(b != a+1 for a, b in zip(block_ids,block_ids[1:]))):
        raise Unknown("incomplete or discontinuous capture")
    return locate_matched_blocks(adc_history, return_history, snapshots)


def locate_matched_blocks(adc_history, return_history, snapshots, *, allow_late_trigger=False):
    """Estimate a route from PCM matches and spacing between independent MCU observations.

    The trace descriptor counts frames committed. Without separate hardware block
    IDs, agreement here does not establish the absence of missed physical DMA events.
    """
    if len(snapshots) < 2 or len(adc_history) % 4 or len(return_history) != len(adc_history):
        raise Unknown("incomplete capture")
    first_route = None
    first_frame = None
    omitted = None
    for index,block in enumerate(snapshots):
        if any(len(pair) != 2 for pair in (block.adc, block.output)):
            raise Unknown("missing stereo pair")
        routes, starts = [], []
        try:
            for raw, gained in zip(block.adc,block.output):
                if len(raw) != 4 or len(gained) != 4:
                    raise Unknown("partial MCU block")
                if any(abs(x) >= 0x7fffff for x in (*raw,*gained)):
                    raise Unknown("clipped audio")
                adc_slot, adc_sign, start = correlate(adc_history,raw)
                return_slot, return_sign, finish = correlate(return_history,gained)
                lag = finish-start
                if not 0 <= lag <= 64:
                    raise Unknown("delay outside supported ring")
                routes.append(Route(adc_slot,adc_sign,return_slot,return_sign,lag))
                starts.append(start)
        except MissingAnchor:
            if not allow_late_trigger or index != 0 or len(snapshots) < 3 or routes:
                raise
            omitted = block.frame
            continue
        left, right = routes
        if (starts[0] != starts[1] or left.frames != right.frames
                or left.adc_slot == right.adc_slot or left.return_slot == right.return_slot):
            raise Unknown("inconsistent stereo capture")
        if first_route is None:
            first_route = tuple(routes)
            first_frame, first_start = block.frame, starts[0]
        elif (tuple(routes) != first_route or block.frame <= last_frame
              or starts[0]-first_start != block.frame-first_frame):
            raise Unknown("route or sample timing changed")
        last_frame = block.frame
    if omitted is not None and (omitted >= first_frame or first_start >= first_frame-omitted):
        raise Unknown("missing first block should have been within the DSP window")
    return first_route
