from .api import call_gemini
from .extractors import extract_text

def main():
    print("AI Assistant CLI")
    while True:
        q = input("Ask something (or exit): ")
        if q.lower() == "exit":
            break

        payload = {
            "contents": [{"parts": [{"text": q}]}]
        }
        print(call_gemini(payload))
