import sqlite3
import json
from datetime import datetime
from backend.config import DB_PATH

def get_db_connection():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Table des séries
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS series (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        url TEXT UNIQUE NOT NULL,
        cover_url TEXT,
        status TEXT DEFAULT 'idle', -- 'idle', 'downloading', 'translating', 'completed', 'failed'
        target_lang TEXT DEFAULT 'fr',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    
    # Migration automatique si la colonne target_lang n'existe pas
    try:
        cursor.execute("ALTER TABLE series ADD COLUMN target_lang TEXT DEFAULT 'fr'")
        conn.commit()
    except sqlite3.OperationalError:
        # La colonne existe déjà
        pass
    
    # Table des chapitres
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS chapters (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        series_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        url TEXT NOT NULL,
        idx INTEGER NOT NULL,
        status TEXT DEFAULT 'pending', -- 'pending', 'downloading', 'translating', 'completed', 'failed'
        progress REAL DEFAULT 0.0,
        error_msg TEXT,
        FOREIGN KEY (series_id) REFERENCES series (id) ON DELETE CASCADE
    )
    """)
    
    # Table des pages
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS pages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chapter_id INTEGER NOT NULL,
        idx INTEGER NOT NULL,
        original_path TEXT,
        translated_path TEXT,
        status TEXT DEFAULT 'pending', -- 'pending', 'downloading', 'translating', 'completed', 'failed'
        text_regions TEXT, -- Stocké en JSON
        FOREIGN KEY (chapter_id) REFERENCES chapters (id) ON DELETE CASCADE
    )
    """)
    
    # Table de progression de lecture
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS reading_progress (
        series_id INTEGER PRIMARY KEY,
        chapter_id INTEGER NOT NULL,
        scroll_y INTEGER DEFAULT 0,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (series_id) REFERENCES series (id) ON DELETE CASCADE,
        FOREIGN KEY (chapter_id) REFERENCES chapters (id) ON DELETE CASCADE
    )
    """)
    
    # Table des utilisateurs
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    
    # Table des jetons de session
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_tokens (
        token TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
    )
    """)
    
    # Table de la bibliothèque utilisateur
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_library (
        user_id INTEGER NOT NULL,
        series_id INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, series_id),
        FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
        FOREIGN KEY (series_id) REFERENCES series (id) ON DELETE CASCADE
    )
    """)
    
    # Table de progression de lecture utilisateur
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_reading_progress (
        user_id INTEGER NOT NULL,
        series_id INTEGER NOT NULL,
        chapter_id INTEGER NOT NULL,
        scroll_y INTEGER DEFAULT 0,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, series_id),
        FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
        FOREIGN KEY (series_id) REFERENCES series (id) ON DELETE CASCADE,
        FOREIGN KEY (chapter_id) REFERENCES chapters (id) ON DELETE CASCADE
    )
    """)
    
    # Table des collections utilisateur
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS collections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (user_id, name),
        FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
    )
    """)
    
    # Table de liaison collections <=> séries
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS collection_series (
        collection_id INTEGER NOT NULL,
        series_id INTEGER NOT NULL,
        PRIMARY KEY (collection_id, series_id),
        FOREIGN KEY (collection_id) REFERENCES collections (id) ON DELETE CASCADE,
        FOREIGN KEY (series_id) REFERENCES series (id) ON DELETE CASCADE
    )
    """)
    
    # Migration dynamique : ajouter la colonne reading_mode si absente
    try:
        cursor.execute("ALTER TABLE series ADD COLUMN reading_mode TEXT DEFAULT 'vertical'")
    except sqlite3.OperationalError:
        pass
        
    try:
        cursor.execute("ALTER TABLE series ADD COLUMN reading_direction TEXT DEFAULT 'ltr'")
    except sqlite3.OperationalError:
        pass
        
    try:
        cursor.execute("ALTER TABLE series ADD COLUMN font_family TEXT DEFAULT 'comic'")
    except sqlite3.OperationalError:
        pass
        
    conn.commit()
    conn.close()

# --- CRUD SÉRIES ---

