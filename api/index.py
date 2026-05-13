"""Vercel serverless entry point — just re-exports the Flask app."""
import sys
from pathlib import Path

# Make sibling modules importable when Vercel runs this file
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import app  # noqa: F401,E402
