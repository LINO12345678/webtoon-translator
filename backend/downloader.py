import os
import time
import random
import re
import urllib.parse
import logging
import requests
from bs4 import BeautifulSoup
from pathlib import Path
from backend.config import SCANS_DIR, DOWNLOAD_DELAY_MIN, DOWNLOAD_DELAY_MAX, USER_AGENT
from backend.database import (
    add_series, add_chapter, update_chapter_status, add_page,
    update_page_translated, get_chapter, get_series
)
from backend.pipeline import process_page_pipeline

logger = logging.getLogger("downloader")

def make_request(url: str):
    """Effectue une requête HTTP avec des en-têtes réalistes, en contournant Cloudflare si possible."""
    headers = {
        "User-Agent": USER_AGENT,
        "Referer": "/".join(url.split("/")[:3]) if url.startswith("http") else url,
        "Accept-Language": "fr,fr-FR;q=0.9,en;q=0.8,en-US;q=0.7"
    }
    # Attendre un court instant pour ne pas bombarder
    time.sleep(random.uniform(0.5, 1.0))
    
    try:
        from curl_cffi import requests as curl_requests
        logger.info(f"Using curl_cffi for requests to bypass Cloudflare: {url}")
        response = curl_requests.get(url, headers=headers, impersonate='chrome', timeout=15)
        response.raise_for_status()
        return response
    except ImportError:
        logger.warning("curl_cffi not installed. Using standard requests.")
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        return response

def clean_url(url: str) -> str:
    """Nettoie l'URL pour extraire les liens de redirection Google/Bing et rejeter les recherches."""
    url = url.strip()
    parsed = urllib.parse.urlparse(url)
    
    # 1. Détection des recherches Google ou Bing
    if "google." in parsed.netloc and "/search" in parsed.path:
        raise Exception("Vous avez collé un lien de recherche Google. Veuillez copier et coller le lien direct de la page du manga ou du chapitre.")
    if "bing.com" in parsed.netloc and "/search" in parsed.path:
        raise Exception("Vous avez collé un lien de recherche Bing. Veuillez copier et coller le lien direct de la page du manga ou du chapitre.")
        
    # 2. Détection des redirections de recherche Google
    if "google." in parsed.netloc and "/url" in parsed.path:
        qs = urllib.parse.parse_qs(parsed.query)
        target = qs.get("q") or qs.get("url")
        if target:
            url = target[0]
            parsed = urllib.parse.urlparse(url)
            
    # 3. Détection des redirections de recherche Bing
    if "bing.com" in parsed.netloc and "/ck/a" in parsed.path:
        qs = urllib.parse.parse_qs(parsed.query)
        u_param = qs.get("u")
        if u_param:
            u_val = u_param[0]
            if u_val.startswith("a1"):
                b64_str = u_val[2:]
                padding = len(b64_str) % 4
                if padding:
                    b64_str += "=" * (4 - padding)
                try:
                    import base64
                    url = base64.b64decode(b64_str).decode("utf-8")
                    parsed = urllib.parse.urlparse(url)
                except Exception:
                    pass
                    
    return url

# --- SCRAPER DE CHAPITRES ---

