import serial
import time

def check_port(port):
    print(f"\n================ Checking {port} ================")
    try:
        ser = serial.Serial(port, 921600, timeout=3.0)
    except Exception as e:
        print(f"Could not open {port}: {e}")
        return
        
    time.sleep(0.5)
    ser.reset_input_buffer()
    
    print(f"Listening on {port} for 3 seconds...")
    start_time = time.time()
    buffer = b""
    while time.time() - start_time < 3.0:
        if ser.in_waiting:
            buffer += ser.read(ser.in_waiting)
        time.sleep(0.05)
        
    ser.close()
    
    if not buffer:
        print(f"{port}: SILENT (No data received)")
        return
        
    print(f"{port}: Received {len(buffer)} bytes of data.")
    
    # Try decoding as ASCII/logs
    try:
        decoded = buffer.decode('utf-8')
        print(f"{port} contains text/log output:")
        for line in decoded.splitlines()[:5]:
            print(f"  {line}")
    except UnicodeDecodeError:
        print(f"{port} contains binary output.")
        print(f"  Hex sample: {buffer[:30].hex(' ')}")
        
        # Look for magic 0xAA 0x55
        magics = []
        for i in range(len(buffer) - 1):
            if buffer[i] == 0xAA and buffer[i+1] == 0x55:
                magics.append(i)
                
        if magics:
            print(f"  Found bridge magic 0xAA 0x55 at {len(magics)} positions.")
            # Let's inspect the first frame found
            idx = magics[0]
            if len(buffer) - idx >= 5:
                ftype = buffer[idx + 2]
                length = buffer[idx + 3]
                print(f"  First Frame Type: 0x{ftype:02X}, Length: {length}")
                if len(buffer) - idx >= 5 + length:
                    payload = buffer[idx + 4 : idx + 4 + length]
                    print(f"  Payload Hex: {payload.hex(' ')}")
        else:
            print("  No bridge magic 0xAA 0x55 found in the binary stream.")

if __name__ == "__main__":
    check_port("COM10")
    check_port("COM11")
