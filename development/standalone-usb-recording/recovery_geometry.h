/* Read-only geometry gate for this device-specific recovery worker.
 * Macronix PM1548 Rev. 1.9, pp. 20–21, 25–29; compare little-endian words.
 * https://www.macronix.com/Lists/Datasheet/Attachments/8689/MX25L1606E%2C%203V%2C%2016Mb%2C%20v1.9.pdf#page=26
 * These tables identify the documented profile for MX25L1606E suffixes
 * M2I-12G, M1I-12G, MI-12G, PI-12G, ZNI-12G, ZUI-12G and XCI-12G.
 * The spec defines 20h for any 4 KiB sector, selected by address bits A12
 * and above. Thus a 20h at 0x70000 covers 0x70000 through 0x70fff.
 * Require the documented two headers (including their addresses/lengths)
 * and full BFPT. A different revision or missing SFDP remains unverified;
 * error 11 does not establish lack of 4 KiB support on an older device.
 * No SPI flash array read, write-enable, erase or program is issued here.
 */
INLINE int geometry_ok(void) {
    uint32_t words[0x54 / 4];
    uint8_t *bytes = (uint8_t *)words;
    VOID_FN(0xd34d)();
    BYTE(0x5a);
    for (unsigned i = 0; i < 4; ++i)
        BYTE(0);    /* 24-bit address zero, then eight dummy clocks */
    for (unsigned i = 0; i < sizeof(words); ++i)
        bytes[i] = (uint8_t)BYTE(0);
    VOID_FN(0xd38d)();
    return words[0] == 0x50444653u && words[1] == 0xff010100u &&
           words[2] == 0x09010000u && words[3] == 0xff000030u &&
           words[4] == 0x040100c2u && words[5] == 0xff000060u &&
           words[12] == 0xff8120e5u && words[13] == 0x00ffffffu &&  /* 20h / 3-byte / 16 Mbit */
           words[14] == 0xff00ff00u && words[15] == 0xff003b08u &&
           words[16] == 0xffffffeeu && words[17] == 0xff00ffffu && words[18] == 0xff00ffffu &&
           words[19] == 0xd810200cu && words[20] == 0xff00ff00u;   /* 4 KiB 20h, 64 KiB D8h */
}
