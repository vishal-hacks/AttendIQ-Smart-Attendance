"""FastAPI attendance service. MySQL for deployment; SQLite for local demo/testing."""
import csv, hashlib, hmac, io, os, secrets, sqlite3, time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from contextlib import asynccontextmanager

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
DB = os.getenv("DB_DRIVER", "sqlite").lower()
DEMO = os.getenv("DEMO_MODE", "true").lower() == "true"

def now(): return int(time.time())
def iso(t): return datetime.fromtimestamp(t, timezone.utc).isoformat()
def digest(value): return hashlib.sha256(value.encode()).hexdigest()
def hash_password(value, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.pbkdf2_hmac("sha256", value.encode(), bytes.fromhex(salt), 240000).hex()
def verify_password(value, stored):
    return hmac.compare_digest(hash_password(value, stored.split(":")[0]), stored)

class Database:
    def __init__(self, conn): self.conn = conn
    def run(self, sql, args=()):
        cursor = self.conn.cursor()
        cursor.execute(sql.replace("?", "%s") if DB == "mysql" else sql, args)
        return cursor
    def all(self, sql, args=()):
        cursor = self.run(sql, args)
        return [dict(r) for r in cursor.fetchall()]
    def one(self, sql, args=()):
        rows = self.all(sql, args)
        return rows[0] if rows else None

@contextmanager
def database():
    if DB == "mysql":
        import pymysql
        conn = pymysql.connect(host=os.getenv("MYSQL_HOST", "localhost"), port=int(os.getenv("MYSQL_PORT", "3306")),
            user=os.getenv("MYSQL_USER", "attendance"), password=os.getenv("MYSQL_PASSWORD", ""),
            database=os.getenv("MYSQL_DATABASE", "attendance"), charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor)
    else:
        conn = sqlite3.connect(os.getenv("SQLITE_PATH", str(ROOT / "attendance.db")), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield Database(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally: conn.close()

def initialize():
    pk = "INTEGER PRIMARY KEY AUTO_INCREMENT" if DB == "mysql" else "INTEGER PRIMARY KEY AUTOINCREMENT"
    with database() as d:
        for sql in [
            f"CREATE TABLE IF NOT EXISTS users (id {pk}, name VARCHAR(120) NOT NULL, email VARCHAR(180) UNIQUE NOT NULL, password VARCHAR(200) NOT NULL, role VARCHAR(20) NOT NULL)",
            f"CREATE TABLE IF NOT EXISTS courses (id {pk}, code VARCHAR(30) UNIQUE NOT NULL, title VARCHAR(120) NOT NULL, faculty_id INTEGER NOT NULL, FOREIGN KEY(faculty_id) REFERENCES users(id))",
            "CREATE TABLE IF NOT EXISTS enrollments (course_id INTEGER NOT NULL, student_id INTEGER NOT NULL, PRIMARY KEY(course_id,student_id), FOREIGN KEY(course_id) REFERENCES courses(id), FOREIGN KEY(student_id) REFERENCES users(id))",
            f"CREATE TABLE IF NOT EXISTS sessions (id {pk}, course_id INTEGER NOT NULL, label VARCHAR(120) NOT NULL, start_at BIGINT NOT NULL, end_at BIGINT NOT NULL, code VARCHAR(80) UNIQUE NOT NULL, closed INTEGER NOT NULL DEFAULT 0, FOREIGN KEY(course_id) REFERENCES courses(id))",
            "CREATE TABLE IF NOT EXISTS attendance (session_id INTEGER NOT NULL, student_id INTEGER NOT NULL, status VARCHAR(20) NOT NULL, checked_at BIGINT NOT NULL, PRIMARY KEY(session_id,student_id), FOREIGN KEY(session_id) REFERENCES sessions(id), FOREIGN KEY(student_id) REFERENCES users(id))",
            "CREATE TABLE IF NOT EXISTS auth_tokens (token VARCHAR(64) PRIMARY KEY, user_id INTEGER NOT NULL, expires BIGINT NOT NULL, FOREIGN KEY(user_id) REFERENCES users(id))",
            f"CREATE TABLE IF NOT EXISTS audit (id {pk}, actor_id INTEGER NOT NULL, action VARCHAR(255) NOT NULL, created_at BIGINT NOT NULL, FOREIGN KEY(actor_id) REFERENCES users(id))",
        ]: d.run(sql)
        if d.one("SELECT id FROM users LIMIT 1"): return
        if DEMO:
            password = hash_password("Demo@12345")
            entries = [("Alex Morgan","admin@demo.local","admin"),("Dr. Priya Sharma","faculty@demo.local","faculty"),("Aarav Reddy","student@demo.local","student"),("Ananya Patel","ananya@demo.local","student"),("Ishaan Rao","ishaan@demo.local","student"),("Meera Iyer","meera@demo.local","student"),("Rohan Shah","rohan@demo.local","student"),("Diya Singh","diya@demo.local","student")]
            for name,email,role in entries: d.run("INSERT INTO users(name,email,password,role) VALUES(?,?,?,?)",(name,email,password,role))
            faculty = d.one("SELECT id FROM users WHERE role='faculty'")["id"]
            students = d.all("SELECT id FROM users WHERE role='student'")
            for code,title in [("CS301","Database Systems"),("CS302","Web Engineering"),("CS303","Computer Networks")]:
                cid = d.run("INSERT INTO courses(code,title,faculty_id) VALUES(?,?,?)",(code,title,faculty)).lastrowid
                for s in students: d.run("INSERT INTO enrollments VALUES(?,?)",(cid,s["id"]))
                for i in range(5):
                    t=now()-(5-i)*86400
                    sid=d.run("INSERT INTO sessions(course_id,label,start_at,end_at,code,closed) VALUES(?,?,?,?,?,1)",(cid,f"Lecture {i+1}",t,t+900,secrets.token_urlsafe(12))).lastrowid
                    for j,s in enumerate(students):
                        if (i+j+cid)%6 != 0: d.run("INSERT INTO attendance VALUES(?,?,?,?)",(sid,s["id"],"late" if (i+j)%7==0 else "present",t+90))
        else:
            email=os.getenv("ADMIN_EMAIL","").strip().lower()
            password=os.getenv("ADMIN_PASSWORD","")
            if not email or len(password)<12: raise RuntimeError("Set ADMIN_EMAIL and ADMIN_PASSWORD (at least 12 characters).")
            d.run("INSERT INTO users(name,email,password,role) VALUES(?,?,?,?)",("Administrator",email,hash_password(password),"admin"))

@asynccontextmanager
async def lifespan(app):
    initialize()
    yield

app = FastAPI(title="AttendIQ • Smart Attendance", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT/"static"), name="static")

@app.get("/", include_in_schema=False)
def home(): return FileResponse(ROOT/"static"/"index.html")

@app.get("/api/config")
def config(): return {"demo": DEMO}

class Login(BaseModel):
    email: str
    password: str
class UserCreate(BaseModel):
    name: str = Field(min_length=2,max_length=120)
    email: str = Field(min_length=3,max_length=180)
    password: str = Field(min_length=8,max_length=128)
    role: str
class CourseCreate(BaseModel):
    code: str = Field(min_length=2,max_length=30)
    title: str = Field(min_length=2,max_length=120)
    faculty_id: int
class Enrollment(BaseModel):
    student_id: int
class SessionCreate(BaseModel):
    course_id: int
    label: str = Field(min_length=2,max_length=120)
    duration: int = Field(default=10,ge=1,le=120)
class CheckIn(BaseModel):
    code: str = Field(min_length=6,max_length=100)
class Mark(BaseModel):
    status: str

def auth(request: Request):
    header=request.headers.get("Authorization","")
    if not header.startswith("Bearer "): raise HTTPException(401,"Please sign in.")
    with database() as d:
        user=d.one("SELECT u.id,u.name,u.email,u.role FROM users u JOIN auth_tokens t ON u.id=t.user_id WHERE t.token=? AND t.expires>?",(digest(header[7:]),now()))
    if not user: raise HTTPException(401,"Session expired. Sign in again.")
    return user

def require(user,*roles):
    if user["role"] not in roles: raise HTTPException(403,"You do not have permission for this action.")
def audit(d,user,action): d.run("INSERT INTO audit(actor_id,action,created_at) VALUES(?,?,?)",(user["id"],action,now()))
def course_access(d,user,cid):
    c=d.one("SELECT * FROM courses WHERE id=?",(cid,))
    if not c: raise HTTPException(404,"Course not found.")
    if user["role"]=="faculty" and c["faculty_id"]!=user["id"]: raise HTTPException(403,"Not your course.")
    if user["role"]=="student" and not d.one("SELECT 1 FROM enrollments WHERE course_id=? AND student_id=?",(cid,user["id"])): raise HTTPException(403,"Not enrolled.")
    return c
def session_access(d,user,sid):
    s=d.one("SELECT * FROM sessions WHERE id=?",(sid,))
    if not s: raise HTTPException(404,"Session not found.")
    course_access(d,user,s["course_id"])
    return s
def active(s): return not s["closed"] and s["start_at"]<=now()<s["end_at"]

@app.post("/api/login")
def login(body:Login):
    with database() as d:
        user=d.one("SELECT * FROM users WHERE email=?",(body.email.strip().lower(),))
        if not user or not verify_password(body.password,user["password"]): raise HTTPException(401,"Invalid email or password.")
        token=secrets.token_urlsafe(32)
        d.run("DELETE FROM auth_tokens WHERE expires<=?",(now(),))
        d.run("INSERT INTO auth_tokens VALUES(?,?,?)",(digest(token),user["id"],now()+43200))
        return {"token":token,"user":{k:v for k,v in user.items() if k!="password"}}

@app.post("/api/logout")
def logout(request:Request,user=Depends(auth)):
    with database() as d: d.run("DELETE FROM auth_tokens WHERE token=?",(digest(request.headers["Authorization"][7:]),))
    return {"ok":True}

@app.get("/api/me")
def me(user=Depends(auth)): return user

@app.get("/api/users")
def users(user=Depends(auth)):
    require(user,"admin")
    with database() as d: return d.all("SELECT id,name,email,role FROM users ORDER BY name")

@app.post("/api/users")
def add_user(body:UserCreate,user=Depends(auth)):
    require(user,"admin")
    if body.role not in ("admin","faculty","student") or "@" not in body.email: raise HTTPException(400,"Invalid role or email.")
    with database() as d:
        email=body.email.strip().lower()
        if d.one("SELECT id FROM users WHERE email=?",(email,)): raise HTTPException(409,"Email already exists.")
        uid=d.run("INSERT INTO users(name,email,password,role) VALUES(?,?,?,?)",(body.name.strip(),email,hash_password(body.password),body.role)).lastrowid
        audit(d,user,f"Created {body.role} account {uid}")
        return {"id":uid}

def accessible_courses(d,user):
    sql="SELECT c.*,u.name AS faculty_name,(SELECT COUNT(*) FROM enrollments e WHERE e.course_id=c.id) AS students FROM courses c JOIN users u ON u.id=c.faculty_id"
    if user["role"]=="faculty": return d.all(sql+" WHERE c.faculty_id=? ORDER BY c.code",(user["id"],))
    if user["role"]=="student": return d.all(sql+" WHERE c.id IN (SELECT course_id FROM enrollments WHERE student_id=?) ORDER BY c.code",(user["id"],))
    return d.all(sql+" ORDER BY c.code")

@app.get("/api/courses")
def courses(user=Depends(auth)):
    with database() as d: return accessible_courses(d,user)

@app.post("/api/courses")
def add_course(body:CourseCreate,user=Depends(auth)):
    require(user,"admin")
    with database() as d:
        if not d.one("SELECT id FROM users WHERE id=? AND role='faculty'",(body.faculty_id,)): raise HTTPException(400,"Choose a faculty user.")
        if d.one("SELECT id FROM courses WHERE code=?",(body.code.strip().upper(),)): raise HTTPException(409,"Course code already exists.")
        cid=d.run("INSERT INTO courses(code,title,faculty_id) VALUES(?,?,?)",(body.code.strip().upper(),body.title.strip(),body.faculty_id)).lastrowid
        audit(d,user,f"Created course {cid}")
        return {"id":cid}

@app.post("/api/courses/{cid}/enroll")
def enroll(cid:int,body:Enrollment,user=Depends(auth)):
    require(user,"admin")
    with database() as d:
        course_access(d,user,cid)
        if not d.one("SELECT id FROM users WHERE id=? AND role='student'",(body.student_id,)): raise HTTPException(400,"Choose a student.")
        if d.one("SELECT 1 FROM enrollments WHERE course_id=? AND student_id=?",(cid,body.student_id)): raise HTTPException(409,"Student already enrolled.")
        d.run("INSERT INTO enrollments VALUES(?,?)",(cid,body.student_id))
        audit(d,user,f"Enrolled student {body.student_id} in course {cid}")
        return {"ok":True}

@app.get("/api/sessions")
def sessions(user=Depends(auth)):
    with database() as d:
        result=[]
        for c in accessible_courses(d,user):
            for s in d.all("SELECT * FROM sessions WHERE course_id=? ORDER BY start_at DESC",(c["id"],)):
                s["active"]=active(s);s["course"]=c["title"];s["course_code"]=c["code"];s["students"]=c["students"]
                if user["role"]=="student":
                    s.pop("code")
                    a=d.one("SELECT status FROM attendance WHERE session_id=? AND student_id=?",(s["id"],user["id"]))
                    s["my_status"]=a["status"] if a else ("pending" if s["active"] else "absent")
                else: s["marked"]=d.one("SELECT COUNT(*) AS n FROM attendance WHERE session_id=? AND status IN ('present','late')",(s["id"],))["n"]
                result.append(s)
        return sorted(result,key=lambda s:s["start_at"],reverse=True)

@app.post("/api/sessions")
def create_session(body:SessionCreate,user=Depends(auth)):
    require(user,"admin","faculty")
    with database() as d:
        course_access(d,user,body.course_id)
        t=now()
        sid=d.run("INSERT INTO sessions(course_id,label,start_at,end_at,code,closed) VALUES(?,?,?,?,?,0)",(body.course_id,body.label.strip(),t,t+body.duration*60,secrets.token_urlsafe(12))).lastrowid
        audit(d,user,f"Opened session {sid}")
        return {"id":sid}

@app.post("/api/sessions/{sid}/close")
def close_session(sid:int,user=Depends(auth)):
    require(user,"admin","faculty")
    with database() as d:
        session_access(d,user,sid)
        d.run("UPDATE sessions SET closed=1 WHERE id=?",(sid,))
        audit(d,user,f"Closed session {sid}")
        return {"ok":True}

@app.post("/api/sessions/{sid}/rotate")
def rotate(sid:int,user=Depends(auth)):
    require(user,"admin","faculty")
    with database() as d:
        if not active(session_access(d,user,sid)): raise HTTPException(409,"Session is closed or expired.")
        d.run("UPDATE sessions SET code=? WHERE id=?",(secrets.token_urlsafe(12),sid))
        audit(d,user,f"Rotated QR code for session {sid}")
        return {"ok":True}

@app.get("/api/sessions/{sid}/qr")
def qr(sid:int,request:Request,user=Depends(auth)):
    require(user,"admin","faculty")
    with database() as d:
        s=session_access(d,user,sid)
        if not active(s): raise HTTPException(409,"Session is closed or expired.")
    import qrcode
    base=os.getenv("PUBLIC_BASE_URL",str(request.base_url).rstrip("/"))
    img=qrcode.make(base+"/#checkin="+s["code"])
    out=io.BytesIO();img.save(out,format="PNG");out.seek(0)
    return StreamingResponse(out,media_type="image/png",headers={"Cache-Control":"no-store"})

@app.post("/api/checkin")
def checkin(body:CheckIn,user=Depends(auth)):
    require(user,"student")
    code=body.code.strip().split("#checkin=")[-1]
    with database() as d:
        s=d.one("SELECT * FROM sessions WHERE code=?",(code,))
        if not s or not active(s): raise HTTPException(400,"Invalid or expired attendance code.")
        course_access(d,user,s["course_id"])
        if d.one("SELECT 1 FROM attendance WHERE session_id=? AND student_id=?",(s["id"],user["id"])): raise HTTPException(409,"Attendance already recorded.")
        status="late" if now()-s["start_at"]>=300 else "present"
        try: d.run("INSERT INTO attendance VALUES(?,?,?,?)",(s["id"],user["id"],status,now()))
        except Exception as e:
            if "unique" in str(e).lower() or "duplicate" in str(e).lower(): raise HTTPException(409,"Attendance already recorded.")
            raise
        audit(d,user,f"Checked in to session {s['id']}")
        return {"status":status,"label":s["label"]}

@app.get("/api/sessions/{sid}/roster")
def roster(sid:int,user=Depends(auth)):
    require(user,"admin","faculty")
    with database() as d:
        s=session_access(d,user,sid)
        return d.all("SELECT u.id,u.name,u.email,COALESCE(a.status,'absent') AS status,a.checked_at FROM enrollments e JOIN users u ON u.id=e.student_id LEFT JOIN attendance a ON a.student_id=u.id AND a.session_id=? WHERE e.course_id=? ORDER BY u.name",(sid,s["course_id"]))

@app.put("/api/sessions/{sid}/roster/{student_id}")
def mark(sid:int,student_id:int,body:Mark,user=Depends(auth)):
    require(user,"admin","faculty")
    if body.status not in ("present","late","absent","excused"): raise HTTPException(400,"Invalid attendance status.")
    with database() as d:
        s=session_access(d,user,sid)
        if not d.one("SELECT 1 FROM enrollments WHERE course_id=? AND student_id=?",(s["course_id"],student_id)): raise HTTPException(404,"Student not enrolled.")
        if d.one("SELECT 1 FROM attendance WHERE session_id=? AND student_id=?",(sid,student_id)): d.run("UPDATE attendance SET status=?,checked_at=? WHERE session_id=? AND student_id=?",(body.status,now(),sid,student_id))
        else: d.run("INSERT INTO attendance VALUES(?,?,?,?)",(sid,student_id,body.status,now()))
        audit(d,user,f"Marked student {student_id} as {body.status} in session {sid}")
        return {"ok":True}

def report_data(d,user):
    results=[]
    for c in accessible_courses(d,user):
        students=d.all("SELECT u.id,u.name,u.email FROM enrollments e JOIN users u ON e.student_id=u.id WHERE e.course_id=?",(c["id"],))
        if user["role"]=="student": students=[s for s in students if s["id"]==user["id"]]
        total=d.one("SELECT COUNT(*) AS n FROM sessions WHERE course_id=? AND (closed=1 OR end_at<=?)",(c["id"],now()))["n"]
        for student in students:
            counts={r["status"]:r["n"] for r in d.all("SELECT a.status,COUNT(*) AS n FROM attendance a JOIN sessions s ON a.session_id=s.id WHERE s.course_id=? AND a.student_id=? AND (s.closed=1 OR s.end_at<=?) GROUP BY a.status",(c["id"],student["id"],now()))}
            present=counts.get("present",0);late=counts.get("late",0);excused=counts.get("excused",0);eligible=total-excused
            results.append({"course":c["title"],"course_code":c["code"],"name":student["name"],"email":student["email"],"total":total,"present":present,"late":late,"excused":excused,"absent":total-present-late-excused,"rate":round((present+late)*100/eligible,1) if eligible else None})
    return results

@app.get("/api/reports")
def reports(user=Depends(auth)):
    with database() as d: return report_data(d,user)

@app.get("/api/reports.csv")
def export(user=Depends(auth)):
    with database() as d: rows=report_data(d,user)
    out=io.StringIO();fields=["course_code","course","name","email","total","present","late","excused","absent","rate"]
    writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader()
    for row in rows:
        writer.writerow({k:("'"+v if isinstance(v,str) and v.startswith(("=", "+", "-", "@", "\t", "\r")) else v) for k,v in row.items()})
    return StreamingResponse(iter([out.getvalue()]),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=attendance-report.csv"})

@app.get("/api/audit")
def audit_log(user=Depends(auth)):
    require(user,"admin")
    with database() as d: return d.all("SELECT a.*,u.name FROM audit a JOIN users u ON a.actor_id=u.id ORDER BY a.id DESC LIMIT 100")
