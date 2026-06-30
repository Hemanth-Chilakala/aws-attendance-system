# Smart Facial Attendance System
## Admin/User Portal Upgrade Setup Guide

This upgraded copy keeps your original stack and adds:
- User portal at `/`
- Admin portal at `/admin`
- Admin password login
- Today stats, present/absent lists, full attendance table, CSV export, delete person
- User attendance history lookup
- User confirmation page after successful scan
- Cloudflare Tunnel compatibility
- Correct forwarded IP detection for proxied requests
- Optional browser geofence for the new user portal

`aws_face_service.py` is intentionally unchanged.

---

# 1) New folder structure

Create a **new folder** so your old project stays untouched. This upgraded package is already structured like this:

```text
aws-attendance-system/
├── app.py
├── aws_face_service.py
├── camera_client.py
├── camera_client_pi.py
├── .env.example
├── requirements_pc.txt
├── requirements_pi.txt
├── SETUP_GUIDE.md
└── templates/
    ├── base.html
    ├── index.html
    ├── admin_login.html
    ├── admin_dashboard.html
    ├── user_confirmation.html
    └── error.html
```

The SQLite database file `attendance.db` will be created automatically in this new folder the first time you run `app.py`.

---

# 2) What changed in the backend

## User portal `/`
- Browser camera scan button
- Live location status indicator
- Search own attendance by name or person ID
- Redirects to a simple confirmation page after a successful mark

## Admin portal `/admin`
- Password login using `ADMIN_PASSWORD` in `app.py`
- Register new people
- View today’s stats
- See present and absent lists
- View all attendance records
- Export attendance CSV
- Delete registered persons

## Cloudflare Tunnel support
- The app now uses Flask/Werkzeug proxy handling so scheme and forwarded client details work correctly behind a proxy.
- It also reads `CF-Connecting-IP`, `X-Forwarded-For`, and `X-Real-IP` to detect the real client IP for attendance records.

## Database migration
If you already have an older `attendance.db`, the app automatically adds these extra columns if missing:
- `confidence`
- `source_ip`
- `user_agent`
- `marked_via`
- `latitude`
- `longitude`
- `location_status`
- `location_accuracy`

---

# 3) Settings you must configure first

All secrets are read from your `.env` file (copied from `.env.example`). Set at least:

```env
ADMIN_PASSWORD=your-admin-portal-password
FLASK_SECRET_KEY=some-long-random-secret-string
```

`ADMIN_PASSWORD` controls the `/admin` login. If it is left unset, the app falls
back to an insecure placeholder, so always set your own before exposing the app.

---

# 4) Windows laptop setup

## Step 1: Install Python
Install Python 3.11 or newer from python.org.
During setup, make sure **Add Python to PATH** is checked.

Verify:

```powershell
python --version
```

## Step 2: Put this upgraded project in a separate folder
Example:

```text
C:\smart-attendance-upgraded\
```

Copy all files from this upgraded package into that folder.

## Step 3: Create `.env`
Open PowerShell in the project folder and run:

```powershell
copy .env.example .env
```

Then edit `.env` and fill in your AWS keys:

```env
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=us-east-1
FLASK_SECRET_KEY=some-random-secret-string
ATTENDANCE_SITE_NAME=Main Campus
ATTENDANCE_LATITUDE=
ATTENDANCE_LONGITUDE=
ATTENDANCE_RADIUS_METERS=150
```

### Optional geofence
If you want the browser user portal to require location proximity:
- put your site latitude in `ATTENDANCE_LATITUDE`
- put your site longitude in `ATTENDANCE_LONGITUDE`
- keep radius in meters in `ATTENDANCE_RADIUS_METERS`

If latitude/longitude are blank, location checking stays disabled for the browser portal.

## Step 4: Create and activate a virtual environment

```powershell
python -m venv venv
venv\Scripts\activate
```

## Step 5: Install Python packages

```powershell
pip install -r requirements_pc.txt
```

## Step 6: Run the backend

```powershell
python app.py
```

Expected startup notes:
- AWS connected message if `.env` is correct
- geofence enabled or disabled message
- server listening on `http://localhost:5000`

## Step 7: Open the portals
- User portal: `http://localhost:5000/`
- Admin portal: `http://localhost:5000/admin`

## Step 8: Test the full flow

### Admin test
1. Open `/admin`
2. Enter your password from `app.py`
3. Register a person with a clear front-facing face photo
4. Confirm the new person appears in **Registered Persons**

### User test
1. Open `/`
2. Allow camera access
3. Allow location access if geofence is enabled
4. Click **Scan & Mark Attendance**
5. You should be redirected to the confirmation page
6. Search your attendance history using name or person ID

