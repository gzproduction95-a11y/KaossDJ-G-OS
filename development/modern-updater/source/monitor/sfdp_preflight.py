"""Decode the two KDJ4 IN transfers. Caller supplies a control transport; no device is opened here."""

from offline_spi_nor import MX25L1606E_12G_SFDP


def matches_documented_geometry(identity, parameters):
    """Recognize the same Macronix header and BFPT words as recovery_geometry.h, ignoring padding."""
    known = MX25L1606E_12G_SFDP
    return (identity == bytes.fromhex("c2 20 15") and len(parameters) == 84
            and parameters[:24] == known[:24] and parameters[48:84] == known[48:84])


def read_parameters(control, *, signature=b"KDJ4"):
    parts = []
    for index, size in ((0, 56), (1, 44)):
        reply = control(0xc0, 0xd6, index, 0, size)
        if reply is None or len(reply) != size or reply[:4] != signature:
            raise ValueError(f"incomplete or unrecognized {signature.decode()} reply")
        if reply[7] & 1:
            raise ValueError("flash reports busy")
        if parts and reply[:8] != parts[0][:8]:
            raise ValueError("flash identity or status changed between fragments")
        parts.append(reply)
    return bytes(parts[0][4:7]), parts[0][7], bytes(parts[0][8:] + parts[1][8:])
