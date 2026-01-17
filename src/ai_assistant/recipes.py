import json
from uuid import uuid4
from .config import RECIPES_FILE

def load_recipes():
    if not RECIPES_FILE.exists():
        return []
    return json.loads(RECIPES_FILE.read_text())

def save_recipe(name, command):
    recipes = load_recipes()
    recipes.append({
        "id": str(uuid4()),
        "name": name,
        "command": command
    })
    RECIPES_FILE.write_text(json.dumps(recipes, indent=2))
