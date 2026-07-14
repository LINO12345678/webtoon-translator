import os
import logging
from fastapi import FastAPI, BackgroundTasks, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pathlib import Path

from backend.config import DATA_DIR, SCANS_DIR
from backend.database import (
    init_db, add_series, add_chapter, list_series, get_series, list_chapters,
    get_chapter, get_pages, save_reading_progress, get_reading_progress,
    update_chapter_status, create_user, authenticate_user, create_session_token,
    verify_session_token, delete_session_token, list_user_series,
    add_series_to_user_library, save_user_reading_progress, get_user_reading_progress,
    delete_chapter_db, create_collection, delete_collection, list_collections,
    add_series_to_collection, remove_series_from_collection, get_series_collections,
    list_collection_series, remove_series_from_user_library, update_series_reading_mode,
    update_series_reading_direction, update_series_font_family, get_page, update_page_regions
)
from backend.downloader import extract_chapters_from_url, download_and_translate_chapter_task
from backend.pipeline import retypeset_page_text
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("api")

# Initialize database
init_db()

# Reset stuck background tasks on startup (self-healing)
from backend.database import get_db_connection
try:
    conn = get_db_connection()
    conn.execute("UPDATE chapters SET status = 'pending', progress = 0.0 WHERE status IN ('downloading', 'translating', 'pending')")
    conn.execute("UPDATE series SET status = 'idle' WHERE status IN ('downloading', 'translating')")
    conn.commit()
    conn.close()
except Exception as e:
    logger.error(f"Error resetting stuck tasks: {e}")


app = FastAPI(title="Webtoon Translator API", version="1.0.0")

security = HTTPBearer()

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    user = verify_session_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Session expirée ou invalide.")
    return user

# Configuration CORS pour autoriser l'accès depuis n'importe quel appareil du réseau local (Wi-Fi)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Servir les images des scans de manière statique
# Les scans sont stockés dans data/scans/
app.mount("/scans", StaticFiles(directory=str(SCANS_DIR)), name="scans")

# Modèles Pydantic pour la validation des requêtes

class UserAuthRequest(BaseModel):
    username: str
    password: str

class SeriesAddRequest(BaseModel):
    url: str
    target_lang: str = "fr"

class ChapterAddRequest(BaseModel):
    url: str

class ProgressRequest(BaseModel):
    series_id: int
    chapter_id: int
    scroll_y: int

class CollectionCreateRequest(BaseModel):
    name: str

class CollectionSeriesRequest(BaseModel):
    series_id: int

class ReadingModeUpdateRequest(BaseModel):
    reading_mode: str

class ReadingDirectionUpdateRequest(BaseModel):
    reading_direction: str

class FontFamilyUpdateRequest(BaseModel):
    font_family: str

class PageRegionsUpdateRequest(BaseModel):
    text_regions: list

# --- ENDPOINTS API ---

@app.get("/api/status")
def get_status():
    return {"status": "ok", "message": "Serveur Webtoon Translator en ligne."}

@app.post("/api/auth/register")
def api_register(req: UserAuthRequest):
    if len(req.username.strip()) < 3 or len(req.password.strip()) < 4:
        raise HTTPException(status_code=400, detail="Nom d'utilisateur ou mot de passe trop court.")
    user_id = create_user(req.username, req.password)
    if not user_id:
        raise HTTPException(status_code=400, detail="Nom d'utilisateur déjà pris.")
    token = create_session_token(user_id)
    return {"success": True, "token": token, "username": req.username.strip()}

@app.post("/api/auth/login")
def api_login(req: UserAuthRequest):
    user = authenticate_user(req.username, req.password)
    if not user:
        raise HTTPException(status_code=400, detail="Identifiants incorrects.")
    token = create_session_token(user["id"])
    return {"success": True, "token": token, "username": user["username"]}

