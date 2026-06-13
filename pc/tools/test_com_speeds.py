import serial
import time
import sys

def test_port(port, baud):
    print(f"Testing {port} at {baud} baud...")
    try:
        ser = serial.Serial(port, baud, timeout=1.5)
    except Exception as e:
        print(f"Failed to open port: {e}")
        return
        
    time.sleep(0.5)
    ser.reset_input_buffer()
    ser.write(b'{"cmd": "whoami"}\n')
    print("Sent: " + '{"cmd": "whoami"}')
    
    start = time.time()
    while time.time() - start < 3.0:
        line = ser.readline()
        if line:
            print(f"RECV: {line!r}")
            try:
                decoded = line.decode('utf-8', errors='replace').strip()
                print(f"DECODED: {decoded}")
            except Exception as e:
                print(f"Decode error: {e}")
        else:
            print("No line received (timeout)")
            break
    ser.close()

if __name__ == "__main__":
    test_port("COM6", 115200)
    print("-" * 40)
    test_port("COM6", 921600)
