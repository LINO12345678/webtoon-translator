import os
import json
import logging
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import numpy as np

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("translation_pipeline")

# EasyOCR and OpenCV imports with safe fallback for startup / dry-run
try:
    import cv2
except Exception as e:
    cv2 = None
    logger.warning(f"OpenCV (cv2) not found or failed to load: {e}. Inpainting will be mocked.")

try:
    import easyocr
except Exception as e:
    easyocr = None
    logger.warning(f"EasyOCR not found or failed to load: {e}. OCR will be mocked.")


from backend.config import GEMINI_API_KEY, OPENAI_API_KEY, DEEPL_API_KEY

# Initialisation globale de l'OCR (Lazy initialization)
_reader = None

def get_ocr_reader():
    global _reader
    if _reader is None:
        if easyocr is not None:
            logger.info("Initializing EasyOCR reader for ['en']...")
            # On charge l'anglais par défaut, on peut ajouter 'ko' ou 'ja' si nécessaire
            _reader = easyocr.Reader(['en'], gpu=False)
        else:
            logger.warning("EasyOCR is not installed. Using mock OCR.")
    return _reader

# --- ÉTAPE 1: DÉTECTION & OCR FILTRÉ ---

def merge_close_regions(regions: list, max_dist_y: int = 40) -> list:
    """
    Regroupe les régions de texte qui sont proches verticalement ou se chevauchent
    pour former de plus grands blocs de paragraphe. Cela améliore l'inpainting
    et permet une traduction contextuelle de phrases entières.
    """
    if not regions:
        return []
        
    # Trier par ymin en premier
    sorted_regions = sorted(regions, key=lambda r: r["box"][1])
    
    merged = []
    used = set()
    
    for i, r1 in enumerate(sorted_regions):
        if i in used:
            continue
            
        current_group = [r1]
        used.add(i)
        
        # Chercher d'autres boîtes proches
        for j, r2 in enumerate(sorted_regions):
            if j in used:
                continue
                
            box2 = r2["box"]
            
            # Récupérer les dimensions du groupe actuel
            group_ymax = max(g["box"][3] for g in current_group)
            group_xmin = min(g["box"][0] for g in current_group)
            group_xmax = max(g["box"][2] for g in current_group)
            
            # Distance verticale (peut être négative si les boîtes se chevauchent)
            dist_y = box2[1] - group_ymax
            
            # Alignement horizontal (chevauchement horizontal important)
            overlap_x = min(group_xmax, box2[2]) - max(group_xmin, box2[0])
            min_width = min(group_xmax - group_xmin, box2[2] - box2[0])
            
            # Conditions de fusion :
            # - La distance verticale est inférieure à max_dist_y (y compris si négatif = chevauchement)
            # - Il y a un alignement horizontal minimal
            if dist_y <= max_dist_y and (overlap_x > 0.2 * min_width or overlap_x > -30):
                current_group.append(r2)
                used.add(j)
                
        # Fusionner le groupe en une seule région
        g_xmin = min(g["box"][0] for g in current_group)
        g_ymin = min(g["box"][1] for g in current_group)
        g_xmax = max(g["box"][2] for g in current_group)
        g_ymax = max(g["box"][3] for g in current_group)
        
        # Concaténer le texte dans l'ordre vertical
        sorted_group = sorted(current_group, key=lambda g: g["box"][1])
        combined_text = " ".join(g["text"] for g in sorted_group)
        
        # in_bubble est True si la majorité du groupe est dans une bulle
        in_bubble = sum(1 for g in current_group if g["in_bubble"]) >= len(current_group) / 2
        
        merged.append({
            "id": r1["id"],
            "text": combined_text,
            "box": [g_xmin, g_ymin, g_xmax, g_ymax],
            "confidence": sum(g["confidence"] for g in current_group) / len(current_group),
            "in_bubble": in_bubble
        })
        
    return merged

# --- ÉTAPE 1: DÉTECTION & OCR FILTRÉ ---