def add_series(title, url, cover_url=None, target_lang='fr', reading_mode='vertical', reading_direction='ltr', font_family='comic'):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO series (title, url, cover_url, target_lang, reading_mode, reading_direction, font_family) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (title, url, cover_url, target_lang, reading_mode, reading_direction, font_family)
        )
        conn.commit()
        series_id = cursor.lastrowid
        return series_id
    except sqlite3.IntegrityError:
        # Déjà existant, on le récupère
        cursor.execute("SELECT id FROM series WHERE url = ?", (url,))
        row = cursor.fetchone()
        return row['id'] if row else None
    finally:
        conn.close()

def get_series(series_id):
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM series WHERE id = ?", (series_id,)).fetchone()
    conn.close()
    return dict(row) if row else None

def list_series():
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM series ORDER BY created_at DESC").fetchall()
    conn.close()
    return [dict(row) for row in rows]

def update_series_status(series_id, status):
    conn = get_db_connection()
    conn.execute("UPDATE series SET status = ? WHERE id = ?", (status, series_id))
    conn.commit()
    conn.close()

# --- CRUD CHAPITRES ---

def add_chapter(series_id, title, url, idx):
    conn = get_db_connection()
    cursor = conn.cursor()
    # Éviter les doublons
    cursor.execute("SELECT id FROM chapters WHERE series_id = ? AND url = ?", (series_id, url))
    row = cursor.fetchone()
    if row:
        conn.close()
        return row['id']
        
    cursor.execute(
        "INSERT INTO chapters (series_id, title, url, idx) VALUES (?, ?, ?, ?)",
        (series_id, title, url, idx)
    )
    conn.commit()
    chapter_id = cursor.lastrowid
    conn.close()
    return chapter_id

def get_chapter(chapter_id):
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
    conn.close()
    return dict(row) if row else None

def list_chapters(series_id):
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM chapters WHERE series_id = ? ORDER BY idx ASC", (series_id,)).fetchall()
    conn.close()
    return [dict(row) for row in rows]

def update_chapter_status(chapter_id, status, progress, error_msg=None):
    conn = get_db_connection()
    conn.execute(
        "UPDATE chapters SET status = ?, progress = ?, error_msg = ? WHERE id = ?",
        (status, progress, error_msg, chapter_id)
    )
    conn.commit()
    conn.close()

# --- CRUD PAGES ---

def add_page(chapter_id, idx, original_path):
    conn = get_db_connection()
    cursor = conn.cursor()
    # Éviter les doublons de pages
    cursor.execute("SELECT id FROM pages WHERE chapter_id = ? AND idx = ?", (chapter_id, idx))
    row = cursor.fetchone()
    if row:
        # Mettre à jour le chemin original au cas où
        cursor.execute("UPDATE pages SET original_path = ? WHERE id = ?", (original_path, row['id']))
        conn.commit()
        page_id = row['id']
    else:
        cursor.execute(
            "INSERT INTO pages (chapter_id, idx, original_path, status) VALUES (?, ?, ?, 'pending')",
            (chapter_id, idx, original_path)
        )
        conn.commit()
        page_id = cursor.lastrowid
    conn.close()
    return page_id

def update_page_translated(page_id, translated_path, status, text_regions=None):
    conn = get_db_connection()
    text_regions_str = json.dumps(text_regions) if text_regions else None
    conn.execute(
        "UPDATE pages SET translated_path = ?, status = ?, text_regions = ? WHERE id = ?",
        (translated_path, status, text_regions_str, page_id)
    )
    conn.commit()
    conn.close()

def get_pages(chapter_id):
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM pages WHERE chapter_id = ? ORDER BY idx ASC", (chapter_id,)).fetchall()
    conn.close()
    res = []
    for r in rows:
        d = dict(r)
        if d['text_regions']:
            d['text_regions'] = json.loads(d['text_regions'])
        res.append(d)
    return res

def get_page(page_id):
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
    conn.close()
    if row:
        d = dict(row)
        if d['text_regions']:
            d['text_regions'] = json.loads(d['text_regions'])
        return d
    return None

def update_page_regions(page_id, text_regions):
    conn = get_db_connection()
    text_regions_str = json.dumps(text_regions)
    conn.execute("UPDATE pages SET text_regions = ? WHERE id = ?", (text_regions_str, page_id))
    conn.commit()
    conn.close()

