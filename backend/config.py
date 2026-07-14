import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# On charge les variables d'environnement depuis le fichier .env
load_dotenv()

# Détecter si l'application est compilée avec PyInstaller (Frozen)
IS_FROZEN = getattr(sys, 'frozen', False)

if IS_FROZEN:
    # Répertoire temporaire d'extraction PyInstaller (fichiers statiques)
    BUNDLE_DIR = Path(sys._MEIPASS)
    # Répertoire persistant de l'exécutable pour les données utilisateur (scans, db)
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BUNDLE_DIR = Path(__file__).resolve().parent.parent
    BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data"
SCANS_DIR = DATA_DIR / "scans"
DB_PATH = DATA_DIR / "webtoons.db"

# Créer les répertoires s'ils n'existent pas
DATA_DIR.mkdir(parents=True, exist_ok=True)
SCANS_DIR.mkdir(parents=True, exist_ok=True)

# Configuration de l'API de Traduction
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
DEEPL_API_KEY = os.getenv("DEEPL_API_KEY")
NGROK_AUTHTOKEN = os.getenv("NGROK_AUTHTOKEN")

# Autres paramètres
DOWNLOAD_DELAY_MIN = 1.5  # secondes
DOWNLOAD_DELAY_MAX = 3.5  # secondes
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
