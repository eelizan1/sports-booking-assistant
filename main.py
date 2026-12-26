"""Starts the API. Run with: uvicorn main:app --reload

Railway finds this file by itself and runs the same command (see docs/railway.md).
"""

from dotenv import load_dotenv

from booking_assistant.bootstrap import build_app
from booking_assistant.config import Settings
from booking_assistant.web.app import create_server

load_dotenv()  # before Settings and the Claude client read the environment

app = create_server(build_app(Settings()))
