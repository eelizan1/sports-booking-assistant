"""Starts the API. Run with: uvicorn main:app --reload

Railway finds this file by itself and runs the same command (see docs/railway.md).
"""

import logging

from dotenv import load_dotenv

from booking_assistant.bootstrap import build_app
from booking_assistant.config import Settings
from booking_assistant.web.app import create_server

logging.basicConfig()
logging.getLogger("booking_assistant.timing").setLevel(logging.INFO)  # how long each reply took

load_dotenv()  # before Settings and the Claude client read the environment

app = create_server(build_app(Settings()))
