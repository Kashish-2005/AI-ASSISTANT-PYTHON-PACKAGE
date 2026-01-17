import requests
import json
import os
import time
import zipfile
import tarfile
import base64
from io import BytesIO
from uuid import uuid4
from pathlib import Path

# --- Third-party Imports ---
# In a PIP package, these are installed via pyproject.toml dependencies.
# We keep the try/except to provide a graceful warning if they aren't present.
try:
    import fitz  # PyMuPDF for PDF
    import docx  # python-docx
    from openpyxl import load_workbook
    from pptx import Presentation  # python-pptx
    from PIL import Image
except ImportError as e:
    print(f"FATAL WARNING: One or more required libraries failed to import: {e}. Some file processing features will fail.")

# --- Configuration ---
# API Key is loaded from environment variables.
RAW_API_KEY = os.environ.get("GEMINI_API_KEY", "YOUR_KEY_HERE")
API_KEY = RAW_API_KEY.strip("'\"") 
# Using the standard 2.5 flash preview model URL
API_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-09-2025:generateContent"
GROUNDED_MODEL_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-09-2025:generateContent"

# Persistent storage in user's home directory (~/.ai_assistant/)
# This ensures recipes are saved globally for the user, not just in the current folder.
RECIPES_DIR = Path.home() / ".ai_assistant"
RECIPES_DIR.mkdir(exist_ok=True)
COMMAND_RECIPES_FILE = RECIPES_DIR / 'command_recipes.json'


# --- Core API Interaction ---

def _call_gemini_api(payload, is_grounded=False, image_data_base64=None):
    """Handles the request to the Gemini API with support for image data and exponential backoff."""

    if API_KEY == "YOUR_KEY_HERE" or not API_KEY:
        return "Error: API Key is not set. Please set the GEMINI_API_KEY environment variable.", []

    url = f"{GROUNDED_MODEL_URL if is_grounded else API_URL}?key={API_KEY}"

    headers = {
        'Content-Type': 'application/json',
    }

    # 1. Prepare contents array (Handles multimodal input)
    contents_parts = payload.get('contents', [{}])[0].get('parts', [])

    if image_data_base64:
        image_part = {
            "inlineData": {
                "mimeType": "image/jpeg", 
                "data": image_data_base64
            }
        }
        contents_parts.insert(0, image_part)
        payload['contents'] = [{"parts": contents_parts}]

    if is_grounded:
        payload["tools"] = [{"google_search": {}}]

    max_retries = 5
    for attempt in range(max_retries):
        try:
            # Adding verify=False to bypass potential local SSL issues
            requests.packages.urllib3.disable_warnings(requests.packages.urllib3.exceptions.InsecureRequestWarning)
            response = requests.post(url, headers=headers, data=json.dumps(payload), verify=False)
            response.raise_for_status()

            result = response.json()
            candidate = result.get('candidates', [{}])[0]

            if candidate and candidate.get('content') and candidate['content'].get('parts'):
                text = candidate['content']['parts'][0].get('text', 'No response text found.')

                sources = []
                grounding_metadata = candidate.get('groundingMetadata', {})
                if grounding_metadata and grounding_metadata.get('groundingAttributions'):
                    sources = [
                        f"- [{attr.get('web', {}).get('title', 'Source')}]({attr.get('web', {}).get('uri', '#')})"
                        for attr in grounding_metadata['groundingAttributions']
                    ]
                return text, sources

            return "Error: AI response candidate was empty or malformed.", []

        except requests.exceptions.RequestException:
            if attempt < max_retries - 1:
                wait_time = 2 ** attempt
                time.sleep(wait_time)
            else:
                return "Error: Failed to get a response after multiple retries.", []

    return "Error: Failed to get a response.", []


# --- Document & Archive Extraction Helpers ---

def _extract_text_from_proprietary_docs(file_path: str) -> str:
    ext = os.path.splitext(file_path)[1].lower()
    content = []
    try:
        if ext == '.docx':
            doc = docx.Document(file_path)
            content.append("\n".join([p.text for p in doc.paragraphs]))
        elif ext == '.xlsx':
            workbook = load_workbook(file_path)
            for sheet_name in workbook.sheetnames:
                content.append(f"\n--- Spreadsheet: {sheet_name} ---\n")
                sheet = workbook[sheet_name]
                for row in sheet.iter_rows():
                    content.append(", ".join([str(cell.value) if cell.value is not None else "" for cell in row]))
        elif ext == '.pptx':
            presentation = Presentation(file_path)
            for i, slide in enumerate(presentation.slides):
                content.append(f"\n--- Slide {i + 1} ---")
                for shape in slide.shapes:
                    if hasattr(shape, "text"):
                        content.append(shape.text)
        return "\n".join(content)
    except Exception as e:
        return f"Error processing office file ({ext}): {e}"