---

# 5) Raspberry Pi setup

This section covers running the **same upgraded project** on a Pi later.

## Step 1: Install Raspberry Pi OS packages

```bash
sudo apt update
sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip libatlas-base-dev
```

## Step 2: Copy the upgraded project to the Pi
Example:

```bash
mkdir -p ~/smart-attendance-upgraded
```

Copy the full project folder into `~/smart-attendance-upgraded`.

## Step 3: Create `.env`

```bash
cd ~/smart-attendance-upgraded
cp .env.example .env
nano .env
```

Fill in the same AWS settings, `ADMIN_PASSWORD`, and optional geofence values.

## Step 5: Create and activate a virtual environment

```bash
python3 -m venv venv
source venv/bin/activate
```

## Step 6: Install Python packages

```bash
pip install -r requirements_pi.txt
```

## Step 7: Run the Flask app on the Pi

```bash
python3 app.py
```

Now the same routes work on the Pi:
- `http://PI_IP:5000/`
- `http://PI_IP:5000/admin`

## Step 8: Run the Pi camera client if you want the external camera/LCD workflow
Your existing `camera_client_pi.py` still works with this upgraded backend because `/api/identify` was kept.

Run it like this:

```bash
python3 camera_client_pi.py --url http://127.0.0.1:5000
```

Or if the backend is on another machine:

```bash
python3 camera_client_pi.py --url http://YOUR_BACKEND_IP:5000
```

---

# 6) Cloudflare Tunnel setup

You asked for the Flask app to work behind Cloudflare Tunnel without backend code changes. The updated app already handles proxied IPs and forwarded headers correctly.

You have two practical ways to use Cloudflare Tunnel:

## Option A: Quick tunnel for testing only
Cloudflare documents quick tunnels as a development/testing feature. A random `trycloudflare.com` URL is created and forwarded to your local app.

### Windows quick tunnel
1. Start Flask locally:

```powershell
python app.py
```

2. Install `cloudflared` with Winget:

```powershell
winget install --id Cloudflare.cloudflared
```

Cloudflare’s downloads docs list Winget as an install method for Windows.

3. Start a quick tunnel:

```powershell
cloudflared tunnel --url http://localhost:5000
```

Cloudflare’s quick tunnel docs show the same `cloudflared tunnel --url http://localhost:<port>` pattern.

4. Use the generated public URL.

### Raspberry Pi / Linux quick tunnel
1. Start Flask:

```bash
python3 app.py
```

2. Install `cloudflared` from Cloudflare’s apt repo:

```bash
sudo mkdir -p --mode=0755 /usr/share/keyrings
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" | sudo tee /etc/apt/sources.list.d/cloudflared.list
sudo apt-get update && sudo apt-get install cloudflared
```

These are the install steps Cloudflare documents for Debian and Ubuntu.

3. Start the quick tunnel:

```bash
cloudflared tunnel --url http://localhost:5000
```

Quick tunnels are intended for testing/development, not production.

## Option B: Named tunnel for a fixed domain/subdomain
Cloudflare’s setup docs say the normal published-application flow is:
1. Create a tunnel in the Cloudflare dashboard
2. Add a public hostname route
3. Point it to your local service URL such as `http://localhost:5000`
4. Run `cloudflared` with the tunnel token on your host machine.

### Easiest named tunnel path
In the Cloudflare dashboard:
1. Go to **Networking > Tunnels**
2. Create a tunnel
3. Choose your OS
4. Add a published application route
5. Set the service URL to `http://localhost:5000`
6. Install and run `cloudflared` on the same machine as Flask with the command Cloudflare gives you. Cloudflare documents `cloudflared.exe service install <TUNNEL_TOKEN>` on Windows and `sudo cloudflared service install <TUNNEL_TOKEN>` on Linux/macOS.

### If you want Cloudflare Tunnel as a service
Cloudflare recommends running `cloudflared` as a service in most cases so it starts on boot and stays available.

#### Windows service notes
Cloudflare documents Windows service setup using `cloudflared.exe service install`, the service config directory, and login/config steps.

#### Linux/Pi service notes
Cloudflare documents `cloudflared service install`, then `systemctl start cloudflared`, and `systemctl status cloudflared` for Linux service management.

### Important tunnel notes
- Cloudflare says a domain on Cloudflare is required for a normal published application, while quick tunnels are for testing.
- Cloudflare also states `cloudflared` is lightweight enough for Raspberry Pi, laptops, and servers.

---

# 7) How the new browser location feature works

The browser portal uses geolocation only on the new user route `/`.

## What you configure
In `.env`:

