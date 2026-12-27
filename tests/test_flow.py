"""Run with python -m unittest discover -s tests -v."""
import os, sys, tempfile, unittest
from pathlib import Path
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

class AttendanceFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        os.environ.update(DB_DRIVER="sqlite",DEMO_MODE="true",SQLITE_PATH=str(Path(cls.temp.name)/"test.db"))
        from app import app
        cls.client=TestClient(app)
        cls.client.__enter__()
    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None)
        cls.temp.cleanup()
    def login(self,role):
        response=self.client.post("/api/login",json={"email":role+"@demo.local","password":"Demo@12345"})
        self.assertEqual(response.status_code,200,response.text)
        return {"Authorization":"Bearer "+response.json()["token"]}
    def test_end_to_end(self):
        c=self.client
        self.assertEqual(c.get("/").status_code,200)
        self.assertEqual(c.get("/api/courses").status_code,401)
        self.assertEqual(c.post("/api/login",json={"email":"student@demo.local","password":"wrong"}).status_code,401)
        admin,faculty,student=(self.login(r) for r in ("admin","faculty","student"))
        self.assertEqual(c.get("/api/users",headers=student).status_code,403)
        self.assertEqual(c.get("/api/users",headers=admin).status_code,200)
        courses=c.get("/api/courses",headers=faculty).json()
        course=courses[0]["id"]
        self.assertEqual(c.post("/api/sessions",headers=student,json={"course_id":course,"label":"Forbidden","duration":2}).status_code,403)
        result=c.post("/api/sessions",headers=faculty,json={"course_id":course,"label":"Test lecture","duration":10})
        self.assertEqual(result.status_code,200,result.text)
        sid=result.json()["id"]
        session=next(s for s in c.get("/api/sessions",headers=faculty).json() if s["id"]==sid)
        code=session["code"]
        self.assertNotIn("code",next(s for s in c.get("/api/sessions",headers=student).json() if s["id"]==sid))
        qr=c.get(f"/api/sessions/{sid}/qr",headers=faculty)
        self.assertEqual(qr.status_code,200,qr.text if qr.status_code!=200 else "")
        self.assertTrue(qr.content.startswith(b"\x89PNG"))
        self.assertEqual(c.get(f"/api/sessions/{sid}/qr",headers=student).status_code,403)
        self.assertEqual(c.post(f"/api/sessions/{sid}/rotate",headers=faculty).status_code,200)
        self.assertEqual(c.post("/api/checkin",headers=student,json={"code":code}).status_code,400)
        code=next(s for s in c.get("/api/sessions",headers=faculty).json() if s["id"]==sid)["code"]
        self.assertEqual(c.post("/api/checkin",headers=student,json={"code":code}).json()["status"],"present")
        self.assertEqual(c.post("/api/checkin",headers=student,json={"code":code}).status_code,409)
        roster=c.get(f"/api/sessions/{sid}/roster",headers=faculty).json()
        self.assertEqual(sum(r["status"]=="present" for r in roster),1)
        other=next(r for r in roster if r["status"]=="absent")
        self.assertEqual(c.put(f"/api/sessions/{sid}/roster/{other['id']}",headers=faculty,json={"status":"excused"}).status_code,200)
        self.assertEqual(c.post(f"/api/sessions/{sid}/close",headers=faculty).status_code,200)
        self.assertEqual(c.post("/api/checkin",headers=student,json={"code":code}).status_code,400)
        reports=c.get("/api/reports",headers=student).json()
        self.assertTrue(all(r["email"]=="student@demo.local" for r in reports))
        self.assertIn("course_code",c.get("/api/reports.csv",headers=faculty).text)
        self.assertGreater(len(c.get("/api/audit",headers=admin).json()),0)
        self.assertEqual(c.post("/api/logout",headers=student).status_code,200)
        self.assertEqual(c.get("/api/me",headers=student).status_code,401)
    def test_admin_creation(self):
        c=self.client;admin=self.login("admin")
        response=c.post("/api/users",headers=admin,json={"name":"New Student","email":"new@example.com","password":"TestPass123","role":"student"})
        self.assertEqual(response.status_code,200,response.text)
        uid=response.json()["id"]
        faculty=next(u for u in c.get("/api/users",headers=admin).json() if u["role"]=="faculty")
        new=c.post("/api/courses",headers=admin,json={"code":"TEST123","title":"Test course","faculty_id":faculty["id"]})
        self.assertEqual(new.status_code,200,new.text)
        cid=new.json()["id"]
        self.assertEqual(c.post(f"/api/courses/{cid}/enroll",headers=admin,json={"student_id":uid}).status_code,200)
        self.assertEqual(c.post(f"/api/courses/{cid}/enroll",headers=admin,json={"student_id":uid}).status_code,409)
        new_student=c.post("/api/login",json={"email":"new@example.com","password":"TestPass123"}).json()
        headers={"Authorization":"Bearer "+new_student["token"]}
        self.assertEqual(len(c.get("/api/courses",headers=headers).json()),1)

if __name__=="__main__": unittest.main()