def _extract_text_from_archive(file_path: str) -> str:
    ext = os.path.splitext(file_path)[1].lower()
    try:
        if ext == '.zip':
            with zipfile.ZipFile(file_path, 'r') as archive:
                return f"Archive Type: ZIP\nContents:\n" + "\n".join(archive.namelist())
        elif ext in ('.tar', '.gz', '.tgz', '.bz2'):
            with tarfile.open(file_path, 'r:*') as archive:
                return f"Archive Type: TAR\nContents:\n" + "\n".join(archive.getnames())
        return f"Error: Unsupported archive format: {ext}"
    except Exception as e:
        return f"Error processing archive: {e}"


def _get_image_base64(file_path: str) -> tuple:
    try:
        MAX_SIZE = (1024, 1024)
        img = Image.open(file_path)
        img.thumbnail(MAX_SIZE)
        buffer = BytesIO()
        img.save(buffer, format="JPEG")
        return base64.b64encode(buffer.getvalue()).decode('utf-8'), None
    except Exception as e:
        return None, f"Error: {e}"


def _extract_text_from_plain_and_pdf(file_path: str) -> str:
    ext = os.path.splitext(file_path)[1].lower()
    if ext == '.pdf':
        try:
            with fitz.open(file_path) as pdf_document:
                return "".join(page.get_text() for page in pdf_document)
        except Exception as e:
            return f"Error processing PDF: {e}"
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            return f.read()
    except Exception as e:
        return f"Error reading file: {e}"

# --- Feature Functions ---

def chat_with_grounding():
    print("\n--- 1. General AI Chat (Web Search) ---")
    query = input("Ask your question (or type 'back'):\n> ").strip()
    if not query or query.lower() == 'back': return

    payload = {"contents": [{"parts": [{"text": query}]}]}
    print("... Thinking ...")
    response_text, sources = _call_gemini_api(payload, is_grounded=True)
    
    print("\n" + "="*50)
    print("🤖 AI Response:")
    print(response_text)
    if sources:
        print("\n🌐 Sources (Grounding):")
        for source in sources: print(source)
    print("="*50 + "\n")


def code_explainer():
    print("\n--- 2. Code Explainer ---")
    print("Paste your code below. Type 'END' on a new line when finished.")
    code_lines = []
    while True:
        line = input()
        if line.strip().upper() == 'END': break
        code_lines.append(line)
    
    code_snippet = "\n".join(code_lines)
    if not code_snippet.strip(): return
        
    prompt = f"Explain the following code snippet thoroughly, focusing on purpose, inputs, and outputs:\n\n{code_snippet}"
    print("... Analyzing code ...")
    response_text, _ = _call_gemini_api({"contents": [{"parts": [{"text": prompt}]}]})
    print(f"\n🧠 Code Analysis:\n{response_text}\n")


def code_generator():
    print("\n--- 3. Code Generator ---")
    request = input("Describe the code you need:\n> ").strip()
    if not request: return
    
    sys_prompt = "You are an expert developer. Generate a complete, runnable solution. Wrap code in a single Markdown block."
    payload = {
        "contents": [{"parts": [{"text": request}]}],
        "systemInstruction": {"parts": [{"text": sys_prompt}]}
    }
    print("... Generating code ...")
    response_text, _ = _call_gemini_api(payload)
    print(f"\n💡 Generated Code:\n{response_text}\n")


def summarize_file():
    print("\n--- 4. Summarize Local File (Multi-format) ---")
    filepath = input("Enter the path to the file (or 'back'):\n> ").strip()
    if filepath.lower() == 'back': return
    if not os.path.exists(filepath): return print("Error: File not found.")

    ext = os.path.splitext(filepath)[1].lower()
    img_b64 = None
    if ext in ('.txt', '.md', '.log', '.py', '.js', '.json', '.yaml', '.pdf'):
        file_content = _extract_text_from_plain_and_pdf(filepath)
    elif ext in ('.zip', '.tar', '.gz', '.tgz'):
        file_content = _extract_text_from_archive(filepath)
    elif ext in ('.docx', '.xlsx', '.pptx'):
        file_content = _extract_text_from_proprietary_docs(filepath)
    elif ext in ('.jpg', '.jpeg', '.png', '.webp'):
        img_b64, err = _get_image_base64(filepath)
        file_content = "Summarize this image content." if not err else err
    else: return print("Error: Unsupported file type.")

    print("... Analyzing file ...")
    prompt = f"Summarize the following content concisely:\n\n{file_content}"
    response_text, _ = _call_gemini_api({"contents": [{"parts": [{"text": prompt}]}]}, image_data_base64=img_b64)
    print(f"\n📄 Summary of {os.path.basename(filepath)}:\n{response_text}\n")


# --- Recipe Vault Functions ---

def _load_recipes():
    if not COMMAND_RECIPES_FILE.exists(): return []
    try:
        return json.loads(COMMAND_RECIPES_FILE.read_text(encoding='utf-8'))
    except: return []

