import serial
import time

def check_com11_speeds():
    print("================ Checking COM11 at 115200 ================")
    try:
        ser = serial.Serial('COM11', 115200, timeout=1.5)
        time.sleep(0.5)
        ser.reset_input_buffer()
        data = ser.read(500)
        ser.close()
        if data:
            print(f"Received {len(data)} bytes at 115200:")
            try:
                print(data.decode('utf-8', errors='replace')[:400])
            except Exception as e:
                print(f"Text decode fail: {e}")
        else:
            print("No data received at 115200.")
    except Exception as e:
        print(f"Could not open at 115200: {e}")

    print("\n================ Checking COM11 at 921600 ================")
    try:
        ser = serial.Serial('COM11', 921600, timeout=1.5)
        time.sleep(0.5)
        ser.reset_input_buffer()
        data = ser.read(500)
        ser.close()
        if data:
            print(f"Received {len(data)} bytes at 921600:")
            try:
                print(data.decode('utf-8', errors='replace')[:400])
            except Exception as e:
                print(f"Text decode fail: {e}")
            print(f"Hex: {data[:50].hex(' ')}")
        else:
            print("No data received at 921600.")
    except Exception as e:
        print(f"Could not open at 921600: {e}")

if __name__ == "__main__":
    check_com11_speeds()
