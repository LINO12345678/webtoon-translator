FROM python:3.10-slim

# Installer les dépendances système requises pour OpenCV (cv2) et Pillow
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1-mesa-glx \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copier les exigences de dépendances
COPY requirements.txt .

# Installer les packages Python
RUN pip install --no-cache-dir -r requirements.txt

# Créer les dossiers de stockage des données
RUN mkdir -p /app/data/scans

# Copier le code source et le frontend
COPY backend/ /app/backend/
COPY frontend/ /app/frontend/
COPY run.py /app/run.py

# Définir les variables d'environnement
ENV PORT=8000
ENV PYTHONIOENCODING=utf-8

# Exposer le port de l'application
EXPOSE 8000

# Lancer l'application en mode serveur direct
CMD ["python", "run.py"]
