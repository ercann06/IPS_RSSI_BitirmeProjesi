import serial
import time

def read_raw_com11():
    try:
        ser = serial.Serial('COM11', 921600, timeout=2.0)
    except Exception as e:
        print(f"Error: {e}")
        return
        
    time.sleep(0.5)
    ser.reset_input_buffer()
    
    print("Reading 200 bytes from COM11 at 921600...")
    data = ser.read(200)
    print(f"Received {len(data)} bytes:")
    print("Hex:")
    print(" ".join(f"{b:02X}" for b in data))
    print("ASCII:")
    print(data.decode('utf-8', errors='replace'))
    ser.close()

if __name__ == "__main__":
    read_raw_com11()
