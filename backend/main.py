
import os

from fastapi import FastAPI, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware

from backend.test_runner import run_all_tests

app = FastAPI(
    title="Salesforce Automation API",
    description="Backend API for Salesforce Test Automation",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        o.strip() for o in os.getenv(
            "CORS_ORIGINS", "http://localhost:5173"
        ).split(",") if o.strip()
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def home():
    return {
        "message": "Salesforce Automation API is running"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "Salesforce Automation API"
    }


@app.post("/tests/run-all")
def execute_all_tests():

    result = run_all_tests()

    return result