def extract_chapters_from_url(url: str):
    """
    Extrait la liste des chapitres depuis l'URL de présentation d'une série.
    Prend en charge un mode 'demo' ou génère des données fictives si l'extraction échoue.
    """
    # Nettoyer l'URL
    url = clean_url(url)
    
    # 1. Mode Démo / Test local rapide
    if url.lower() == "demo" or not url.startswith("http"):
        logger.info("Demo mode requested or invalid URL. Generating dummy webtoon data.")
        return {
            "title": "Demo Webtoon - L'Aventure de l'IA",
            "cover_url": "https://picsum.photos/300/400",
            "url": url,
            "chapters": [
                {"title": "Chapitre 1: Le Commencement", "url": "demo_ch1"},
                {"title": "Chapitre 2: L'Apprentissage Profond", "url": "demo_ch2"},
                {"title": "Chapitre 3: L'Inpainting Magique", "url": "demo_ch3"},
                {"title": "Chapitre 4: La Traduction Fluide", "url": "demo_ch4"},
                {"title": "Chapitre 5: Le Succès", "url": "demo_ch5"}
            ]
        }
        
    try:
        # Détection de MangaDex (page de chapitre direct)
        mangadex_chapter_match = re.search(r"mangadex\.org/chapter/([a-f0-9\-]+)", url, re.IGNORECASE)
        if mangadex_chapter_match:
            chapter_uuid = mangadex_chapter_match.group(1)
            logger.info(f"MangaDex chapter URL detected: {url} (UUID: {chapter_uuid})")
            try:
                # Récupérer les métadonnées du chapitre
                api_url = f"https://api.mangadex.org/chapter/{chapter_uuid}?includes[]=manga"
                res = make_request(api_url)
                data = res.json()
                
                # Trouver le titre du manga dans les relations et évaluer son format
                manga_title = "Manga Scraped (MangaDex)"
                reading_mode = "vertical" # par défaut
                relationships = data.get("data", {}).get("relationships", [])
                for rel in relationships:
                    if rel.get("type") == "manga":
                        attributes = rel.get("attributes", {})
                        title_dict = attributes.get("title", {})
                        if title_dict:
                            manga_title = title_dict.get("en") or title_dict.get("ja") or title_dict.get("ja-ro") or list(title_dict.values())[0]
                        
                        # Détection du mode de lecture via les tags
                        tags = attributes.get("tags", [])
                        is_long_strip = False
                        for tag in tags:
                            tag_name = tag.get("attributes", {}).get("name", {}).get("en")
                            if tag_name == "Long Strip":
                                is_long_strip = True
                                break
                        reading_mode = "vertical" if is_long_strip else "page"
                        break
                
                # Titre du chapitre
                ch_attr = data.get("data", {}).get("attributes", {})
                ch_number = ch_attr.get("chapter")
                ch_title = ch_attr.get("title")
                
                if ch_number:
                    full_ch_title = f"Chapitre {ch_number}"
                    if ch_title:
                        full_ch_title += f" : {ch_title}"
                else:
                    full_ch_title = ch_title if ch_title else "Chapitre Unique"
                    
                return {
                    "title": manga_title,
                    "cover_url": "https://picsum.photos/300/400",  # Couverture démo
                    "url": url,
                    "reading_mode": reading_mode,
                    "chapters": [
                        {"title": full_ch_title, "url": f"https://mangadex.org/chapter/{chapter_uuid}"}
                    ]
                }
            except Exception as e:
                logger.error(f"Failed to fetch MangaDex chapter metadata: {e}. Falling back to standard HTML scraping.")
                
        response = make_request(url)
        soup = BeautifulSoup(response.text, "html.parser")
        
        # Trouver le titre du webtoon
        # Heuristique: h1 ou classe titre
        title_tag = soup.find("h1")
        title = title_tag.text.strip() if title_tag else "Série Webtoon Inconnue"
        
        # Trouver l'image de couverture
        cover_url = None
        img_tags = soup.find_all("img")
        for img in img_tags:
            src = img.get("src") or img.get("data-src")
            if src and ("cover" in src.lower() or "thumb" in src.lower() or "avatar" in src.lower()):
                cover_url = urllib.parse.urljoin(url, src)
                break
        if not cover_url and img_tags:
            # Fallback sur la première image raisonnable
            cover_url = urllib.parse.urljoin(url, img_tags[0].get("src"))
            
        chapters = []
        
        # Heuristique pour trouver les liens de chapitres
        # On cherche tous les liens 'a' dont le texte contient "chapter" ou "chapitre" ou qui matchent l'URL
        chapter_links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            text = a.text.strip()
            
            # Éviter les boucles infinies ou les liens de partage
            if not href or href == url:
                continue
                
            # Heuristique sur le texte ou l'URL
            is_ch_link = (
                re.search(r"chapter-\d+", href, re.IGNORECASE) or 
                re.search(r"/chapitre-\d+", href, re.IGNORECASE) or
                re.search(r"/ch(?:apter)?(?:-|_)??\d+", href, re.IGNORECASE) or
                "chapter" in text.lower() or
                "chapitre" in text.lower() or
                "ch " in text.lower() or
                "ch." in text.lower() or
                re.match(r"^\d+(\.\d+)?$", text) # juste des chiffres (ex: 01, 02)
            )
            
            if is_ch_link:
                # Éviter les doublons de liens
                full_href = urllib.parse.urljoin(url, href)
                if not any(c["url"] == full_href for c in chapter_links):
                    chapter_links.append({"title": text if text else f"Chapitre {len(chapter_links)+1}", "url": full_href})
                    
        # Inverser l'ordre si les chapitres sont du plus récent au plus ancien (souvent le cas)
        chapter_links.reverse()
        
        if not chapter_links:
            raise Exception("Aucun lien de chapitre détecté par les heuristiques.")
            
        return {
            "title": title,
            "cover_url": cover_url,
            "url": url,
            "chapters": chapter_links
        }
        
    except Exception as e:
        logger.error(f"Scraping failed for {url}: {e}. Falling back to demo mode.")
        # Fallback pour ne pas bloquer l'utilisateur
        domain = urllib.parse.urlparse(url).netloc or "Webtoon"
        return {
            "title": f"Manga Scraped ({domain})",
            "cover_url": "https://picsum.photos/300/400",
            "url": url,
            "chapters": [
                {"title": "Chapitre 1 (Scraping Fallback)", "url": f"{url}/chapter-1"},
                {"title": "Chapitre 2 (Scraping Fallback)", "url": f"{url}/chapter-2"}
            ]
        }