```env
ATTENDANCE_SITE_NAME=Main Campus
ATTENDANCE_LATITUDE=12.9716
ATTENDANCE_LONGITUDE=77.5946
ATTENDANCE_RADIUS_METERS=150
```

## Behavior
- If latitude/longitude are not set, location check is disabled
- If geofence is enabled, the user page shows whether the browser is within range
- The new endpoint `/api/user/scan` blocks attendance if the browser is outside the allowed radius
- The old endpoint `/api/identify` still works without geofence so your existing PC/Pi clients do not break

That last point is important for backward compatibility.

---

# 8) Existing camera clients after this upgrade

## `camera_client.py`
No changes required. It still posts raw image bytes to:

```text
/api/identify
```

## `camera_client_pi.py`
No changes required for the upgraded backend. It also still uses:

```text
/api/identify
```

That means:
- your old camera scripts keep working
- the new browser user portal uses `/api/user/scan`
- the admin portal uses `/api/admin/...`

---

# 9) If you later want LCD + buzzer, which files do you edit?

## For Raspberry Pi hardware only
The main file to edit is:

```text
camera_client_pi.py
```

That is where the Pi already:
- reads the webcam
- calls the backend
- interprets `recognised`, `unknown`, and `no_face`
- updates the LCD

## For an LCD welcome message
You already have LCD logic in `camera_client_pi.py`.
You would mainly customize the text in the `if status == "recognised"` block.

## For a buzzer on wrong entry
Edit `camera_client_pi.py` and add buzzer GPIO code in the `elif status == "unknown"` block.
That is the cleanest place because the hardware is on the Pi, not in Flask.

Typical change pattern:
- import your GPIO library at the top
- define the buzzer pin
- initialize the pin once during startup
- turn the buzzer on briefly when `status == "unknown"`
- clean up GPIO in the `finally` block

## If you use a GPIO library not already installed
You may also need to edit:

```text
requirements_pi.txt
```

For example, if you choose `gpiozero` or another GPIO package, add it there.

## Do you need to edit `app.py` too?
Usually **no** for a simple buzzer/LCD flow.
The backend already returns enough status values:
- `recognised`
- `unknown`
- `no_face`
- `error`

You would only edit `app.py` if you want new hardware-specific states such as:
- separate status for blacklisted person
- special buzzer pattern for duplicate entry
- different output when location check fails

## Summary for hardware changes
- **LCD only**: edit `camera_client_pi.py`
- **Buzzer only**: edit `camera_client_pi.py`
- **GPIO library install**: maybe also edit `requirements_pi.txt`
- **Custom backend statuses**: edit `app.py`
- **Do not edit** `aws_face_service.py`

---

# 10) New API endpoints added in this upgrade

## Public/user
- `GET /api/public/config`
- `POST /api/user/scan`
- `GET /api/user/history?query=...`

## Admin
- `POST /api/admin/register`
- `GET /api/admin/overview`
- `GET /api/admin/records`
- `GET /api/admin/export.csv`
- `DELETE /api/admin/persons/<person_id>`

## Existing endpoints preserved
- `GET /api/status`
- `GET /api/people`
- `POST /api/register`
- `POST /api/identify`
- `GET /api/attendance/today`
- `GET /api/attendance/history`

---

# 11) New pip packages required

None.

This upgrade keeps using the packages you already had in your stack.

- Windows: install from `requirements_pc.txt`
- Raspberry Pi: install from `requirements_pi.txt`

Cloudflare Tunnel itself is **not** a pip package. Install `cloudflared` separately using Cloudflare’s documented install method for your OS.

---

# 12) Recommended first run order

## Windows first
1. Copy this project to a new folder
2. Create `.env` (copy from `.env.example`) and set `ADMIN_PASSWORD`
3. Fill in your AWS keys in `.env`
4. `python -m venv venv`
5. `venv\Scripts\activate`
6. `pip install -r requirements_pc.txt`
7. `python app.py`
8. Open `/admin` and register one person
9. Open `/` and test browser scan + history
10. Optionally expose with a Cloudflare quick tunnel

## Raspberry Pi later
1. Copy the same project to the Pi
2. Create `.env` and set `ADMIN_PASSWORD` plus your AWS keys
3. `python3 -m venv venv`
4. `source venv/bin/activate`
5. `pip install -r requirements_pi.txt`
6. `python3 app.py`
7. Test `/admin` and `/`
8. Optionally run `camera_client_pi.py`
9. Optionally install `cloudflared` and expose with a tunnel

---

# 13) Final practical advice

For your first test, do **not** start with Cloudflare Tunnel.
First get this working locally on Windows at:

```text
http://localhost:5000
```

Once local registration and attendance work, add Cloudflare Tunnel.
That makes troubleshooting much easier.
