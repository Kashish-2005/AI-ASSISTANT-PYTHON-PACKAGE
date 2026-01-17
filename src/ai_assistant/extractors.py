import fitz
from PIL import Image
from io import BytesIO
import base64

def extract_text(file_path):
    if file_path.endswith(".pdf"):
        with fitz.open(file_path) as pdf:
            return "".join(p.get_text() for p in pdf)

    if file_path.endswith((".jpg", ".png")):
        img = Image.open(file_path)
        buf = BytesIO()
        img.save(buf, format="JPEG")
        return base64.b64encode(buf.getvalue()).decode()

    with open(file_path, "r", errors="ignore") as f:
        return f.read()