def run_ocr_and_filter(image_path: str):
    """
    Exécute l'OCR et filtre les blocs de texte de manière robuste.
    Puis fusionne les blocs verticaux proches pour de meilleurs paragraphes.
    """
    if cv2 is None or get_ocr_reader() is None:
        return mock_ocr_data(image_path)
        
    img = cv2.imread(image_path)
    if img is None:
        logger.error(f"Cannot read image: {image_path}")
        return []
        
    h, w, _ = img.shape
    reader = get_ocr_reader()
    results = reader.readtext(image_path)
    
    filtered_regions = []
    for i, (bbox, text, prob) in enumerate(results):
        # bbox est de la forme: [[x0, y0], [x1, y1], [x2, y2], [x3, y3]]
        xs = [pt[0] for pt in bbox]
        ys = [pt[1] for pt in bbox]
        xmin, xmax = int(max(0, min(xs))), int(min(w, max(xs)))
        ymin, ymax = int(max(0, min(ys))), int(min(h, max(ys)))
        
        # Ignorer les régions insignifiantes
        if (xmax - xmin) < 8 or (ymax - ymin) < 8:
            continue
            
        roi = img[ymin:ymax, xmin:xmax]
        if roi.size == 0:
            continue
            
        gray_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        
        # Évaluer la couleur du bord pour détecter le fond (bulle ou dessin complexe)
        border_pixels = np.concatenate([
            gray_roi[0, :],      # Haut
            gray_roi[-1, :],     # Bas
            gray_roi[:, 0],      # Gauche
            gray_roi[:, -1]      # Droite
        ])
        border_mean = np.mean(border_pixels) if border_pixels.size > 0 else 255.0
        
        # Une bulle de dialogue a un bord blanc uniforme (moyenne élevée)
        is_bubble = border_mean > 190
        
        # Filtre assoupli pour ne rien rater d'important :
        # - Dans une bulle : confiance > 0.10
        # - Dessin complexe : confiance > 0.25 (évite le bruit)
        area = (xmax - xmin) * (ymax - ymin)
        should_keep = False
        if is_bubble and float(prob) > 0.10 and area > 100:
            should_keep = True
        elif not is_bubble and float(prob) > 0.25 and area > 120:
            should_keep = True
            
        if should_keep:
            filtered_regions.append({
                "id": i,
                "text": text,
                "box": [xmin, ymin, xmax, ymax],
                "confidence": float(prob),
                "in_bubble": bool(is_bubble)
            })
            logger.info(f"Detected text (in_bubble={is_bubble}): '{text}' at [{xmin}, {ymin}, {xmax}, {ymax}]")
        else:
            logger.info(f"Filtered out noise/decor: '{text}' (border_mean={border_mean:.1f}, conf={prob:.2f})")
            
    # Fusionner les lignes proches pour former des paragraphes entiers
    merged_regions = merge_close_regions(filtered_regions)
    logger.info(f"Merged {len(filtered_regions)} boxes into {len(merged_regions)} paragraph blocks.")
    return merged_regions

def mock_ocr_data(image_path: str):
    """Génère des fausses données d'OCR pour tester le pipeline hors-ligne."""
    logger.info("Using mock OCR data.")
    # On retourne quelques bulles fictives adaptées à la taille de l'image
    try:
        with Image.open(image_path) as img:
            w, h = img.size
    except Exception:
        w, h = 800, 1200
        
    return [
        {
            "id": 1,
            "text": "Hello! Welcome to the webtoon translator demo.",
            "box": [int(w*0.1), int(h*0.1), int(w*0.9), int(h*0.2)],
            "confidence": 0.99,
            "in_bubble": True
        },
        {
            "id": 2,
            "text": "This text is translated automatically by AI in the background.",
            "box": [int(w*0.2), int(h*0.45), int(w*0.8), int(h*0.55)],
            "confidence": 0.95,
            "in_bubble": True
        },
        {
            "id": 3,
            "text": "Enjoy your reading experience!",
            "box": [int(w*0.3), int(h*0.8), int(w*0.7), int(h*0.9)],
            "confidence": 0.98,
            "in_bubble": False
        }
    ]

# --- ÉTAPE 2: INPAINTING CHIRURGICAL ---

