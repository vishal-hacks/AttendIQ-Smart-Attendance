# AttendIQ — Advanced Smart Attendance System

A responsive college attendance application built with **HTML, CSS, JavaScript, Python, FastAPI and MySQL**. It also supports SQLite for an instant local demo, without configuring a database server.

## Features

| Administrator | Faculty | Student |
| --- | --- | --- |
| Create accounts and courses | Create time-limited QR sessions | View enrolled courses |
| Enroll students | Display and rotate QR codes | Scan QR links or enter codes |
| View attendance reports | View and correct session rosters | View personal attendance history |
| Export CSV and review audit log | Export own course reports | Export personal attendance report |

Attendance status is present, late, absent, or excused. Check-ins after five minutes are late; faculty can correct any roster status. Expired or closed codes cannot be used. Rotating a code invalidates the previous code. Students must be enrolled and cannot check in twice. Reports count completed sessions only, and excused sessions are excluded from attendance-rate denominators. Below 75% is flagged for review.

## 1. Run the instant demo (no MySQL needed)

Install Python 3.10+ and open a terminal in this project directory.

**Windows:**

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app:app --reload
```

If PowerShell blocks script execution, use `.venv\Scripts\python.exe -m pip install -r requirements.txt` and `.venv\Scripts\python.exe -m uvicorn app:app --reload` instead.

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn app:app --reload
```

Open **http://127.0.0.1:8000**.

| Role | Email | Password |
| --- | --- | --- |
| Admin | admin@demo.local | Demo@12345 |
| Faculty | faculty@demo.local | Demo@12345 |
| Student | student@demo.local | Demo@12345 |

The login screen also includes one-click demo account buttons. SQLite creates a local `attendance.db` containing fictional students, courses, sessions and attendance. Demo credentials are not suitable for deployment.

## 2. Configure MySQL (requested production-style database)

Install and start MySQL 8.x. Open the MySQL command line or Workbench as a database administrator. Run the SQL in `mysql-init.sql` to create the database and application account. **Change the example database password** before deployment.

Copy `.env.example` to `.env`:

```bash
# macOS/Linux
cp .env.example .env
# Windows PowerShell
Copy-Item .env.example .env
```

Edit `.env` with MySQL connection credentials, a valid administrator email, and a unique password of 12 or more characters. Keep `DEMO_MODE=false` for an empty institutional installation. Set it to true only to explore with fictional data. Startup creates the tables and initial accounts if the database is empty.

Restart Uvicorn. The app now persists data using MySQL via PyMySQL. Switching between database modes does not migrate existing data automatically. Database schemas are initialized on startup, not managed by a versioned migration framework.

## 3. Try a real QR session

1. Sign in as faculty (or administrator).
2. Choose **New session**, select a course, give the session a label and choose its duration.
3. On the Sessions page, select **Show QR**.
4. In another browser window or device, sign in as an enrolled student and enter the displayed attendance code, or scan the QR link using a phone camera.
5. Faculty can view the roster, correct statuses, rotate the QR code or close the session.
6. Use **Reports → Export CSV** for the completed-session attendance report.

**Phone scanning:** To scan a link on a separate phone, the server must be reachable by that phone. Uvicorn can listen on your local network via `python -m uvicorn app:app --host 0.0.0.0 --port 8000`. Configure `PUBLIC_BASE_URL` to the server's reachable origin, such as an HTTPS campus test URL. The in-app camera requires browser support for BarcodeDetector and a secure context (HTTPS or localhost); other browsers can use their device camera to open the QR link or paste the attendance code manually. The camera does not capture/store photos. Do not expose an unprotected demo server publicly.

## Architecture

```
HTML / CSS / vanilla JavaScript
                |
        JSON REST + bearer token
                |
             FastAPI
                |
      PyMySQL / SQLite adapter
                |
       MySQL (or local SQLite)
```

## Project layout

```
smart-attendance/
  app.py              FastAPI, authentication, service logic, schema
  static/
    index.html        Login and workspace layout
    style.css         Responsive desktop/mobile styling
    app.js            Interactive dashboards and API requests
  tests/
    test_flow.py      API integration tests
  requirements.txt    Dependencies
  mysql-init.sql      MySQL database/account bootstrap
  .env.example        Configuration template
  README.md           This guide
```

## Database design

- **users**: account identity, PBKDF2 password hash, role
- **courses**: unique course code and faculty owner
- **enrollments**: many-to-many course/student mapping
- **sessions**: course, label, start/end, random QR token, closure state
- **attendance**: composite primary key (session_id, student_id); check-in status and timestamp
- **auth_tokens**: hashed session tokens with expiration
- **audit**: who performed a recorded action and when

## API

Interactive API documentation: **http://127.0.0.1:8000/docs**

- POST /api/login, /api/logout
- GET /api/me
- GET/POST /api/users (admin)
- GET/POST /api/courses (POST admin)
- POST /api/courses/{id}/enroll (admin)
- GET/POST /api/sessions (POST faculty/admin)
- GET /api/sessions/{id}/qr (faculty/admin)
- POST /api/sessions/{id}/close, /rotate (faculty/admin)
- GET /api/sessions/{id}/roster (faculty/admin)
- PUT /api/sessions/{id}/roster/{student_id} (faculty/admin)
- POST /api/checkin (student)
- GET /api/reports, /api/reports.csv
- GET /api/audit (admin)

Use the token returned by login as `Authorization: Bearer <token>`. Role and course membership are checked on the backend. Sessions are represented internally as UTC Unix timestamps and shown in each browser's local time.

## Test

Install the optional TestClient dependency and run:

```bash
pip install httpx
python -m unittest discover -s tests -v
```

Tests use a temporary SQLite database and exercise authorization, account/course creation, enrollment, QR PNG generation, rotation, attendance, duplicate prevention, roster corrections, reports and logout.

## Boundaries and deployment checklist

This is a working educational full-stack project, not a production-ready attendance authority. Backend integration tests passed with SQLite. JavaScript syntax was checked, but browser smoke testing could not run because a compatible browser binary was unavailable. The MySQL connection path is supplied but needs to be tested on your MySQL server. QR codes are temporary shared credentials: a student can share one remotely, so the system alone cannot prove physical presence. No biometric or location collection is included. Enrollment is based on the current course roster; it is not historically snapshotted, so enrolling students after past sessions can affect historical percentages. For institutional deployment, add enrollment history, password reset and forced initial-password change, rate limiting, HTTPS, hardened server/session policies, database migrations and backups, monitoring, privacy notices, and administrative review of disputed attendance. Change all credentials and disable demo mode.

