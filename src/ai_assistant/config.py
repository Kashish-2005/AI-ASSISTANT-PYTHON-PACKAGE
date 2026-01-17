import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env file if present
load_dotenv()

RAW_API_KEY = os.getenv("GEMINI_API_KEY")

if not RAW_API_KEY:
    raise RuntimeError(
        "GEMINI_API_KEY not found. "
        "Set it as an environment variable or in a .env file."
    )

API_KEY = RAW_API_KEY.strip("'\"")

API_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-09-2025:generateContent"
)

DATA_DIR = Path.home() / ".ai_assistant"
DATA_DIR.mkdir(exist_ok=True)

RECIPES_FILE = DATA_DIR / "recipes.json"