def run_inpainting(image_path: str, regions: list, output_path: str):
    """
    Efface le texte original sous chaque boîte détectée.
    Pour préserver le décor d'arrière-plan, les dégradés et textures de fond, 
    on segmente précisément les lettres (text strokes) au lieu d'effacer tout le rectangle.
    """
    if cv2 is None:
        # Mock: Copier simplement l'image d'origine vers la sortie
        logger.warning("Mocking inpainting (cv2 missing).")
        try:
            with Image.open(image_path) as img:
                img.save(output_path)
            return True
        except Exception as e:
            logger.error(f"Failed to copy original image: {e}")
            return False
            
    img = cv2.imread(image_path)
    if img is None:
        logger.error(f"Cannot read image: {image_path}")
        return False
        
    h, w, _ = img.shape
    # Créer un masque noir global
    mask = np.zeros((h, w), dtype=np.uint8)
    
    for r in regions:
        xmin, ymin, xmax, ymax = r["box"]
        # Extraire la zone
        roi = img[ymin:ymax, xmin:xmax]
        if roi.size == 0:
            continue
            
        in_bubble = r.get("in_bubble", True)
        if in_bubble:
            # Pour les bulles de dialogue, on remplit simplement avec la couleur médiane du bord.
            # Cela élimine 100% du texte d'origine de manière extrêmement propre sans laisser d'artefacts.
            border_pixels = np.concatenate([
                roi[0, :, :],      # Haut
                roi[-1, :, :],     # Bas
                roi[:, 0, :],      # Gauche
                roi[:, -1, :]      # Droite
            ])
            median_color = np.median(border_pixels, axis=0) if border_pixels.size > 0 else [255, 255, 255]
            color = [int(c) for c in median_color]
            # Dessiner un rectangle plein pour effacer complètement le texte
            cv2.rectangle(img, (xmin, ymin), (xmax, ymax), color, -1)
        else:
            # Hors bulle : inpainting classique basé sur la binarisation
            gray_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            border_pixels_gray = np.concatenate([
                gray_roi[0, :],      # Haut
                gray_roi[-1, :],     # Bas
                gray_roi[:, 0],      # Gauche
                gray_roi[:, -1]      # Droite
            ])
            border_mean = np.mean(border_pixels_gray) if border_pixels_gray.size > 0 else 255.0
            
            if border_mean > 127:
                _, thresh = cv2.threshold(gray_roi, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
            else:
                _, thresh = cv2.threshold(gray_roi, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
            thresh = cv2.dilate(thresh, kernel, iterations=1)
            mask[ymin:ymax, xmin:xmax] = cv2.bitwise_or(mask[ymin:ymax, xmin:xmax], thresh)
        
    # Appliquer l'inpainting OpenCV (Fast Marching / TELEA)
    # inpaintRadius de 3 pour un nettoyage localisé ultra-propre
    inpainted = cv2.inpaint(img, mask, inpaintRadius=3, flags=cv2.INPAINT_TELEA)
    
    # Sauvegarder l'image nettoyée
    cv2.imwrite(output_path, inpainted)
    logger.info(f"Inpainting complete. Clean image saved to {output_path}")
    return True

def preprocess_onomatopoeias(text: str, target_lang: str) -> str:
    """Pré-traduit les onomatopées courantes pour éviter les mauvaises traductions des APIs."""
    if target_lang.lower() != "fr":
        return text
        
    cleaned = text.strip().lower()
    import string
    # Enlever la ponctuation pour la correspondance
    cleaned_no_punc = cleaned.translate(str.maketrans("", "", string.punctuation)).strip()
    
    mapping = {
        "sigh": "*Soupir*",
        "gasp": "Hah!",
        "thud": "BAM",
        "slam": "CLAC",
        "click": "CLIC",
        "tap": "TOC",
        "huh": "Hein ?",
        "heh": "Heh",
        "whoosh": "VROUM",
        "cough": "*Toux*",
        "gulp": "*Gloups*",
        "screech": "CRISS",
        "chuckle": "*Rire*",
        "smirk": "*Sourire*",
        "snicker": "*Ricanement*",
        "wince": "*Grimace*",
        "pant": "*Halètement*",
        "groan": "*Gémissement*",
        "grunt": "*Grogne*",
        "shudder": "*Frisson*",
        "whisper": "*Chuchote*",
        "yawn": "*Baillement*",
        "sneeze": "ATCHOUM",
        "crack": "CRAC",
        "boom": "BOUM",
        "bang": "BANG",
        "crash": "FRACAS",
        "splash": "PLOUF",
        "drip": "PLOP",
        "shiver": "*Frisson*"
    }
    
    if cleaned_no_punc in mapping:
        val = mapping[cleaned_no_punc]
        if text.isupper():
            return val.upper()
        return val
        
    return text

def translate_dialogues(regions: list, target_lang: str = 'fr') -> dict:
    """
    Envoie le dictionnaire complet des bulles détectées à un LLM ou à une API de traduction
    pour obtenir une traduction contextuelle cohérente dans la langue cible.
    """
    if not regions:
        return {}
        
    # Mappage des codes de langue vers les noms de langue en anglais pour le prompt LLM
    lang_map = {
        "fr": "French",
        "en": "English",
        "es": "Spanish",
        "de": "German",
        "it": "Italian",
        "pt": "Portuguese"
    }
    target_lang_name = lang_map.get(target_lang.lower(), "French")
    
    # Séparer les textes pré-traduits (onomatopées) des textes à traduire par API
    translated_dict = {}
    api_input_data = {}
    
    for r in regions:
        orig_text = r["text"]
        preprocessed = preprocess_onomatopoeias(orig_text, target_lang)
        if preprocessed != orig_text:
            translated_dict[r["id"]] = preprocessed
        else:
            api_input_data[r["id"]] = orig_text
            
    # Si tout a été pré-traduit localement
    if not api_input_data:
        return translated_dict

    api_translations = {}
    
    # 1. Option Gemini (Recommandé - natif)
    if GEMINI_API_KEY:
        try:
            import google.generativeai as genai
            genai.configure(api_key=GEMINI_API_KEY)
            
            # Utilisation du modèle flash
            model = genai.GenerativeModel('gemini-1.5-flash')
            
            prompt = f"""You are a professional manga/webtoon translator.
Translate the following dialogue bubbles from English to natural, modern {target_lang_name}.
Ensure the translation fits a webtoon tone. Keep tutoiement/vouvoiement coherent among characters.
CRITICAL: Do NOT translate proper names, character names, or titles (e.g., keep 'Ye Ming', 'Huang', etc. exactly as they are in the source text, do not translate them literally or transliterate them).
ONOMATOPOEIA & SFX: Pay close attention to sound effects and onomatopoeias. Translate them into short, natural comic book equivalents (e.g., 'CLICK' to 'CLIC', 'SIGH' to '*Soupir*', 'GASP' to 'Hah!'). Never translate them into descriptive verbs or sentences (e.g., do NOT translate 'THUD' to 'Il fait un bruit sourd' or 'SIGH' to 'Il soupire').
You MUST output ONLY a valid JSON object mapping the integer IDs to the translated {target_lang_name} text.
Do not wrap your output in ```json ... ``` code blocks. Output raw JSON only.

Input:
{json.dumps(api_input_data, ensure_ascii=False, indent=2)}
"""
            response = model.generate_content(prompt)
            text_response = response.text.strip()
            
            # Nettoyer l'output si le modèle a quand même mis des balises markdown
            if text_response.startswith("```"):
                text_response = text_response.split("\n", 1)[1]
                if text_response.endswith("```"):
                    text_response = text_response.rsplit("\n", 1)[0]
                text_response = text_response.strip()
                
            api_translations = json.loads(text_response)
            logger.info(f"Translation to {target_lang_name} completed via Gemini API.")
        except Exception as e:
            logger.error(f"Gemini translation failed: {e}. Falling back...")
            
    # 2. Option OpenAI (si disponible)
    if not api_translations and OPENAI_API_KEY:
        try:
            import openai
            client = openai.OpenAI(api_key=OPENAI_API_KEY)
            
            prompt = f"""Tu es un traducteur expert de mangas et webtoons.
Traduis les dialogues suivants de l'anglais vers un {target_lang_name} naturel, fluide et adapté au style manga.
Garde la cohérence du ton (vouvoiement/tutoiement) entre les personnages.
CRITICAL : Ne traduis PAS les noms propres, les noms de personnages ou les titres (par exemple, garde 'Ye Ming', 'Huang', etc. exactement tels qu'ils sont dans le texte d'origine, ne les traduis pas littéralement).
ONOMATOPÉES & BRUITS : Fais très attention aux onomatopées et effets sonores. Traduis-les par des équivalents courts et naturels de bande dessinée française (ex: 'CLICK' devient 'CLIC', 'SIGH' devient '*Soupir*', 'GASP' devient 'Hah!'). Ne les traduis jamais par des phrases descriptives ou des verbes conjugués (ex: ne traduis PAS 'THUD' par 'Bruit sourd' et ne traduis PAS 'SIGH' par 'Il soupire').
Renvoie STRICTEMENT un dictionnaire JSON associant chaque ID à sa traduction en {target_lang_name}.
Aucun autre texte, pas de markdown, juste le JSON brut.

{json.dumps(api_input_data, ensure_ascii=False, indent=2)}
"""
            response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3
            )
            text_response = response.choices[0].message.content.strip()
            
            # Nettoyer l'output
            if text_response.startswith("```"):
                text_response = text_response.split("\n", 1)[1]
                if text_response.endswith("```"):
                    text_response = text_response.rsplit("\n", 1)[0]
                text_response = text_response.strip()
                
            api_translations = json.loads(text_response)
            logger.info(f"Translation to {target_lang_name} completed via OpenAI API.")
        except Exception as e:
            logger.error(f"OpenAI translation failed: {e}. Falling back...")

    # 3. Option DeepL (si disponible)
    if not api_translations and DEEPL_API_KEY:
        try:
            import requests
            translated_dict_deepl = {}
            for block_id, text in api_input_data.items():
                url = "https://api-free.deepl.com/v2/translate"
                headers = {"Authorization": f"DeepL-Auth-Key {DEEPL_API_KEY}"}
                data = {"text": [text], "target_lang": target_lang.upper()}
                res = requests.post(url, headers=headers, data=data)
                res_json = res.json()
                translated_dict_deepl[block_id] = res_json["translations"][0]["text"]
            api_translations = translated_dict_deepl
            logger.info(f"Translation to {target_lang.upper()} completed via DeepL API.")
        except Exception as e:
            logger.error(f"DeepL translation failed: {e}. Falling back...")

    # 4. Option Google Translate gratuite (sans clé API !)
    if not api_translations:
        try:
            import requests
            import urllib.parse
            translated_dict_gt = {}
            for block_id, text in api_input_data.items():
                url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl={target_lang}&dt=t&q={urllib.parse.quote(text)}"
                res = requests.get(url, timeout=10)
                res.raise_for_status()
                res_data = res.json()
                translation = "".join([part[0] for part in res_data[0] if part[0]])
                translated_dict_gt[block_id] = translation
            api_translations = translated_dict_gt
            logger.info(f"Translation to {target_lang_name} completed via Free Google Translate API.")
        except Exception as e:
            logger.error(f"Free Google Translate API failed: {e}. Falling back to mock...")

    # 5. Fallback/Mock local (Hors-ligne)
    if not api_translations:
        logger.warning(f"No translation API key configured or all failed. Using mock {target_lang_name} translation.")
        api_translations = {}
        for block_id, text in api_input_data.items():
            api_translations[block_id] = f"[{target_lang.upper()}] {text}"

    # Fusionner les onomatopées locales et les traductions API
    final_dict = {}
    for r in regions:
        r_id = r["id"]
        # Récupérer la traduction depuis les onomatopées locales ou les traductions API
        val = translated_dict.get(r_id) or api_translations.get(r_id) or api_translations.get(str(r_id))
        if val:
            final_dict[r_id] = val
            
    return final_dict

# --- ÉTAPE 4: TYPESETTING & AUTO-SCALING ---

def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list:
    """Découpe le texte en lignes pour qu'il s'adapte à la largeur spécifiée."""
    words = text.split()
    lines = []
    current_line = []
    
    for word in words:
        test_line = " ".join(current_line + [word])
        # Utiliser font.getbbox ou font.getsize
        try:
            # Pillow >= 9.2.0
            bbox = font.getbbox(test_line)
            w = bbox[2] - bbox[0]
        except AttributeError:
            w, _ = font.getsize(test_line)
            
        if w <= max_width:
            current_line.append(word)
        else:
            if current_line:
                lines.append(" ".join(current_line))
                current_line = [word]
            else:
                # Le mot est plus large que la boîte, on le force
                lines.append(word)
                current_line = []
                
    if current_line:
        lines.append(" ".join(current_line))
        
    return lines

def get_system_font(size: int, font_family: str = 'comic'):
    """
    Tente de charger la police demandée selon la famille de polices,
    sinon se rabat sur Arial ou la police par défaut de Pillow.
    """
    possible_fonts = []
    
    if font_family == 'comic':
        possible_fonts = [
            "C:\\Windows\\Fonts\\comicbd.ttf", # Comic Sans MS Bold
            "C:\\Windows\\Fonts\\comic.ttf",   # Comic Sans MS Regular
            "C:\\Windows\\Fonts\\segoepr.ttf",  # Segoe Print
            "animeace.ttf",
            "C:\\Windows\\Fonts\\arial.ttf"
        ]
    elif font_family == 'handwriting':
        possible_fonts = [
            "C:\\Windows\\Fonts\\segoepr.ttf",  # Segoe Print
            "C:\\Windows\\Fonts\\segoeprb.ttf", # Segoe Print Bold
            "C:\\Windows\\Fonts\\comic.ttf",
            "C:\\Windows\\Fonts\\arial.ttf"
        ]
    else: # sans-serif
        possible_fonts = [
            "C:\\Windows\\Fonts\\arialbd.ttf", # Arial Bold
            "C:\\Windows\\Fonts\\arial.ttf",   # Arial
            "C:\\Windows\\Fonts\\segoeui.ttf", # Segoe UI
            "C:\\Windows\\Fonts\\tahoma.ttf"
        ]
        
    for f in possible_fonts:
        try:
            return ImageFont.truetype(f, size)
        except IOError:
            continue
            
    # Fallback ultime sur Arial
    try:
        return ImageFont.truetype("C:\\Windows\\Fonts\\arial.ttf", size)
    except IOError:
        pass
        
    return ImageFont.load_default()

def run_typesetting(inpainted_image_path: str, regions: list, translations: dict, output_path: str, font_family: str = 'comic'):
    """
    Écrit le texte traduit en français sur l'image nettoyée, 
    avec retour à la ligne automatique et mise à l'échelle (font auto-scaling).
    """
    try:
        img = Image.open(inpainted_image_path)
    except Exception as e:
        logger.error(f"Failed to open inpainted image: {e}")
        return False
        
    draw = ImageDraw.Draw(img)
    
    for r in regions:
        block_id = r["id"]
        french_text = translations.get(block_id, r["text"])
        
        xmin, ymin, xmax, ymax = r["box"]
        box_width = xmax - xmin
        box_height = ymax - ymin
        
        # Algorithme d'Auto-Scaling du texte
        best_font = None
        best_lines = []
        best_font_size = 18 # Taille de police max par défaut
        
        # Itérer de la taille maximale vers la taille minimale pour trouver celle qui s'adapte
        for fs in range(18, 6, -1):
            font = get_system_font(fs, font_family)
            
            # Si c'est la police par défaut de PIL, pas de taille dynamique possible
            if isinstance(font, ImageFont.ImageFont):
                best_font = font
                best_lines = [french_text]
                break
                
            lines = wrap_text(french_text, font, box_width - 8) # marge de 4px de chaque côté
            
            # Calculer la hauteur totale nécessaire pour ce texte en utilisant la taille
            # de police réelle (fs) comme hauteur de ligne pour éviter tout chevauchement.
            line_height = fs
            total_height = len(lines) * line_height + (len(lines) - 1) * 3
            
            # Si tout rentre dans la boîte (largeur et hauteur), c'est gagné !
            if total_height <= box_height - 6:
                best_font = font
                best_lines = lines
                best_font_size = fs
                break
        
        # Si aucune taille ne rentre parfaitement, on prend la taille minimale (7px)
        if best_font is None:
            best_font = get_system_font(7, font_family)
            best_lines = wrap_text(french_text, best_font, box_width - 4)
            best_font_size = 7
            
        # Dessiner le texte centré
        # 1. Calculer la hauteur totale du bloc de texte de manière uniforme
        line_height = best_font_size
        total_text_height = len(best_lines) * line_height + (len(best_lines) - 1) * 3
        
        # Début du dessin sur l'axe Y (centrage vertical)
        y_cursor = ymin + (box_height - total_text_height) // 2
        
        for idx, line in enumerate(best_lines):
            # Centrage horizontal
            try:
                bbox = best_font.getbbox(line)
                w = bbox[2] - bbox[0]
            except AttributeError:
                w, _ = best_font.getsize(line)
                
            x_cursor = xmin + (box_width - w) // 2
            
            # Définir le style de dessin en fonction de l'environnement (dans une bulle ou sur fond complexe)
            in_bubble = r.get("in_bubble", True)
            if in_bubble:
                # Dans une bulle blanche : texte noir, pas d'outline si police petite pour éviter de flouter
                text_fill = "black"
                stroke_w = 1 if best_font_size >= 14 else 0
                stroke_f = "white"
            else:
                # Sur fond complexe/dessin : texte blanc avec contour noir
                text_fill = "white"
                stroke_w = 2 if best_font_size >= 12 else 1
                stroke_f = "black"
                
            draw.text(
                (x_cursor, y_cursor), 
                line, 
                fill=text_fill, 
                font=best_font,
                stroke_width=stroke_w,
                stroke_fill=stroke_f
            )
            
            y_cursor += line_height + 3
            
    if img.mode != 'RGB':
        img = img.convert('RGB')
    img.save(output_path, "JPEG", quality=90)
    logger.info(f"Typesetting complete. Translated image saved to {output_path}")
    return True

# --- PIPELINE COMPLET D'UNE IMAGE ---

def process_page_pipeline(original_image_path: str, translated_image_path: str, target_lang: str = 'fr', font_family: str = 'comic'):
    """
    Exécute l'intégralité du pipeline sur une image :
    OCR -> Inpainting -> Traduction -> Typesetting
    """
    logger.info(f"Starting pipeline on: {original_image_path} with target lang: {target_lang}")
    
    # 1. OCR & Filtre
    regions = run_ocr_and_filter(original_image_path)
    
    if not regions:
        # Aucun texte détecté, on copie juste l'image d'origine
        logger.info("No text detected. Copying original to translated.")
        try:
            with Image.open(original_image_path) as img:
                img.save(translated_image_path)
            return True, []
        except Exception as e:
            logger.error(f"Failed to copy original page: {e}")
            return False, []
            
    # 2. Inpainting (nettoyage de la bulle)
    # On crée un fichier temporaire pour l'inpainted
    temp_inpainted_path = original_image_path + ".inpainted.jpg"
    success_inpaint = run_inpainting(original_image_path, regions, temp_inpainted_path)
    
    if not success_inpaint:
        logger.error("Inpainting failed.")
        return False, []
        
    # 3. Traduction
    translations = translate_dialogues(regions, target_lang)
    
    # Stocker les traductions dans regions pour la base de données
    for r in regions:
        r["translated_text"] = translations.get(r["id"], r["text"])
        
    # 4. Typesetting
    success_typeset = run_typesetting(temp_inpainted_path, regions, translations, translated_image_path, font_family)
    
    # Nettoyer l'image temporaire d'inpainting
    if os.path.exists(temp_inpainted_path):
        try:
            os.remove(temp_inpainted_path)
        except Exception:
            pass
            
    if success_typeset:
        logger.info(f"Successfully processed image to: {translated_image_path}")
        return True, regions
    else:
        logger.error("Typesetting failed.")
        return False, []

def retypeset_page_text(original_image_path: str, text_regions: list, translated_image_path: str, font_family: str = 'comic') -> bool:
    """
    Recrée l'image traduite à partir de l'image originale brute et des blocs de texte mis à jour
    par l'utilisateur, en réexécutant l'inpainting puis le typesetting.
    """
    logger.info(f"Retypesetting page {original_image_path} with modified texts...")
    
    if not text_regions:
        try:
            with Image.open(original_image_path) as img:
                img.save(translated_image_path)
            return True
        except Exception as e:
            logger.error(f"Failed to copy original page during retypeset: {e}")
            return False
            
    # 1. Inpainting pour nettoyer l'image originale brute
    temp_inpainted_path = original_image_path + ".re-inpainted.jpg"
    success_inpaint = run_inpainting(original_image_path, text_regions, temp_inpainted_path)
    
    if not success_inpaint:
        logger.error("Inpainting failed during retypeset.")
        return False
        
    # 2. Préparer le dictionnaire des traductions modifiées
    translations = {r["id"]: r.get("translated_text", r["text"]) for r in text_regions}
    
    # 3. Ré-exécuter le typesetting
    success_typeset = run_typesetting(temp_inpainted_path, text_regions, translations, translated_image_path, font_family)
    
    # Nettoyer le fichier temporaire
    if os.path.exists(temp_inpainted_path):
        try:
            os.remove(temp_inpainted_path)
        except Exception:
            pass
            
    return success_typeset