# --- CRUD READING PROGRESS ---

def save_reading_progress(series_id, chapter_id, scroll_y):
    conn = get_db_connection()
    now = datetime.now().isoformat()
    conn.execute(
        """
        INSERT INTO reading_progress (series_id, chapter_id, scroll_y, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(series_id) DO UPDATE SET
            chapter_id = excluded.chapter_id,
            scroll_y = excluded.scroll_y,
            updated_at = excluded.updated_at
        """,
        (series_id, chapter_id, scroll_y, now)
    )
    conn.commit()
    conn.close()

def get_reading_progress(series_id):
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM reading_progress WHERE series_id = ?", (series_id,)).fetchone()
    conn.close()
    return dict(row) if row else None

# --- AUTH & USER DATABASE HELPERS ---
import hashlib
import secrets

def hash_password(password: str, salt: str = "webtoon_salt_12345") -> str:
    return hashlib.sha256((password + salt).encode('utf-8')).hexdigest()

def create_user(username, password):
    conn = get_db_connection()
    cursor = conn.cursor()
    pwd_hash = hash_password(password)
    try:
        cursor.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (username.strip(), pwd_hash)
        )
        conn.commit()
        user_id = cursor.lastrowid
        return user_id
    except sqlite3.IntegrityError:
        return None
    finally:
        conn.close()

def authenticate_user(username, password):
    conn = get_db_connection()
    pwd_hash = hash_password(password)
    row = conn.execute(
        "SELECT id, username FROM users WHERE username = ? AND password_hash = ?",
        (username.strip(), pwd_hash)
    ).fetchone()
    conn.close()
    return dict(row) if row else None

def create_session_token(user_id):
    token = secrets.token_hex(32)
    conn = get_db_connection()
    conn.execute(
        "INSERT INTO user_tokens (token, user_id) VALUES (?, ?)",
        (token, user_id)
    )
    conn.commit()
    conn.close()
    return token

def verify_session_token(token):
    conn = get_db_connection()
    row = conn.execute(
        "SELECT u.id, u.username FROM users u JOIN user_tokens t ON u.id = t.user_id WHERE t.token = ?",
        (token,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None

def delete_session_token(token):
    conn = get_db_connection()
    conn.execute("DELETE FROM user_tokens WHERE token = ?", (token,))
    conn.commit()
    conn.close()

def list_user_series(user_id):
    conn = get_db_connection()
    rows = conn.execute(
        """
        SELECT s.* FROM series s
        JOIN user_library ul ON s.id = ul.series_id
        WHERE ul.user_id = ?
        ORDER BY ul.created_at DESC
        """,
        (user_id,)
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]

def add_series_to_user_library(user_id, series_id):
    conn = get_db_connection()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO user_library (user_id, series_id) VALUES (?, ?)",
            (user_id, series_id)
        )
        conn.commit()
    finally:
        conn.close()

def save_user_reading_progress(user_id, series_id, chapter_id, scroll_y):
    conn = get_db_connection()
    now = datetime.now().isoformat()
    conn.execute(
        """
        INSERT INTO user_reading_progress (user_id, series_id, chapter_id, scroll_y, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(user_id, series_id) DO UPDATE SET
            chapter_id = excluded.chapter_id,
            scroll_y = excluded.scroll_y,
            updated_at = excluded.updated_at
        """,
        (user_id, series_id, chapter_id, scroll_y, now)
    )
    conn.commit()
    conn.close()

def get_user_reading_progress(user_id, series_id):
    conn = get_db_connection()
    row = conn.execute(
        "SELECT * FROM user_reading_progress WHERE user_id = ? AND series_id = ?",
        (user_id, series_id)
    ).fetchone()
    conn.close()
    return dict(row) if row else None

def delete_chapter_db(chapter_id):
    conn = get_db_connection()
    try:
        # Delete reading progress associated with this chapter
        conn.execute("DELETE FROM user_reading_progress WHERE chapter_id = ?", (chapter_id,))
        # Delete pages of the chapter
        conn.execute("DELETE FROM pages WHERE chapter_id = ?", (chapter_id,))
        # Delete the chapter itself
        conn.execute("DELETE FROM chapters WHERE id = ?", (chapter_id,))
        conn.commit()
    finally:
        conn.close()

def create_collection(user_id, name):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO collections (user_id, name) VALUES (?, ?)",
            (user_id, name.strip())
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None
    finally:
        conn.close()

def delete_collection(user_id, collection_id):
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM collections WHERE id = ? AND user_id = ?", (collection_id, user_id))
        conn.commit()
    finally:
        conn.close()

def list_collections(user_id):
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT * FROM collections WHERE user_id = ? ORDER BY name ASC",
        (user_id,)
    ).fetchall()
    cols = [dict(row) for row in rows]
    for col in cols:
        s_rows = conn.execute(
            "SELECT series_id FROM collection_series WHERE collection_id = ?",
            (col["id"],)
        ).fetchall()
        col["series_ids"] = [r["series_id"] for r in s_rows]
    conn.close()
    return cols

