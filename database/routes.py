# backend/database/routes.py
from fastapi import Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

import os
import motor.motor_asyncio
import hashlib
import secrets
import smtplib
import time
from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import BaseModel, EmailStr
from typing import List
from email.message import EmailMessage
from bson import ObjectId
from dotenv import load_dotenv
import jwt
from datetime import datetime, timedelta
import os

# ...existing code...
from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import BaseModel, EmailStr
from typing import List
import motor.motor_asyncio
import os
import hashlib
import secrets
import time
import smtplib
from email.message import EmailMessage
from bson import ObjectId
from dotenv import load_dotenv

# -----------------------------
# Load environment variables
# -----------------------------
load_dotenv()
MONGO_URI = os.getenv("MONGO_URI")
DB_NAME = os.getenv("DB_NAME")
SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT") or 587)
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASS = os.getenv("SMTP_PASS")
FROM_EMAIL = os.getenv("FROM_EMAIL", "no-reply@example.com")
OTP_EXPIRY_SECONDS = int(os.getenv("OTP_EXPIRY_SECONDS") or 300)  # 5 minutes

# -----------------------------
# MongoDB setup
# -----------------------------
client = motor.motor_asyncio.AsyncIOMotorClient(MONGO_URI)
db = client[DB_NAME]

# -----------------------------
# FastAPI router
# -----------------------------
router = APIRouter()

# -----------------------------
# Pydantic models
# -----------------------------
class User(BaseModel):
    email: EmailStr
    password: str
    region_access: str

class UserLogin(BaseModel):
    email: EmailStr
    otp: str

class Project(BaseModel):
    project_name: str
    region: str
    vendor: str
    timeline: int
    cost: float
    status: str

# -----------------------------
# Helper functions
# -----------------------------
def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

def gen_otp() -> str:
    return f"{secrets.randbelow(1000000):06d}"

def hash_with_salt(salt: str, value: str) -> str:
    return hashlib.sha256((salt + value).encode()).hexdigest()

def send_email_smtp(to_email: str, subject: str, body: str):
    if not SMTP_HOST or not SMTP_USER or not SMTP_PASS:
        print(f"DEV EMAIL to {to_email}: subject={subject} body={body}")
        return
    msg = EmailMessage()
    msg["From"] = FROM_EMAIL
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as smtp:
        smtp.starttls()
        smtp.login(SMTP_USER, SMTP_PASS)
        smtp.send_message(msg)

# -----------------------------
# Routes
# -----------------------------
# JWT auth dependency
security = HTTPBearer()
SECRET_KEY = os.getenv("JWT_SECRET_KEY", "bunny123")
ALGORITHM = "HS256"

async def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload  # you can access payload['email'] if needed
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

# Register user
@router.post("/register")
async def register_user(user: User):
    existing = await db.users.find_one({"email": user.email})
    if existing:
        raise HTTPException(status_code=400, detail="User already exists")
    user_dict = user.dict()
    user_dict["password"] = hash_password(user.password)
    await db.users.insert_one(user_dict)
    return {"message": "User registered successfully"}

# Send OTP
@router.post("/send-otp")
async def send_otp(payload: dict, background_tasks: BackgroundTasks):
    email = payload.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Email is required")
    user = await db.users.find_one({"email": email})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    otp = gen_otp()
    salt = secrets.token_hex(8)
    otp_hash = hash_with_salt(salt, otp)
    now = int(time.time())
    expires_at = now + OTP_EXPIRY_SECONDS

    await db.otps.update_one(
        {"email": email},
        {"$set": {"otp_hash": otp_hash, "salt": salt, "expires_at": expires_at, "created_at": now}},
        upsert=True
    )

    subject = "Your PowerGrid OTP"
    body = f"Your OTP is: {otp}\nExpires in {OTP_EXPIRY_SECONDS//60} minutes."
    background_tasks.add_task(send_email_smtp, email, subject, body)

    return {"detail": "OTP generated and sent (if email configured)"}

# Login user
@router.post("/login")
async def login_user(login: UserLogin):
    user = await db.users.find_one({"email": login.email})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    otp_record = await db.otps.find_one({"email": login.email})
    if not otp_record:
        raise HTTPException(status_code=401, detail="Invalid or expired OTP")

    now = int(time.time())
    if otp_record.get("expires_at", 0) < now:
        await db.otps.delete_one({"email": login.email})
        raise HTTPException(status_code=401, detail="Invalid or expired OTP")

    salt = otp_record.get("salt")
    expected_hash = otp_record.get("otp_hash")
    provided_hash = hash_with_salt(salt, login.otp)
    if provided_hash != expected_hash:
        raise HTTPException(status_code=401, detail="Invalid OTP")

    await db.otps.delete_one({"email": login.email})

     # --- JWT generation ---
    SECRET_KEY = os.getenv("JWT_SECRET_KEY", "bunny123")
    ALGORITHM = "HS256"

    payload = {
    "email": user["email"],
    "exp": datetime.utcnow() + timedelta(hours=1)  # token expires in 1 hour
 }

    token = jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

    return {
    "message": "Login successful",
    "region_access": user.get("region_access"),
    "token": token
}

@router.get("/get_projects/{region}", response_model=List[dict])
async def get_projects(region: str, user_payload: dict = Depends(verify_token)):
    projects_cursor = db.projects.find({"region": region})
    projects = []
    async for project in projects_cursor:
        project["_id"] = str(project["_id"])
        projects.append(project)
    return projects

# Get project by ID
@router.get("/get_project_by_id/{project_id}", response_model=dict)
async def get_project_by_id(project_id: str, user_payload: dict = Depends(verify_token)):
    project = await db.projects.find_one({"_id": ObjectId(project_id)})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    project["_id"] = str(project["_id"])
    return project

# Get all vendors
# Get all vendors
@router.get("/vendors", response_model=List[dict])
async def get_vendors(user_payload: dict = Depends(verify_token)):
    vendors_cursor = db.vendors.find()
    vendors = []
    async for vendor in vendors_cursor:
        vendor["_id"] = str(vendor["_id"])
        vendors.append(vendor)
    return vendors



# Add project route
@router.post("/add_project")
async def add_project(project: Project, user_payload: dict = Depends(verify_token)):
    project_dict = project.dict()
    await db.projects.insert_one(project_dict)
    return {"message": "Project added successfully", "project": project_dict}

