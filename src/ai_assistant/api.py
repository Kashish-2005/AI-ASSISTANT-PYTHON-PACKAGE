import time
import requests
from .config import API_KEY, API_URL

def call_gemini(payload):
    if not API_KEY or API_KEY == "YOUR_KEY_HERE":
        return "API key not configured"

    for attempt in range(5):
        try:
            response = requests.post(
                f"{API_URL}?key={API_KEY}",
                json=payload,
                timeout=30
            )
            response.raise_for_status()
            return response.json()["candidates"][0]["content"]["parts"][0]["text"]
        except requests.exceptions.RequestException:
            time.sleep(2 ** attempt)

    return "Request failed after retries"