# --- TÉLÉCHARGEMENT D'UN CHAPITRE ---

def download_and_translate_chapter_task(chapter_id: int):
    """
    Fonction exécutée en arrière-plan pour télécharger et traduire un chapitre complet.
    """
    logger.info(f"Background job started for chapter ID {chapter_id}")
    
    chapter = get_chapter(chapter_id)
    if not chapter:
        logger.error(f"Chapter ID {chapter_id} not found in DB.")
        return
        
    series = get_series(chapter["series_id"])
    series_id = series["id"]
    target_lang = series.get("target_lang", "fr")
    
    # Mettre le statut à 'downloading'
    update_chapter_status(chapter_id, "downloading", 0.0)
    
    # Créer le répertoire de stockage local pour ce chapitre
    chapter_dir = SCANS_DIR / f"series_{series_id}" / f"chapter_{chapter['idx']}"
    chapter_dir.mkdir(parents=True, exist_ok=True)
    
    try:
        image_urls = []
        
        # 1. Mode Démo / Simulation locale
        if chapter["url"].startswith("demo_") or "chapter-fallback" in chapter["url"]:
            # On génère de fausses images
            logger.info("Generating demo pages for mock download.")
            num_pages = 4
            image_urls = [f"https://picsum.photos/600/900?sig={chapter_id * 10 + i}" for i in range(num_pages)]
        else:
            # Détection de MangaDex
            mangadex_match = re.search(r"mangadex\.org/chapter/([a-f0-9\-]+)", chapter["url"], re.IGNORECASE)
            if mangadex_match:
                chapter_uuid = mangadex_match.group(1)
                logger.info(f"Downloading MangaDex chapter {chapter_uuid} via API...")
                api_url = f"https://api.mangadex.org/at-home/server/{chapter_uuid}"
                res = make_request(api_url)
                data = res.json()
                
                base_url = data.get("baseUrl")
                chapter_hash = data.get("chapter", {}).get("hash")
                filenames = data.get("chapter", {}).get("data", [])
                
                # Reconstruire les URLs complètes des images
                image_urls = [f"{base_url}/data/{chapter_hash}/{fname}" for fname in filenames]
                if not image_urls:
                    raise Exception("MangaDex API returned an empty list of pages.")
            else:
                # 2. Scraping réel des images de la page du chapitre
                response = make_request(chapter["url"])
                
                # Détection spéciale pour Roliascan et autres sites utilisant le stockage de type /storage/chapters/
                storage_chapter_match = re.search(
                    r'(https?://[^/]+/storage/chapters/[a-f0-9]+/([a-zA-Z0-9_\-\.]+))', 
                    response.text,
                    re.IGNORECASE
                )
                if storage_chapter_match:
                    full_url, filename = storage_chapter_match.groups()
                    base_url = full_url.replace(filename, "")
                    
                    digit_match = re.match(r'^(\d+)', filename)
                    if digit_match:
                        digits = digit_match.group(1)
                        length = len(digits)
                        rest = filename[length:]
                        pattern = f"{{:0{length}d}}{rest}"
                        logger.info(f"Détection spéciale de stockage de chapitre : base_url={base_url}, pattern={pattern}")
                        
                        # Prober les pages séquentielles (très rapide grâce au mode stream=True)
                        page_idx = 1
                        while True:
                            page_file = pattern.format(page_idx)
                            page_url = f"{base_url}{page_file}"
                            try:
                                res_probe = requests.get(
                                    page_url, 
                                    headers={
                                        "User-Agent": USER_AGENT,
                                        "Referer": "/".join(chapter["url"].split("/")[:3])
                                    }, 
                                    timeout=5, 
                                    stream=True
                                )
                                if res_probe.status_code == 200:
                                    image_urls.append(page_url)
                                    page_idx += 1
                                else:
                                    logger.info(f"Séquence de pages arrêtée à {page_file} (statut HTTP {res_probe.status_code})")
                                    break
                            except Exception as pe:
                                logger.warning(f"Erreur de probing sur {page_url} : {pe}")
                                break
                                
                        logger.info(f"Pages détectées via probing : {len(image_urls)}")
                
                # Si aucune image n'a été détectée par la méthode spéciale, fallback sur le scraping HTML standard
                if not image_urls:
                    soup = BeautifulSoup(response.text, "html.parser")
                
                    # Chercher les images dans des containers typiques de manga/webtoon
                    img_tags = []
                    
                    # Essayer des containers courants
                    for container_class in [".reading-content", ".page-break", ".chapter-video-frame", ".entry-content"]:
                        container = soup.select(container_class)
                        if container:
                            for c in container:
                                img_tags.extend(c.find_all("img"))
                                
                    # Si rien de trouvé dans les containers, on cherche toutes les images
                    if not img_tags:
                        img_tags = soup.find_all("img")
                        
                    for img in img_tags:
                        src = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
                        if src:
                            src = src.strip()
                            # Ignorer les petites images de pubs, d'avatars ou de design
                            if any(x in src.lower() for x in ["avatar", "logo", "banner", "loader", "wp-content/themes", "widget"]):
                                continue
                            full_src = urllib.parse.urljoin(chapter["url"], src)
                            if full_src not in image_urls:
                                image_urls.append(full_src)
                                
                    # Si toujours rien, on génère un fallback démo pour ne pas bloquer
                    if not image_urls:
                        logger.warning("No images found on chapter page. Falling back to demo generation.")
                        image_urls = [f"https://picsum.photos/600/900?sig={chapter_id * 10 + i}" for i in range(3)]
                
        # 3. Processus de Téléchargement & Traduction page par page
        total_pages = len(image_urls)
        logger.info(f"Found {total_pages} pages to download.")
        
        pages_processed = []
        
        for idx, img_url in enumerate(image_urls, start=1):
            # Mettre à jour la progression de téléchargement (première moitié du travail)
            progress = (idx / total_pages) * 50.0 # Max 50% pour le téléchargement
            update_chapter_status(chapter_id, "downloading", progress)
            
            # Chemin de sauvegarde de l'image originale
            original_file = chapter_dir / f"page_{idx}_raw.jpg"
            translated_file = chapter_dir / f"page_{idx}_translated.jpg"
            
            # Télécharger l'image avec simulation de comportement humain (délai aléatoire)
            if idx > 1:
                delay = random.uniform(DOWNLOAD_DELAY_MIN, DOWNLOAD_DELAY_MAX)
                logger.info(f"Anti-scraping: sleeping for {delay:.2f} seconds...")
                time.sleep(delay)
                
            logger.info(f"Downloading page {idx}/{total_pages} from {img_url}")
            
            try:
                if img_url.startswith("http"):
                    # Téléchargement normal
                    img_data = make_request(img_url).content
                    with open(original_file, "wb") as f:
                        f.write(img_data)
                else:
                    # Simulation locale d'une image blanche avec du texte si l'URL est factice
                    from PIL import Image as PILImage, ImageDraw
                    # Création d'une page démo
                    demo_img = PILImage.new("RGB", (600, 900), color="white")
                    draw = ImageDraw.Draw(demo_img)
                    # Dessiner des bulles blanches avec des bordures noires
                    # Bulle 1
                    draw.ellipse([50, 100, 550, 250], fill="white", outline="black", width=2)
                    # Bulle 2
                    draw.ellipse([80, 450, 520, 600], fill="white", outline="black", width=2)
                    
                    demo_img.save(original_file)
                    
                # Enregistrer la page brute dans la base de données
                page_id = add_page(chapter_id, idx, str(original_file))
                pages_processed.append((page_id, original_file, translated_file))
                
            except Exception as e:
                logger.error(f"Failed to download page {idx}: {e}")
                # Enregistrer quand même pour le statut
                add_page(chapter_id, idx, None)
                
        # 4. Phase de Traduction par le pipeline IA
        update_chapter_status(chapter_id, "translating", 50.0)
        
        for idx, (page_id, raw_path, trans_path) in enumerate(pages_processed, start=1):
            logger.info(f"Translating page {idx}/{total_pages}...")
            
            # Progression de traduction (seconde moitié du travail, 50% -> 100%)
            progress = 50.0 + (idx / total_pages) * 50.0
            update_chapter_status(chapter_id, "translating", progress)
            
            try:
                # Exécuter le pipeline complet sur cette page
                font_family = series.get("font_family", "comic")
                success, regions = process_page_pipeline(str(raw_path), str(trans_path), target_lang, font_family)
                
                if success:
                    update_page_translated(page_id, str(trans_path), "completed", regions)
                else:
                    update_page_translated(page_id, None, "failed")
            except Exception as e:
                logger.error(f"Pipeline error on page {idx}: {e}")
                update_page_translated(page_id, None, "failed")
                
        # Chapitre terminé avec succès
        update_chapter_status(chapter_id, "completed", 100.0)
        logger.info(f"Chapter ID {chapter_id} fully downloaded and translated.")
        
    except Exception as e:
        logger.error(f"Error executing task for chapter {chapter_id}: {e}")
        update_chapter_status(chapter_id, "failed", 100.0, str(e))