def add_series_to_collection(collection_id, series_id):
    conn = get_db_connection()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO collection_series (collection_id, series_id) VALUES (?, ?)",
            (collection_id, series_id)
        )
        conn.commit()
    finally:
        conn.close()

def remove_series_from_collection(collection_id, series_id):
    conn = get_db_connection()
    try:
        conn.execute(
            "DELETE FROM collection_series WHERE collection_id = ? AND series_id = ?",
            (collection_id, series_id)
        )
        conn.commit()
    finally:
        conn.close()

def get_series_collections(series_id):
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT collection_id FROM collection_series WHERE series_id = ?",
        (series_id,)
    ).fetchall()
    conn.close()
    return [row["collection_id"] for row in rows]

def list_collection_series(collection_id):
    conn = get_db_connection()
    rows = conn.execute(
        """
        SELECT s.* FROM series s
        JOIN collection_series cs ON s.id = cs.series_id
        WHERE cs.collection_id = ?
        ORDER BY s.title ASC
        """,
        (collection_id,)
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]

def remove_series_from_user_library(user_id, series_id):
    conn = get_db_connection()
    try:
        # Remove from user_library
        conn.execute("DELETE FROM user_library WHERE user_id = ? AND series_id = ?", (user_id, series_id))
        # Remove user reading progress
        conn.execute("DELETE FROM user_reading_progress WHERE user_id = ? AND series_id = ?", (user_id, series_id))
        # Remove from collection associations for this user
        conn.execute(
            """
            DELETE FROM collection_series 
            WHERE series_id = ? 
              AND collection_id IN (SELECT id FROM collections WHERE user_id = ?)
            """,
            (series_id, user_id)
        )
        conn.commit()
        
        # Check if any other user has this series in their library
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) as count FROM user_library WHERE series_id = ?", (series_id,))
        row = cursor.fetchone()
        if row and row["count"] == 0:
            # Completely orphaned! Purge series, chapters, pages from database
            conn.execute("DELETE FROM pages WHERE chapter_id IN (SELECT id FROM chapters WHERE series_id = ?)", (series_id,))
            conn.execute("DELETE FROM chapters WHERE series_id = ?", (series_id,))
            conn.execute("DELETE FROM series WHERE id = ?", (series_id,))
            conn.commit()
            return True # Means completely purged
        return False
    finally:
        conn.close()

def update_series_reading_mode(series_id, reading_mode):
    conn = get_db_connection()
    try:
        conn.execute("UPDATE series SET reading_mode = ? WHERE id = ?", (reading_mode, series_id))
        conn.commit()
    finally:
        conn.close()

def update_series_reading_direction(series_id, reading_direction):
    conn = get_db_connection()
    try:
        conn.execute("UPDATE series SET reading_direction = ? WHERE id = ?", (reading_direction, series_id))
        conn.commit()
    finally:
        conn.close()

def update_series_font_family(series_id, font_family):
    conn = get_db_connection()
    try:
        conn.execute("UPDATE series SET font_family = ? WHERE id = ?", (font_family, series_id))
        conn.commit()
    finally:
        conn.close()

