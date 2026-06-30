"""
camera_client.py — runs on your LAPTOP (or Pi later)
Continuously captures frames, sends to Flask backend, prints result.

Usage:
    python camera_client.py
    python camera_client.py --url http://192.168.1.10:5000   # if backend is on another machine
"""

import argparse
import time

import cv2
import requests

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
DEFAULT_URL = "http://localhost:5000"
CHECK_INTERVAL = 3      # seconds between API calls (saves Azure credits)
CAMERA_INDEX = 0        # 0 = default webcam; change if you have multiple cameras


def run(backend_url: str):
    cap = cv2.VideoCapture(CAMERA_INDEX)
    if not cap.isOpened():
        print("❌  Cannot open camera")
        return

    last_check = 0.0
    last_message = "Scanning..."
    last_color = (200, 200, 200)

    print(f"📷  Camera ready. Sending to {backend_url}")
    print("     Press  q  to quit.")

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        now = time.time()

        # ── Send frame to backend every CHECK_INTERVAL seconds ──
        if now - last_check >= CHECK_INTERVAL:
            last_check = now

            _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
            image_bytes = buf.tobytes()

            try:
                resp = requests.post(
                    f"{backend_url}/api/identify",
                    data=image_bytes,
                    headers={"Content-Type": "application/octet-stream"},
                    timeout=12,
                )
                result = resp.json()
                status = result.get("status", "")
                last_message = result.get("message", status)

                if status == "recognised":
                    last_color = (50, 205, 50)       # green
                elif status == "unknown":
                    last_color = (0, 0, 220)         # red
                else:
                    last_color = (200, 200, 200)     # grey

                print(f"[{time.strftime('%H:%M:%S')}]  {last_message}")

            except requests.exceptions.ConnectionError:
                last_message = "Backend offline"
                last_color = (0, 140, 255)
                print("⚠️   Cannot reach backend — is app.py running?")
            except Exception as exc:
                last_message = f"Error: {exc}"
                last_color = (0, 140, 255)
                print(f"⚠️   {exc}")

        # ── Overlay message on frame ──
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, 0), (frame.shape[1], 50), (0, 0, 0), -1)
        cv2.addWeighted(overlay, 0.5, frame, 0.5, 0, frame)
        cv2.putText(
            frame,
            last_message,
            (10, 32),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.75,
            last_color,
            2,
            cv2.LINE_AA,
        )

        cv2.imshow("Smart Attendance — press q to quit", frame)
        if cv2.waitKey(30) & 0xFF == ord("q"):
            break

    cap.release()
    cv2.destroyAllWindows()
    print("👋  Camera closed.")


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=DEFAULT_URL, help="Backend URL")
    args = parser.parse_args()
    run(args.url)