@app.post("/api/auth/logout")
def api_logout(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    delete_session_token(token)
    return {"success": True, "message": "Déconnecté avec succès."}

@app.get("/api/auth/me")
def api_me(current_user: dict = Depends(get_current_user)):
    return {"success": True, "user": current_user}

@app.get("/api/series")
def api_list_series(current_user: dict = Depends(get_current_user)):
    series_list = list_user_series(current_user["id"])
    # Pour chaque série, ajouter la progression de lecture globale
    for s in series_list:
        progress = get_user_reading_progress(current_user["id"], s["id"])
        s["reading_progress"] = progress
    return series_list

@app.post("/api/series/add")
def api_add_series(req: SeriesAddRequest, background_tasks: BackgroundTasks, current_user: dict = Depends(get_current_user)):
    logger.info(f"Adding series from URL: {req.url} for user: {current_user['username']}")
    try:
        # Extraire les chapitres (scrapes la page)
        series_info = extract_chapters_from_url(req.url)
        
        # Enregistrer la série en base de données
        reading_mode = series_info.get("reading_mode", "vertical")
        series_id = add_series(
            title=series_info["title"],
            url=series_info.get("url", req.url),
            cover_url=series_info["cover_url"],
            target_lang=req.target_lang,
            reading_mode=reading_mode
        )
        
        if not series_id:
            raise HTTPException(status_code=500, detail="Impossible d'ajouter la série en base de données.")
            
        # Associer la série à la bibliothèque de l'utilisateur
        add_series_to_user_library(current_user["id"], series_id)
            
        # Enregistrer les chapitres en base de données
        chapters_added = []
        for idx, ch in enumerate(series_info["chapters"], start=1):
            ch_id = add_chapter(
                series_id=series_id,
                title=ch["title"],
                url=ch["url"],
                idx=idx
            )
            chapters_added.append({
                "id": ch_id,
                "title": ch["title"],
                "url": ch["url"],
                "idx": idx,
                "status": "pending"
            })
            
        return {
            "success": True,
            "series": {
                "id": series_id,
                "title": series_info["title"],
                "cover_url": series_info["cover_url"],
                "url": req.url
            },
            "chapters": chapters_added
        }
    except Exception as e:
        logger.error(f"Error adding series: {e}")
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/series/{series_id}/add-chapter")
def api_add_chapter_to_series(series_id: int, req: ChapterAddRequest, current_user: dict = Depends(get_current_user)):
    logger.info(f"Adding chapter from URL: {req.url} to series ID: {series_id} for user: {current_user['username']}")
    try:
        series = get_series(series_id)
        if not series:
            raise HTTPException(status_code=404, detail="Série non trouvée.")
            
        series_info = extract_chapters_from_url(req.url)
        if not series_info.get("chapters"):
            raise Exception("Aucun chapitre trouvé dans l'URL fournie.")
            
        conn = get_db_connection()
        row = conn.execute("SELECT MAX(idx) as max_idx FROM chapters WHERE series_id = ?", (series_id,)).fetchone()
        max_idx = row["max_idx"] if row and row["max_idx"] is not None else 0
        conn.close()
        
        chapters_added = []
        for i, ch in enumerate(series_info["chapters"]):
            new_idx = max_idx + 1 + i
            ch_id = add_chapter(
                series_id=series_id,
                title=ch["title"],
                url=ch["url"],
                idx=new_idx
            )
            chapters_added.append({
                "id": ch_id,
                "title": ch["title"],
                "url": ch["url"],
                "idx": new_idx,
                "status": "pending"
            })
            
        return {
            "success": True,
            "chapters": chapters_added
        }
    except Exception as e:
        logger.error(f"Error adding chapter: {e}")
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/series/{series_id}")
def api_get_series_details(series_id: int, current_user: dict = Depends(get_current_user)):
    series = get_series(series_id)
    if not series:
        raise HTTPException(status_code=404, detail="Série non trouvée.")
        
    # S'assurer que la série est dans la bibliothèque de l'utilisateur
    add_series_to_user_library(current_user["id"], series_id)
        
    chapters = list_chapters(series_id)
    progress = get_user_reading_progress(current_user["id"], series_id)
    
    return {
        "series": series,
        "chapters": chapters,
        "reading_progress": progress
    }

@app.post("/api/chapters/{chapter_id}/download")
def api_download_chapter(chapter_id: int, background_tasks: BackgroundTasks, current_user: dict = Depends(get_current_user)):
    chapter = get_chapter(chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapitre non trouvé.")
        
    if chapter["status"] in ["downloading", "translating"]:
        return {"success": True, "message": "Le traitement est déjà en cours en arrière-plan."}
        
    # Ajouter à la file d'attente asynchrone de FastAPI
    background_tasks.add_task(download_and_translate_chapter_task, chapter_id)
    
    # Mettre immédiatement à jour le statut en base de données pour retour UI immédiat
    update_chapter_status(chapter_id, "pending", 0.0)
    
    return {"success": True, "message": "Téléchargement et traduction lancés en arrière-plan."}

@app.post("/api/series/{series_id}/download-all")
def api_download_all_chapters(series_id: int, background_tasks: BackgroundTasks, current_user: dict = Depends(get_current_user)):
    series = get_series(series_id)
    if not series:
        raise HTTPException(status_code=404, detail="Série non trouvée.")
        
    chapters = list_chapters(series_id)
    queued_count = 0
    
    for ch in chapters:
        # Ne relancer que si le chapitre n'est pas déjà complété ou en cours
        if ch["status"] not in ["completed", "downloading", "translating"]:
            background_tasks.add_task(download_and_translate_chapter_task, ch["id"])
            update_chapter_status(ch["id"], "pending", 0.0)
            queued_count += 1
            
    return {"success": True, "message": f"{queued_count} chapitres ajoutés à la file d'attente d'arrière-plan."}

@app.get("/api/chapters/{chapter_id}/pages")
def api_get_chapter_pages(chapter_id: int, current_user: dict = Depends(get_current_user)):
    chapter = get_chapter(chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapitre non trouvé.")
        
    pages = get_pages(chapter_id)
    
    # Formater les chemins pour qu'ils soient accessibles via les URLs statiques
    formatted_pages = []
    for p in pages:
        original_url = None
        translated_url = None
        
        # Les chemins locaux sont de la forme data/scans/...
        # On les convertit en URL statique /scans/...
        if p["original_path"]:
            rel_path = Path(p["original_path"]).relative_to(SCANS_DIR).as_posix()
            original_url = f"/scans/{rel_path}"
            
        if p["translated_path"]:
            rel_path = Path(p["translated_path"]).relative_to(SCANS_DIR).as_posix()
            translated_url = f"/scans/{rel_path}"
            
        formatted_pages.append({
            "id": p["id"],
            "idx": p["idx"],
            "original_url": original_url,
            "translated_url": translated_url,
            "status": p["status"],
            "text_regions": p["text_regions"]
        })
        
    return {
        "chapter": chapter,
        "pages": formatted_pages
    }

@app.post("/api/reading-progress")
def api_save_reading_progress(req: ProgressRequest, current_user: dict = Depends(get_current_user)):
    save_user_reading_progress(current_user["id"], req.series_id, req.chapter_id, req.scroll_y)
    return {"success": True, "message": "Progression de lecture sauvegardée."}

@app.get("/api/reading-progress/{series_id}")
def api_get_reading_progress(series_id: int, current_user: dict = Depends(get_current_user)):
    progress = get_user_reading_progress(current_user["id"], series_id)
    if not progress:
        return {"success": False, "message": "Aucune progression enregistrée."}
    return progress

import shutil

@app.delete("/api/chapters/{chapter_id}")
def api_delete_chapter(chapter_id: int, current_user: dict = Depends(get_current_user)):
    chapter = get_chapter(chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapitre non trouvé.")
    
    # Suppression physique du dossier du chapitre sur le disque
    series_id = chapter["series_id"]
    chapter_idx = chapter["idx"]
    chapter_dir = SCANS_DIR / f"series_{series_id}" / f"chapter_{chapter_idx}"
    if chapter_dir.exists():
        try:
            shutil.rmtree(chapter_dir)
            logger.info(f"Chapter directory {chapter_dir} deleted successfully.")
        except Exception as e:
            logger.error(f"Failed to delete chapter directory: {e}")
            
    # Suppression en base de données
    delete_chapter_db(chapter_id)
    return {"success": True, "message": "Chapitre supprimé avec succès."}

def check_collection_owner(collection_id: int, user_id: int):
    conn = get_db_connection()
    row = conn.execute("SELECT id FROM collections WHERE id = ? AND user_id = ?", (collection_id, user_id)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=403, detail="Vous n'avez pas accès à cette collection.")

@app.get("/api/collections")
def api_get_collections(current_user: dict = Depends(get_current_user)):
    return list_collections(current_user["id"])

@app.post("/api/collections")
def api_create_collection(req: CollectionCreateRequest, current_user: dict = Depends(get_current_user)):
    col_id = create_collection(current_user["id"], req.name)
    if col_id is None:
        raise HTTPException(status_code=400, detail="Une collection portant ce nom existe déjà.")
    return {"success": True, "id": col_id, "name": req.name.strip()}

@app.delete("/api/collections/{collection_id}")
def api_delete_collection(collection_id: int, current_user: dict = Depends(get_current_user)):
    check_collection_owner(collection_id, current_user["id"])
    delete_collection(current_user["id"], collection_id)
    return {"success": True}

@app.post("/api/collections/{collection_id}/series")
def api_add_series_to_collection(collection_id: int, req: CollectionSeriesRequest, current_user: dict = Depends(get_current_user)):
    check_collection_owner(collection_id, current_user["id"])
    add_series_to_collection(collection_id, req.series_id)
    return {"success": True}

@app.delete("/api/collections/{collection_id}/series/{series_id}")
def api_remove_series_from_collection(collection_id: int, series_id: int, current_user: dict = Depends(get_current_user)):
    check_collection_owner(collection_id, current_user["id"])
    remove_series_from_collection(collection_id, series_id)
    return {"success": True}

@app.get("/api/series/{series_id}/collections")
def api_get_series_collections(series_id: int, current_user: dict = Depends(get_current_user)):
    collection_ids = get_series_collections(series_id)
    user_cols = list_collections(current_user["id"])
    user_col_ids = {c["id"] for c in user_cols}
    filtered_ids = [cid for cid in collection_ids if cid in user_col_ids]
    return {"success": True, "collection_ids": filtered_ids}

@app.delete("/api/series/{series_id}")
def api_delete_series(series_id: int, current_user: dict = Depends(get_current_user)):
    # Remove from library (and purge if orphaned)
    is_purged = remove_series_from_user_library(current_user["id"], series_id)
    
    if is_purged:
        # Delete folder on disk
        series_dir = SCANS_DIR / f"series_{series_id}"
        if series_dir.exists():
            try:
                shutil.rmtree(series_dir)
                logger.info(f"Series directory {series_dir} deleted successfully.")
            except Exception as e:
                logger.error(f"Failed to delete series directory: {e}")
                
    return {"success": True, "purged": is_purged}

@app.put("/api/series/{series_id}/reading-mode")
def api_update_series_reading_mode(series_id: int, req: ReadingModeUpdateRequest, current_user: dict = Depends(get_current_user)):
    update_series_reading_mode(series_id, req.reading_mode)
    return {"success": True}

@app.put("/api/series/{series_id}/reading-direction")
def api_update_series_reading_direction(series_id: int, req: ReadingDirectionUpdateRequest, current_user: dict = Depends(get_current_user)):
    update_series_reading_direction(series_id, req.reading_direction)
    return {"success": True}

@app.put("/api/series/{series_id}/font-family")
def api_update_series_font_family(series_id: int, req: FontFamilyUpdateRequest, current_user: dict = Depends(get_current_user)):
    update_series_font_family(series_id, req.font_family)
    return {"success": True}

@app.get("/api/pages/{page_id}/regions")
def api_get_page_regions(page_id: int, current_user: dict = Depends(get_current_user)):
    page = get_page(page_id)
    if not page:
        raise HTTPException(status_code=404, detail="Page non trouvée.")
    return {"success": True, "text_regions": page.get("text_regions") or []}

@app.put("/api/pages/{page_id}/regions")
def api_update_page_regions(page_id: int, req: PageRegionsUpdateRequest, current_user: dict = Depends(get_current_user)):
    page = get_page(page_id)
    if not page:
        raise HTTPException(status_code=404, detail="Page non trouvée.")
        
    chapter = get_chapter(page["chapter_id"])
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapitre non trouvé.")
        
    series = get_series(chapter["series_id"])
    if not series:
        raise HTTPException(status_code=404, detail="Série non trouvée.")
        
    # Mettre à jour les régions de texte en base de données
    update_page_regions(page_id, req.text_regions)
    
    # Lancer le re-typesetting
    original_path = page["original_path"]
    translated_path = page["translated_path"]
    font_family = series.get("font_family", "comic")
    
    if original_path and translated_path:
        success = retypeset_page_text(original_path, req.text_regions, translated_path, font_family)
        if not success:
            raise HTTPException(status_code=500, detail="Échec du rendu de la page.")
            
    return {"success": True}

# Monter le dossier frontend sur la racine '/' pour tout servir sur le même port
from backend.config import BUNDLE_DIR
frontend_dir = BUNDLE_DIR / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")