def _save_recipes(recipes):
    try:
        COMMAND_RECIPES_FILE.write_text(json.dumps(recipes, indent=4), encoding='utf-8')
        print(f"✅ Vault updated at {COMMAND_RECIPES_FILE}.")
    except Exception as e:
        print(f"Error saving recipes: {e}")

def _get_ai_suggested_tags(command):
    prompt = f"Provide 5 short comma-separated tags for this CLI command: {command}. No text."
    res, _ = _call_gemini_api({"contents": [{"parts": [{"text": prompt}]}]})
    return [t.strip().lower() for t in res.split(',') if t.strip()]

def suggest_new_command_recipe():
    print("\n--- 5. Generate New Recipe (AI) ---")
    desc = input("Describe the CLI task:\n> ").strip()
    if not desc: return
    prompt = f"Provide ONLY the shell command for: {desc}. No text."
    print("... Generating command ...")
    cmd, _ = _call_gemini_api({"contents": [{"parts": [{"text": prompt}]}]})
    cmd = cmd.strip().replace('`', '').replace('bash', '').strip()
    
    print(f"\n🤖 Suggested: {cmd}")
    if input("\nSave to vault? (y/n): ").lower() == 'y':
        tags = _get_ai_suggested_tags(cmd)
        recipes = _load_recipes()
        recipes.append({
            'id': str(uuid4()), 'name': desc[:60], 'command': cmd,
            'tags': tags, 'timestamp': time.ctime()
        })
        _save_recipes(recipes)

def add_known_command_recipe():
    print("\n--- 6. Add Known Recipe (Manual) ---")
    name = input("Enter recipe name:\n> ").strip()
    command = input("Paste the command:\n> ").strip()
    if not name or not command: return
    
    tags = _get_ai_suggested_tags(command)
    recipes = _load_recipes()
    recipes.append({
        'id': str(uuid4()), 'name': name, 'command': command,
        'tags': tags, 'timestamp': time.ctime()
    })
    _save_recipes(recipes)

def search_and_copy_recipe():
    print("\n--- 7. Search & View Recipe ---")
    recipes = _load_recipes()
    if not recipes: return print("Vault is empty.")
    
    query = input("Keyword or tag:\n> ").lower()
    matches = [r for r in recipes if query in r['name'].lower() or any(query in t for t in r['tags'])]
    
    if not matches: return print("No matches.")
    for i, r in enumerate(matches):
        print(f"{i+1}. {r['name']} | Tags: {', '.join(r['tags'])}")
    
    try:
        sel = int(input("\nSelect number to view command (0 to cancel):\n> ")) - 1
        if 0 <= sel < len(matches):
            print(f"\nFULL COMMAND:\n{matches[sel]['command']}\n")
    except: pass

def explain_command_recipe():
    print("\n--- 8. Explain Recipe (AI) ---")
    recipes = _load_recipes()
    if not recipes: return print("Vault is empty.")
    
    query = input("Search for recipe to explain:\n> ").lower()
    matches = [r for r in recipes if query in r['name'].lower()]
    if not matches: return print("No matches.")
    
    for i, r in enumerate(matches):
        print(f"{i+1}. {r['name']} | {r['command'][:50]}...")
    
    try:
        sel = int(input("\nSelect number to explain:\n> ")) - 1
        if 0 <= sel < len(matches):
            cmd = matches[sel]['command']
            prompt = f"Explain this shell command step-by-step: {cmd}"
            print("... Analyzing command ...")
            res, _ = _call_gemini_api({"contents": [{"parts": [{"text": prompt}]}]})
            print(f"\n🧠 AI Explanation for '{matches[sel]['name']}':\n{res}\n")
    except: pass


# --- Main Entry Point ---

def main_menu():
    """Primary entry point for the CLI package."""
    while True:
        print("\n" + "╭───────────────────────╮")
        print("│ 🤖 AI Assistant & Recipes │")
        print("╰───────────────────────╯")
        print("--- AI Analysis & Generation ---")
        print("1. 🗣 General Q&A (Web Search)")
        print("2. 💻 Explain Code Snippet")
        print("3. 💡 Code Generator")
        print("4. 📝 Summarize Local File")
        print("--- Command Recipe Vault ---")
        print("5. 🛠 Generate New Recipe (AI)")
        print("6. ➕ Add Known Recipe (Manual)")
        print("7. 🔍 Search & View Recipe")
        print("8. 🧠 Explain Recipe (AI)")
        print("9. 🚪 Exit")

        choice = input("\nEnter choice (1-9): ").strip()

        if choice == '1': chat_with_grounding()
        elif choice == '2': code_explainer()
        elif choice == '3': code_generator()
        elif choice == '4': summarize_file()
        elif choice == '5': suggest_new_command_recipe()
        elif choice == '6': add_known_command_recipe()
        elif choice == '7': search_and_copy_recipe()
        elif choice == '8': explain_command_recipe()
        elif choice == '9':
            print("Thank you for using the AI Assistant. Goodbye!")
            break
        else:
            print("Invalid selection.")

if __name__ == "__main__":
    main_menu()