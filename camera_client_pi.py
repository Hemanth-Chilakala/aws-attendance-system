"""
camera_client_pi.py — runs on Raspberry Pi 4B
Same as camera_client.py but also drives a 16x2 I2C LCD.

Wiring (I2C LCD):
    LCD VCC  → Pi 5V   (pin 2)
    LCD GND  → Pi GND  (pin 6)
    LCD SDA  → Pi SDA  (pin 3 / GPIO2)
    LCD SCL  → Pi SCL  (pin 5 / GPIO3)

Usage:
    python camera_client_pi.py --url http://192.168.1.XX:5000
"""

import argparse
import time

import cv2
import requests

# ---------------------------------------------------------------------------
# LCD (16x2 I2C)  —  gracefully disabled if smbus2 not installed
# ---------------------------------------------------------------------------
try:
    import smbus2 as smbus
    _HAS_SMBUS = True
except ImportError:
    _HAS_SMBUS = False

LCD_ADDR = 0x27
I2C_BUS  = 1

# Constants
_CHR = 1
_CMD = 0
_LINE1 = 0x80
_LINE2 = 0xC0
_BACKLIGHT = 0x08
_ENABLE    = 0b00000100


class LCD:
    def __init__(self):
        self._ok = False
        if not _HAS_SMBUS:
            print("⚠️   smbus2 not found — LCD disabled (run: pip install smbus2)")
            return
        try:
            self._bus = smbus.SMBus(I2C_BUS)
            self._init_lcd()
            self._ok = True
        except Exception as exc:
            print(f"⚠️   LCD init failed: {exc}")

    # -- low-level --
    def _write_byte(self, data):
        self._bus.write_byte(LCD_ADDR, data)
        time.sleep(0.0001)

    def _strobe(self, data):
        self._write_byte(data | _ENABLE | _BACKLIGHT)
        time.sleep(0.0005)
        self._write_byte((data & ~_ENABLE) | _BACKLIGHT)
        time.sleep(0.0001)

    def _write4(self, data):
        self._write_byte(data | _BACKLIGHT)
        self._strobe(data)

    def _write(self, data, mode):
        self._write4(mode | (data & 0xF0) | _BACKLIGHT)
        self._write4(mode | ((data << 4) & 0xF0) | _BACKLIGHT)

    def _init_lcd(self):
        for _ in range(3):
            self._write4(0x03 << 4)
            time.sleep(0.005)
        self._write4(0x02 << 4)
        for cmd in (0x28, 0x0C, 0x01, 0x06):
            self._write(cmd, _CMD)
        time.sleep(0.002)

    # -- public --
    def show(self, line1: str, line2: str = ""):
        if not self._ok:
            print(f"LCD | {line1:<16} | {line2:<16}")
            return
        for addr, text in ((_LINE1, line1), (_LINE2, line2)):
            self._write(addr, _CMD)
            for ch in text[:16].ljust(16):
                self._write(ord(ch), _CHR)

    def clear(self):
        if self._ok:
            self._write(0x01, _CMD)
            time.sleep(0.002)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
CHECK_INTERVAL = 3      # seconds between API calls
CAMERA_INDEX   = 0


def run(backend_url: str):
    lcd = LCD()
    cap = cv2.VideoCapture(CAMERA_INDEX)

    if not cap.isOpened():
        lcd.show("Camera Error", "Check USB cam")
        print("❌  Cannot open camera")
        return

    lcd.show("Attendance", "System Ready")
    time.sleep(2)

    last_check = 0.0
    print(f"📷  Running. Backend → {backend_url}")
    print("     Ctrl+C to stop.")

    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                continue

            now = time.time()
            if now - last_check < CHECK_INTERVAL:
                time.sleep(0.05)
                continue

            last_check = now

            _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])

            try:
                resp = requests.post(
                    f"{backend_url}/api/identify",
                    data=buf.tobytes(),
                    headers={"Content-Type": "application/octet-stream"},
                    timeout=12,
                )
                result = resp.json()
                status = result.get("status", "")
                name   = result.get("name", "")

                if status == "recognised":
                    if result.get("already_marked"):
                        lcd.show(f"Hi {name[:10]}!", "Already Marked")
                    else:
                        lcd.show("ACCESS GRANTED", name[:16])
                    print(f"✅  {result.get('message')}")

                elif status == "unknown":
                    lcd.show("ACCESS DENIED", "Not Registered")
                    print("❌  Face not recognised")

                elif status == "no_face":
                    lcd.show("Scanning...", "Show your face")
                    print("👀  No face detected")

                else:
                    lcd.show("Error", result.get("message", "")[:16])

            except requests.exceptions.ConnectionError:
                lcd.show("Network Error", "Check backend")
                print("⚠️   Cannot reach backend")
            except Exception as exc:
                lcd.show("Error", str(exc)[:16])
                print(f"⚠️   {exc}")

    except KeyboardInterrupt:
        pass

    finally:
        cap.release()
        lcd.clear()
        lcd.show("System", "Stopped")
        print("\n👋  Done.")


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--url",
        default="http://localhost:5000",
        help="Flask backend URL (use your PC IP when running remotely)",
    )
    args = parser.parse_args()
    run(args.url)
