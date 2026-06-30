# AWS-Based Attendance System

A cloud facial-recognition attendance system built with Flask and AWS Rekognition.
It provides a browser-based user portal for self-service attendance, a password-protected
admin portal for registration and reporting, and an optional Raspberry Pi camera client with
a 16x2 LCD. Faces are recognized in the cloud via AWS Rekognition; attendance is stored locally
in SQLite.

![Python](https://img.shields.io/badge/Python-3.11%2B-blue?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)
![AWS Rekognition](https://img.shields.io/badge/AWS-Rekognition-FF9900?logo=amazonaws&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

---

## Features

- Cloud face recognition using AWS Rekognition (free tier: 5,000 calls/month for 12 months).
- User portal (`/`): scan and mark attendance from the browser camera, then view a confirmation
  page and look up personal attendance history.
- Admin portal (`/admin`): password login, register people, view today's present/absent lists,
  browse the full attendance table, export CSV, and delete registered people.
- Optional browser geofence: restrict attendance to a configurable radius around a site location.
- Cloudflare Tunnel friendly: correct client-IP detection behind proxies
  (`CF-Connecting-IP`, `X-Forwarded-For`, `X-Real-IP`).
- Raspberry Pi camera client with a 16x2 I2C LCD for a standalone kiosk workflow.
- SQLite storage with automatic schema migration for older databases.

## Architecture

```
   +------------------+         +-------------------+         +-------------------+
   | Browser / Pi     |  image  | Flask backend     |  image  | AWS Rekognition   |
   | camera client    | ------> | (app.py)          | ------> | face collection   |
   +------------------+         +---------+---------+         +-------------------+
                                          |
                                          v
                                 +-------------------+
                                 | SQLite            |
                                 | persons +         |
                                 | attendance        |
                                 +-------------------+
```

1. A camera (browser or Pi client) captures a frame and posts it to the Flask backend.
2. The backend forwards the image to AWS Rekognition to index (register) or search (identify).
3. Recognized people are written to a local SQLite database, once per person per day.

## Project structure

```
aws-attendance-system/
├── app.py                  # Flask backend: user + admin portals, REST API
├── aws_face_service.py     # AWS Rekognition wrapper (index / search / delete faces)
├── camera_client.py        # Laptop/PC webcam client (posts frames to the backend)
├── camera_client_pi.py     # Raspberry Pi client with 16x2 I2C LCD support
├── reset_system.py         # Clears local data and/or the Rekognition collection
├── requirements_pc.txt     # Dependencies for Windows/PC
├── requirements_pi.txt     # Dependencies for Raspberry Pi
├── .env.example            # Configuration template (copy to .env)
├── SETUP_GUIDE.md          # Detailed setup, deployment & Cloudflare Tunnel guide
└── templates/              # Flask/Jinja HTML (user portal, admin portal, etc.)
```

The SQLite database `attendance.db` is created automatically on first run and is git-ignored.

## Prerequisites

- Python 3.11 or newer.
- An AWS account with an IAM user that has Rekognition access
  (e.g. the `AmazonRekognitionFullAccess` policy). Note the access key and secret.

## Quickstart (Windows / PC)

```bash
git clone https://github.com/Hemanth-Chilakala/aws-attendance-system.git
cd aws-attendance-system

python -m venv venv
venv\Scripts\activate
pip install -r requirements_pc.txt

# Configure credentials
copy .env.example .env
# then edit .env and fill in your AWS keys, ADMIN_PASSWORD and FLASK_SECRET_KEY

python app.py
```

Open:

- User portal: `http://localhost:5000/`
- Admin portal: `http://localhost:5000/admin`

In the admin portal, log in and register a person with a clear front-facing photo, then test a
scan from the user portal.

> An optional PC webcam client is available: `python camera_client.py --url http://localhost:5000`.

## Configuration

Settings are read from environment variables (via a `.env` file). See
[`.env.example`](.env.example) for the full template.

| Variable                  | Required | Description                                            |
| ------------------------- | -------- | ------------------------------------------------------ |
| `AWS_ACCESS_KEY_ID`       | Yes      | AWS IAM access key                                     |
| `AWS_SECRET_ACCESS_KEY`   | Yes      | AWS IAM secret key                                     |
| `AWS_REGION`              | No       | AWS region (default `us-east-1`)                       |
| `FLASK_SECRET_KEY`        | Yes      | Flask session secret; use a long random string         |
| `ADMIN_PASSWORD`          | Yes      | Password for the `/admin` portal                       |
| `ATTENDANCE_SITE_NAME`    | No       | Display name for the site                              |
| `ATTENDANCE_LATITUDE`     | No       | Site latitude; set with longitude to enable geofence   |
| `ATTENDANCE_LONGITUDE`    | No       | Site longitude                                         |
| `ATTENDANCE_RADIUS_METERS`| No       | Allowed radius in meters (default `150`)               |

## Raspberry Pi & remote access

The same backend runs on a Raspberry Pi 4B using `requirements_pi.txt`, and
`camera_client_pi.py` adds a 16x2 I2C LCD for a standalone kiosk. To expose the app over the
internet, the project is compatible with Cloudflare Tunnel.

See [`SETUP_GUIDE.md`](SETUP_GUIDE.md) for full Raspberry Pi setup, LCD wiring, and Cloudflare
Tunnel instructions.

## API overview

User / public:

- `GET /api/public/config`
- `POST /api/user/scan`
- `GET /api/user/history?query=...`

Admin (require login):

- `POST /api/admin/register`
- `GET /api/admin/overview`
- `GET /api/admin/records`
- `GET /api/admin/export.csv`
- `DELETE /api/admin/persons/<person_id>`

Legacy (kept for existing camera clients):

- `GET /api/status`, `GET /api/people`, `POST /api/register`, `POST /api/identify`,
  `GET /api/attendance/today`, `GET /api/attendance/history`

## Maintenance / reset

Use `reset_system.py` to clear local data and, optionally, the Rekognition collection (requires
AWS credentials in the environment). Run `python reset_system.py --help` for available options.

## Security & privacy

- This repository contains no credentials and no personal data. The `.env` file, the SQLite
  database, backups, and CSV exports are all git-ignored.
- Always set a strong `ADMIN_PASSWORD` and `FLASK_SECRET_KEY` before exposing the app.
- Face images are sent to AWS Rekognition for recognition; review AWS data handling and your
  local regulations before deploying with real users.

## License

Released under the [MIT License](LICENSE).
