"""Pack the two factory panel lookup tables without changing their 7-bit control behavior."""
from struct import pack, unpack_from

from check_recording import assemble
from firmware_layout import APP_ADDRESS, thumb_branch

START, SECOND, END = 0xf458,0xf584,0xf6b0


def compact_panel_masks(application, stock):
    """Return a new body and the freed code range. Every original pair is reconstructed."""
    image = bytearray(application)
    start, end = START-APP_ADDRESS,END-APP_ADDRESS
    assert image[start:end] == stock[start:end]
    seek = START
    for table, literal in ((START,0xa688),(SECOND,0xa690)):
        pairs = [unpack_from("<II",stock,table-APP_ADDRESS+12*i) for i in range(25)]
        packed = pairs[::3]
        assert len(packed)==9 and pairs == [packed[(i+2)//3] for i in range(25)]
        assert image[literal-APP_ADDRESS:literal-APP_ADDRESS+4] == pack("<I",table)
        image[literal-APP_ADDRESS:literal-APP_ADDRESS+4] = pack("<I",seek)
        for pair in packed:
            image[seek-APP_ADDRESS:seek-APP_ADDRESS+8] = pack("<2I",*pair)
            seek += 8
    lookup = assemble("compact_panel_masks.S")
    image[seek-APP_ADDRESS:seek-APP_ADDRESS+len(lookup)] = lookup
    for site in (0xa36a,0xa398):
        at = site-APP_ADDRESS
        assert image[at:at+6] == stock[at:at+6] == bytes.fromhex("880000ebc100")
        image[at:at+6] = thumb_branch(site,seek,link=True)+bytes.fromhex("00bf")
    free = (seek+len(lookup)+3)&~3
    return bytes(image),(free,END)


def check_panel_masks(original, candidate):
    """Execute the actual panel handler and capture both stock hardware calls."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
    from check_ep0 import ControlPipe
    from check_recording import read, return_from_boundary

    results = []
    for body in (original,candidate):
        pipe = ControlPipe(body)
        calls = []

        def gpio(cpu, *args):
            registers = (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
            calls.append(tuple(cpu.reg_read(r) for r in registers) +
                         (unpack_from("<I",read(cpu,cpu.reg_read(UC_ARM_REG_SP),4))[0],))
            return_from_boundary(cpu,*args)

        pipe.cpu.hook_add(UC_HOOK_CODE,gpio,begin=0x9d0c,end=0x9d0c)
        for mode in (0,1):
            for value in range(128):
                before = len(calls)
                pipe.cpu.reg_write(UC_ARM_REG_R0,mode)
                pipe.cpu.reg_write(UC_ARM_REG_R1,value)
                pipe.service(0xa354)
                assert len(calls)==before+2
        results.append(calls)
    assert results[0] == results[1]
    print("All 256 stock panel selections match both hardware calls, including their flags.")
