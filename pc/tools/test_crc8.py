def crc8(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x07) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc

payload = bytes.fromhex("01 00 98 04 00 00 97 04 00 00 02 00 00 00 00 00")
print("Payload CRC8:", hex(crc8(payload)))
