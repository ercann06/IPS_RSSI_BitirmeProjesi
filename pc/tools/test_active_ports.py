import serial
import time

def diagnose_port(port):
    print(f"Reading {port} at 921600 baud...")
    try:
        ser = serial.Serial(port, 921600, timeout=2.0)
    except Exception as e:
        print(f"Could not open {port}: {e}")
        return
        
    time.sleep(0.5)
    ser.reset_input_buffer()
    
    start = time.time()
    buffer = b""
    while time.time() - start < 3.0:
        chunk = ser.read(ser.in_waiting or 1)
        if chunk:
            buffer += chunk
            if len(buffer) > 500:
                break
        else:
            time.sleep(0.1)
            
    ser.close()
    
    if not buffer:
        print(f"{port}: Silenced (No data received)")
        return
        
    print(f"{port}: Received {len(buffer)} bytes of data.")
    
    # Check if it looks like ASCII/logs or binary
    try:
        decoded = buffer.decode('utf-8', errors='strict')
        print(f"{port} (ASCII text):")
        # print first 5 lines
        lines = decoded.splitlines()[:5]
        for l in lines:
            print(f"  {l}")
    except UnicodeDecodeError:
        # Binary data
        print(f"{port} (Binary data):")
        print(f"  Hex sample: {buffer[:30].hex(' ')}")
        # Check for bridge magic 0xAA 0x55
        magics = []
        for i in range(len(buffer) - 1):
            if buffer[i] == 0xAA and buffer[i+1] == 0x55:
                magics.append(i)
        if magics:
            print(f"  Found bridge magic (0xAA 0x55) at offsets: {magics[:5]}")
        else:
            print("  No bridge magic found.")

if __name__ == "__main__":
    diagnose_port("COM10")
    print("-" * 50)
    diagnose_port("COM11")
