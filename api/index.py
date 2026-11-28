# Vercel entry: serves the FastAPI app from backend/ as one Python function.
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from main import app  # noqa: E402,F401
