# backend/main.py
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
import os

# Load environment variables
load_dotenv()

# Import Bunny's database router
from database.routes import router as db_router

# Initialize FastAPI app
app = FastAPI(
    title="PowerGrid Backend - Database & Auth",
    description="Handles Users, Projects, Vendors, and Authentication",
    version="1.0.0"
)

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # replace "*" with frontend URL in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Bunny's router
app.include_router(db_router, prefix="/db", tags=["Database/Auth"])

# Health check
@app.get("/", tags=["Health Check"])
async def root():
    return {"status": "Database & Auth service running", "version": "1.0.0"}
