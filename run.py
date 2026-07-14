import os
import sys
import time
import webbrowser
import threading
import logging

# Configurer les logs de démarrage
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("launcher")

# Importer la configuration et s'assurer que les répertoires de données existent
try:
    from backend.config import NGROK_AUTHTOKEN, DB_PATH, SCANS_DIR
    logger.info("Configuration du backend chargée avec succès.")
except Exception as e:
    logger.error(f"Erreur lors du chargement de la configuration : {e}")
    sys.exit(1)

def open_browser_after_delay():
    """Attend que le serveur démarre puis ouvre l'application dans le navigateur."""
    time.sleep(1.5)
    logger.info("Ouverture automatique du navigateur sur http://localhost:8000 ...")
    try:
        webbrowser.open("http://localhost:8000")
    except Exception as e:
        logger.error(f"Impossible d'ouvrir le navigateur automatiquement : {e}")

def setup_ngrok():
    """Initialise le tunnel Ngrok si un jeton (token) est présent."""
    if not NGROK_AUTHTOKEN:
        logger.info("Aucun token Ngrok détecté dans le fichier .env. Le serveur fonctionnera uniquement en local.")
        return None

    logger.info("Token Ngrok détecté ! Tentative d'initialisation du tunnel public...")
    try:
        from pyngrok import ngrok, conf
        
        # Appliquer le token d'authentification
        ngrok.set_auth_token(NGROK_AUTHTOKEN)
        
        # Lancer le tunnel HTTP sur le port 8000
        tunnel = ngrok.connect(8000)
        
        # Afficher le lien dans un grand encadré visible dans la console
        logger.info("\n" + "="*70 + "\n" +
                    f" TUNNEL NGROK ACTIF !\n" +
                    f" Partagez ce lien public sécurisé avec votre frère :\n" +
                    f" 👉 {tunnel.public_url}\n" +
                    "="*70 + "\n")
        return tunnel
    except ImportError:
        logger.error("La bibliothèque 'pyngrok' n'est pas installée. Le tunnel n'a pas pu être démarré.")
    except Exception as e:
        logger.error(f"Erreur lors de la création du tunnel Ngrok : {e}")
    return None

if __name__ == "__main__":
    # 1. Configurer Ngrok en arrière-plan
    setup_ngrok()

    # 2. Lancer le thread pour ouvrir le navigateur local après 1.5s
    threading.Thread(target=open_browser_after_delay, daemon=True).start()

    # 3. Lancer le serveur FastAPI avec Uvicorn
    port = int(os.environ.get("PORT", 8000))
    logger.info(f"Démarrage du serveur Uvicorn sur http://0.0.0.0:{port} ...")
    try:
        import uvicorn
        from backend.main import app
        uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
    except Exception as e:
        logger.error(f"Erreur fatale lors de l'exécution du serveur : {e}")
        input("\nAppuyez sur Entrée pour quitter...")
