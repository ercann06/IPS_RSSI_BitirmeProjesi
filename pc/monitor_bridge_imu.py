import sys
import os
import time
import serial

# Add the pc directory to path to import ips modules
sys.path.append(os.path.abspath('.'))

try:
    from ips.bridge_parser import BridgeFrameParser
except ImportError:
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
    from ips.bridge_parser import BridgeFrameParser

port = 'COM10'
if len(sys.argv) > 1:
    port = sys.argv[1]

print(f"Connecting to A1 Bridge on {port} at 921600 baud...")
ser = None
try:
    ser = serial.Serial(port, 921600, timeout=0.1)
    parser = BridgeFrameParser()
    print("Listening for TAG IMU packets wirelessly forwarded by A1. Move the TAG!")
    print("Press Ctrl+C to stop streaming.\n")
    
    tag_received = False
    while True:
        if ser.in_waiting > 0:
            chunk = ser.read(ser.in_waiting)
            for tag_frame, telem in parser.feed(chunk):
                if tag_frame is not None:
                    tag_received = True
                    ax, ay, az = tag_frame.accel
                    gx, gy, gz = tag_frame.gyro
                    print(f"\r[TAG IMU] Accel: X={ax:+6.2f} Y={ay:+6.2f} Z={az:+6.2f} m/s\u00b2 | Gyro: X={gx:+6.3f} Y={gy:+6.3f} Z={gz:+6.3f} rad/s", end="", flush=True)
        time.sleep(0.01)
except KeyboardInterrupt:
    print("\n\n[+] Stopped by user.")
except Exception as e:
    print(f"\nError: {e}")
finally:
    if ser is not None:
        ser.close()
