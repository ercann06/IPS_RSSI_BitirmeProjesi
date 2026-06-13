import serial
import time

def read_raw_com10():
    print("Reading COM10 at 921600 baud...")
    try:
        ser = serial.Serial('COM10', 921600, timeout=3.0)
    except Exception as e:
        print(f"Could not open COM10: {e}")
        print("Make sure to close the GUI first before running this test, so the port is released!")
        return
        
    time.sleep(0.5)
    ser.reset_input_buffer()
    
    print("Listening for 4 seconds...")
    start = time.time()
    buffer = b""
    while time.time() - start < 4.0:
        if ser.in_waiting:
            chunk = ser.read(ser.in_waiting)
            buffer += chunk
        time.sleep(0.05)
        
    ser.close()
    
    if not buffer:
        print("COM10 is completely SILENT (0 bytes received).")
        return
        
    print(f"COM10: Received {len(buffer)} bytes of data.")
    print(f"Hex sample (first 50 bytes): {buffer[:50].hex(' ')}")
    
    # Check for bridge magic 0xAA 0x55
    magics = []
    for i in range(len(buffer) - 1):
        if buffer[i] == 0xAA and buffer[i+1] == 0x55:
            magics.append(i)
    if magics:
        print(f"Found bridge magic (0xAA 0x55) at {len(magics)} offsets: {magics[:10]}")
        # Parse first wrapper frame
        first_idx = magics[0]
        if len(buffer) - first_idx >= 5:
            frame_type = buffer[first_idx + 2]
            length = buffer[first_idx + 3]
            print(f"First Frame Type: 0x{frame_type:02X}, Length: {length} bytes")
    else:
        print("No bridge magic (0xAA 0x55) found.")

if __name__ == "__main__":
    read_raw_com10()
