const API_BASE = (window.location.protocol === 'file:') ? 'http://localhost:8000' : window.location.origin;

// ==========================================
// CLIENT API WRAPPER
// ==========================================
async function apiFetch(url, options = {}) {
    const token = localStorage.getItem("user_token");
    if (token) {
        options.headers = options.headers || {};
        options.headers["Authorization"] = `Bearer ${token}`;
    }
    
    const response = await fetch(url, options);
    
    if (response.status === 401) {
        handleLogoutLocal();
        throw new Error("Session expirée. Veuillez vous reconnecter.");
    }
    
    return response;
}

// ==========================================
// ÉTAT DE L'APPLICATION
// ==========================================
let state = {
    currentView: 'login',
    series: [],
    collections: [],
    activeCollectionId: 'all',
    activeSeriesId: null,
    activeChapterId: null,
    activeChapter: null,
    pages: [],
    zoomLevel: 100, // En pourcentage
    theme: 'dark', // 'dark' ou 'light' pour le lecteur
    controlsVisible: true,
    lastScrollTop: 0,
    pollInterval: null,
    voMode: false,
    doublePage: false
};

let authMode = "login"; // "login" ou "register"

function toggleAuthMode(e) {
    if (e) e.preventDefault();
    const title = document.getElementById("login-title");
    const submitBtn = document.getElementById("btn-login-submit");
    const toggleText = document.getElementById("login-toggle-text");
    const toggleLink = document.getElementById("link-toggle-auth");
    const errorMsg = document.getElementById("login-error-msg");
    
    errorMsg.style.display = "none";
    
    if (authMode === "login") {
        authMode = "register";
        title.innerText = "Créer un Compte";
        submitBtn.innerHTML = "<span>S'inscrire</span>";
        toggleText.innerText = "Déjà inscrit ?";
        toggleLink.innerText = "Se connecter";
    } else {
        authMode = "login";
        title.innerText = "Se Connecter";
        submitBtn.innerHTML = "<span>Se Connecter</span>";
        toggleText.innerText = "Pas encore de compte ?";
        toggleLink.innerText = "Créer un compte";
    }
}

async function handleAuthSubmit() {
    const usernameInput = document.getElementById("input-username");
    const passwordInput = document.getElementById("input-password");
    const errorMsg = document.getElementById("login-error-msg");
    
    const username = usernameInput.value.trim();
    const password = passwordInput.value;
    
    if (!username || !password) {
        errorMsg.innerText = "Veuillez remplir tous les champs.";
        errorMsg.style.display = "block";
        return;
    }
    
    const endpoint = authMode === "login" ? "/api/auth/login" : "/api/auth/register";
    const btn = document.getElementById("btn-login-submit");
    btn.disabled = true;
    
    try {
        const response = await fetch(`${API_BASE}${endpoint}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ username, password })
        });
        
        if (!response.ok) {
            const err = await response.json();
            throw new Error(err.detail || "Erreur d'authentification");
        }
        
        const data = await response.json();
        localStorage.setItem("user_token", data.token);
        localStorage.setItem("user_name", data.username);
        
        usernameInput.value = "";
        passwordInput.value = "";
        errorMsg.style.display = "none";
        
        await checkAuth();
    } catch (e) {
        errorMsg.innerText = e.message;
        errorMsg.style.display = "block";
    } finally {
        btn.disabled = false;
    }
}

function handleLogoutLocal() {
    localStorage.removeItem("user_token");
    localStorage.removeItem("user_name");
    document.getElementById("user-profile-header").style.display = "none";
    showView("login");
}

async function handleLogout() {
    try {
        const token = localStorage.getItem("user_token");
        if (token) {
            await fetch(`${API_BASE}/api/auth/logout`, {
                method: "POST",
                headers: { "Authorization": `Bearer ${token}` }
            });
        }
    } catch (e) {
        console.error("Logout error:", e);
    }
    handleLogoutLocal();
}

async function checkAuth() {
    const token = localStorage.getItem("user_token");
    const username = localStorage.getItem("user_name");
    
    if (!token) {
        showView("login");
        return;
    }
    
    try {
        const response = await fetch(`${API_BASE}/api/auth/me`, {
            headers: { "Authorization": `Bearer ${token}` }
        });
        
        if (!response.ok) {
            throw new Error("Invalid token");
        }
        
        // Afficher l'en-tête du profil utilisateur
        const profileHeader = document.getElementById("user-profile-header");
        const displayName = document.getElementById("user-display-name");
        displayName.innerText = `Bonjour, ${username}`;
        profileHeader.style.display = "flex";
        
        showView("dashboard");
        await fetchSeries();
    } catch (e) {
        handleLogoutLocal();
    }
}

// ==========================================
// INITIALISATION DE L'APPLICATION
// ==========================================
document.addEventListener("DOMContentLoaded", () => {
    // Événements d'authentification
    document.getElementById("btn-login-submit").addEventListener("click", handleAuthSubmit);
    document.getElementById("link-toggle-auth").addEventListener("click", toggleAuthMode);
    document.getElementById("btn-logout").addEventListener("click", handleLogout);
    
    // Événements d'ajout de série
    document.getElementById("btn-add-series").addEventListener("click", handleAddSeries);
    document.getElementById("input-series-url").addEventListener("keypress", (e) => {
        if (e.key === "Enter") handleAddSeries();
    });
    
    // Événements d'ajout de chapitre à une série
    document.getElementById("btn-add-chapter").addEventListener("click", handleAddChapter);
    document.getElementById("input-chapter-url").addEventListener("keypress", (e) => {
        if (e.key === "Enter") handleAddChapter();
    });
    
    // Événement de création de collection
    document.getElementById("btn-create-collection").addEventListener("click", handleCreateCollection);
    document.getElementById("btn-delete-active-collection").addEventListener("click", handleDeleteActiveCollection);
    
    // Événement de suppression de série
    document.getElementById("btn-delete-series").addEventListener("click", handleDeleteActiveSeries);
    document.getElementById("btn-cloud-hosting").addEventListener("click", openCloudSetup);
    
    // Événements du lecteur
    document.getElementById("btn-toggle-reading-mode").addEventListener("click", toggleReadingFormat);
    document.getElementById("btn-toggle-theme").addEventListener("click", toggleReaderTheme);
    document.getElementById("btn-fullscreen").addEventListener("click", toggleFullscreen);
    document.getElementById("slider-zoom").addEventListener("input", handleZoomSlider);
    
    document.getElementById("btn-toggle-vovf").addEventListener("click", toggleVOVF);
    document.getElementById("btn-edit-translation").addEventListener("click", openEditTranslation);
    document.getElementById("btn-reader-settings").addEventListener("click", openReaderSettings);
    document.getElementById("btn-save-translation").addEventListener("click", saveTranslation);
    
    document.getElementById("btn-prev-chap").addEventListener("click", () => navigateChapter(-1));
    document.getElementById("btn-next-chap").addEventListener("click", () => navigateChapter(1));
    
    // Détecter le tap sur le conteneur du lecteur pour afficher/masquer le menu
    const imgContainer = document.getElementById("reader-images-container");
    imgContainer.addEventListener("click", (e) => {
        if (e.target.tagName === "IMG") {
            toggleReaderControls();
        }
    });
    
    // Détection du défilement dans le lecteur pour masquer automatiquement les barres (Ghost UI)
    imgContainer.addEventListener("scroll", handleReaderScroll);
    
    // Supporter le double-tap pour le zoom rapide
    let lastTap = 0;
    imgContainer.addEventListener("touchend", (e) => {
        const currentTime = new Date().getTime();
        const tapLength = currentTime - lastTap;
        if (tapLength < 300 && tapLength > 0) {
            e.preventDefault();
            toggleQuickZoom();
        }
        lastTap = currentTime;
    });

    // Gestion du Pinch-To-Zoom tactile
    setupPinchToZoom(imgContainer);
    
    // Vérifier si connecté ou non
    checkAuth();
    
    // Clavier pour le mode page par page
    document.addEventListener("keydown", (e) => {
        if (state.currentView === 'reader') {
            const activeSeries = state.series.find(s => s.id === state.activeSeriesId);
            const readingMode = activeSeries ? (activeSeries.reading_mode || 'vertical') : 'vertical';
            if (readingMode === 'page') {
                if (e.key === "ArrowRight") {
                    flipPage(1);
                } else if (e.key === "ArrowLeft") {
                    flipPage(-1);
                }
            }
        }
    });
    
    // Démarrer un polling régulier pour rafraîchir les progressions globales
    setInterval(() => {
        if (state.currentView === 'dashboard') {
            fetchSeries(true); // Rafraîchissement silencieux
        } else if (state.currentView === 'details' && state.activeSeriesId) {
            fetchSeriesDetails(state.activeSeriesId, true); // Rafraîchissement silencieux
        }
    }, 3000);
});

// ==========================================
// NAVIGATION ENTRE LES VUES
// ==========================================
function showView(viewName) {
    state.currentView = viewName;
    
    // Masquer toutes les vues
    document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
    
    // Afficher la vue ciblée
    const targetView = document.getElementById(`view-${viewName}`);
    if (targetView) {
        targetView.classList.add("active");
    }
    
    if (viewName === 'details') {
        const chInput = document.getElementById("input-chapter-url");
        if (chInput) chInput.value = "";
    }
    
    // Gérer les styles globaux du body selon le mode lecteur
    if (viewName === 'reader') {
        document.body.classList.add("reader-mode-active");
        // Forcer le thème sombre par défaut sur le lecteur
        applyReaderTheme(state.theme);
        // Réinitialiser la visibilité des contrôles
        setReaderControlsVisible(true);
    } else {
        document.body.classList.remove("reader-mode-active");
        document.body.className = "dark-theme"; // Retour au thème sombre global de l'app
        exitFullscreenMode();
        // Réinitialiser le zoom
        resetZoom();
    }
}

// ==========================================
// APPELS API & LOGIQUE MÉTIER
// ==========================================

// 1. Lister les séries
async function fetchSeries(silent = false) {
    try {
        if (!silent) {
            await fetchCollections(true);
        }
        const response = await apiFetch(`${API_BASE}/api/series`);
        if (!response.ok) throw new Error("Erreur de récupération");
        state.series = await response.json();
        
        if (!silent) {
            renderDashboard();
        } else {
            // Mettre à jour discrètement les statuts sur le dashboard
            state.series.forEach(s => {
                const badge = document.querySelector(`.series-card[data-id="${s.id}"] .series-badge`);
                if (badge) {
                    badge.className = `series-badge ${s.status}`;
                    badge.innerText = translateStatus(s.status);
                }
            });
        }
    } catch (e) {
        console.error("fetchSeries error:", e);
        if (!silent) {
            document.getElementById("series-list").innerHTML = 
                `<div class="loading-placeholder" style="color: var(--accent-red)">Erreur de connexion avec le serveur.</div>`;
        }
    }
}

// 2. Ajouter une série
async function handleAddSeries() {
    const input = document.getElementById("input-series-url");
    const url = input.value.trim();
    if (!url) return;
    
    const selectLang = document.getElementById("select-target-lang");
    const targetLang = selectLang.value;
    
    const btn = document.getElementById("btn-add-series");
    btn.disabled = true;
    btn.innerHTML = `<span>Chargement...</span>`;
    
    try {
        const response = await apiFetch(`${API_BASE}/api/series/add`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: url, target_lang: targetLang })
        });
        
        if (!response.ok) {
            const err = await response.json();
            throw new Error(err.detail || "Erreur de traitement");
        }
        
        input.value = "";
        await fetchSeries();
    } catch (e) {
        alert(`Erreur lors de l'ajout : ${e.message}`);
    } finally {
        btn.disabled = false;
        btn.innerHTML = `<span>Ajouter</span>`;
    }
}

// 2b. Ajouter un chapitre à la série active
async function handleAddChapter() {
    if (!state.activeSeriesId) return;
    
    const input = document.getElementById("input-chapter-url");
    const url = input.value.trim();
    if (!url) return;
    
    const btn = document.getElementById("btn-add-chapter");
    btn.disabled = true;
    btn.innerHTML = `<span>Chargement...</span>`;
    
    try {
        const response = await apiFetch(`${API_BASE}/api/series/${state.activeSeriesId}/add-chapter`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: url })
        });
        
        if (!response.ok) {
            const err = await response.json();
            throw new Error(err.detail || "Erreur de traitement");
        }
        
        input.value = "";
        // Rafraîchir les détails de la série pour voir le nouveau chapitre
        await fetchSeriesDetails(state.activeSeriesId);
    } catch (e) {
        alert(`Erreur lors de l'ajout du chapitre : ${e.message}`);
    } finally {
        btn.disabled = false;
        btn.innerHTML = `<span>Ajouter</span>`;
    }
}

// 3. Charger les détails d'une série
async function fetchSeriesDetails(seriesId, silent = false) {
    try {
        if (!silent) {
            await fetchCollections(true);
        }
        const response = await apiFetch(`${API_BASE}/api/series/${seriesId}`);
        if (!response.ok) throw new Error("Erreur de détails");
        const data = await response.json();
        
        state.activeSeriesId = seriesId;
        
        if (!silent) {
            renderSeriesDetails(data);
        } else {
            // Mettre à jour dynamiquement la liste des chapitres en arrière-plan
            data.chapters.forEach(ch => {
                const row = document.querySelector(`.chapter-row[data-id="${ch.id}"]`);
                if (row) {
                    // Update status text
                    const statusSpan = row.querySelector(".chapter-status");
                    statusSpan.className = `chapter-status ${ch.status}`;
                    statusSpan.innerText = translateStatus(ch.status);
                    
                    // Update progress bar
                    const progressFill = row.querySelector(".chapter-progress-fill");
                    progressFill.style.width = `${ch.progress}%`;
                    progressFill.className = `chapter-progress-fill ${ch.status}`;
                }
            });
        }
    } catch (e) {
        console.error("fetchSeriesDetails error:", e);
    }
}

// 4. Lancer le téléchargement d'un chapitre
async function downloadChapter(chapterId) {
    try {
        const response = await apiFetch(`${API_BASE}/api/chapters/${chapterId}/download`, {
            method: "POST"
        });
        if (!response.ok) throw new Error("Lancement du téléchargement échoué");
        
        // Rafraîchir immédiatement
        if (state.activeSeriesId) {
            fetchSeriesDetails(state.activeSeriesId);
        }
    } catch (e) {
        alert(e.message);
    }
}

// 5. Tout télécharger
async function downloadAllChapters() {
    if (!state.activeSeriesId) return;
    const btn = document.getElementById("btn-download-all");
    btn.disabled = true;
    btn.innerHTML = `<span>Mise en file d'attente...</span>`;
    
    try {
        const response = await apiFetch(`${API_BASE}/api/series/${state.activeSeriesId}/download-all`, {
            method: "POST"
        });
        if (!response.ok) throw new Error("Erreur globale");
        
        setTimeout(() => {
            fetchSeriesDetails(state.activeSeriesId);
        }, 1000);
    } catch (e) {
        alert(e.message);
    } finally {
        btn.disabled = false;
        btn.innerHTML = `
            <svg viewBox="0 0 24 24" width="18" height="18"><path fill="currentColor" d="M19.35,10.04C18.67,6.59 15.64,4 12,4C9.11,4 6.6,5.64 5.35,8.04C2.34,8.36 0,10.91 0,14C0,17.31 2.69,20 6,20H19C21.76,20 24,17.76 24,15C24,12.36 21.95,10.22 19.35,10.04M19,18H6C3.79,18 2,16.21 2,14C2,11.95 3.53,10.24 5.56,10.03L6.63,9.92L7.13,8.97C8.08,7.14 9.94,6 12,6C14.62,6 16.88,7.86 17.39,10.43L17.69,11.93L19.22,12.04C20.78,12.14 22,13.45 22,15C22,16.65 20.65,18 19,18M17,13H13V9H11V13H7L12,18L17,13Z"/></svg>
            <span>Tout Télécharger & Traduire</span>`;
    }
}

// 6. Charger les pages d'un chapitre (Lecteur)
async function openReader(chapterId) {
    try {
        const response = await apiFetch(`${API_BASE}/api/chapters/${chapterId}/pages`);
        if (!response.ok) throw new Error("Impossible de charger les pages");
        const data = await response.json();
        
        state.activeChapterId = chapterId;
        state.activeChapter = data.chapter;
        state.pages = data.pages;
        
        state.currentPageIdx = 0; // Par défaut
        
        // Charger la progression de lecture avant le dessin
        await restoreReadingProgress();
        
        renderReader();
        showView('reader');
    } catch (e) {
        alert(e.message);
    }
}

// 7. Sauvegarder la progression de lecture (Debounced)
let saveProgressTimeout = null;
function saveProgress(scrollY) {
    if (saveProgressTimeout) clearTimeout(saveProgressTimeout);
    
    saveProgressTimeout = setTimeout(async () => {
        try {
            await apiFetch(`${API_BASE}/api/reading-progress`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    series_id: state.activeSeriesId,
                    chapter_id: state.activeChapterId,
                    scroll_y: scrollY
                })
            });
        } catch (e) {
            console.error("Save progress failed:", e);
        }
    }, 1000); // 1 seconde de debounce
}

// 8. Restaurer la position de lecture
async function restoreReadingProgress() {
    try {
        const response = await apiFetch(`${API_BASE}/api/reading-progress/${state.activeSeriesId}`);
        if (response.ok) {
            const data = await response.json();
            const activeSeries = state.series.find(s => s.id === state.activeSeriesId);
            const readingMode = activeSeries ? (activeSeries.reading_mode || 'vertical') : 'vertical';
            
            if (readingMode === 'page') {
                if (data && data.chapter_id === state.activeChapterId && data.scroll_y >= 0 && data.scroll_y < state.pages.length) {
                    state.currentPageIdx = data.scroll_y;
                    console.log(`Restauration de la page à l'index: ${data.scroll_y}`);
                }
            } else {
                if (data && data.chapter_id === state.activeChapterId && data.scroll_y > 0) {
                    setTimeout(() => {
                        const container = document.getElementById("reader-images-container");
                        if (container) {
                            container.scrollTop = data.scroll_y;
                            console.log(`Restauration du scroll à la position: ${data.scroll_y}px`);
                        }
                    }, 100);
                }
            }
        }
    } catch (e) {
        console.error("Restore progress failed:", e);
    }
}

// ==========================================
// DESSIN / COMPOSANTS DE L'INTERFACE (DOM)
// ==========================================

// Dashboard principal
function renderDashboard() {
    const list = document.getElementById("series-list");
    
    // Filtrer les séries si une collection spécifique est active
    let filteredSeries = state.series;
    if (state.activeCollectionId !== "all") {
        const activeCol = state.collections.find(c => c.id == state.activeCollectionId);
        if (activeCol) {
            filteredSeries = state.series.filter(s => activeCol.series_ids.includes(s.id));
        }
    }
    
    if (filteredSeries.length === 0) {
        list.innerHTML = `<div class="loading-placeholder">Aucun Webtoon pour le moment dans cette collection.</div>`;
        return;
    }
    
    list.innerHTML = filteredSeries.map(s => {
        const cover = s.cover_url || "https://picsum.photos/300/400";
        const langCode = (s.target_lang || 'fr').toUpperCase();
        return `
            <div class="series-card" data-id="${s.id}" onclick="fetchSeriesDetails(${s.id})">
                <img class="series-cover" src="${cover}" alt="${s.title}">
                <span class="series-badge ${s.status}">${translateStatus(s.status)} [${langCode}]</span>
                <div class="series-info-overlay">
                    <h3 class="series-title">${s.title}</h3>
                    <div class="series-reading-progress">
                        Traduction : ${langCode} | ${s.reading_progress ? "En cours" : "Non commencé"}
                    </div>
                </div>
            </div>
        `;
    }).join('');
}

// Page de détails d'une série
function renderSeriesDetails(data) {
    // Remplir les informations
    document.getElementById("detail-title").innerText = data.series.title;
    document.getElementById("detail-cover").src = data.series.cover_url || "https://picsum.photos/300/400";
    
    const statusSpan = document.getElementById("detail-status");
    const langCode = (data.series.target_lang || 'fr').toUpperCase();
    statusSpan.className = `status-badge ${data.series.status}`;
    statusSpan.innerText = `Statut global: ${translateStatus(data.series.status)} | Traduction : ${langCode}`;
    
    // Gérer le sélecteur de format de lecture
    const selectMode = document.getElementById("select-reading-mode");
    if (selectMode) {
        selectMode.value = data.series.reading_mode || 'vertical';
        selectMode.onchange = async (e) => {
            const mode = e.target.value;
            try {
                const response = await apiFetch(`${API_BASE}/api/series/${data.series.id}/reading-mode`, {
                    method: "PUT",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ reading_mode: mode })
                });
                if (!response.ok) throw new Error("Erreur de mise à jour du format de lecture");
                
                // Mettre à jour localement
                const s = state.series.find(x => x.id === data.series.id);
                if (s) s.reading_mode = mode;
                data.series.reading_mode = mode;
            } catch (err) {
                alert(err.message);
            }
        };
    }
    
    // Attacher l'événement "Tout télécharger"
    document.getElementById("btn-download-all").onclick = downloadAllChapters;
    
    // Générer la liste des collections avec cases à cocher
    const collectionsList = document.getElementById("series-collections-list");
    if (state.collections.length === 0) {
        collectionsList.innerHTML = `<div class="loading-placeholder" style="font-size: 0.9rem;">Aucune collection créée. Créez-en une sur le tableau de bord !</div>`;
    } else {
        collectionsList.innerHTML = state.collections.map(col => {
            const isChecked = col.series_ids.includes(data.series.id);
            return `
                <label id="label-col-${col.id}" class="collection-checkbox-label ${isChecked ? 'selected' : ''}">
                    <input type="checkbox" ${isChecked ? 'checked' : ''} onchange="handleCollectionCheckboxChange(${col.id}, ${data.series.id}, this.checked)">
                    <span>${col.name}</span>
                </label>
            `;
        }).join('');
    }
    
    // Générer la liste des chapitres
    const list = document.getElementById("chapters-list");
    if (data.chapters.length === 0) {
        list.innerHTML = `<div class="loading-placeholder">Aucun chapitre trouvé.</div>`;
        showView('details');
        return;
    }
    
    list.innerHTML = data.chapters.map(ch => {
        const isProcessing = ["downloading", "translating", "pending"].includes(ch.status);
        const progressWidth = ch.progress || 0;
        
        return `
            <div class="chapter-row" data-id="${ch.id}">
                <div class="chapter-left" onclick="openReader(${ch.id})">
                    <span class="chapter-title-text">${ch.title}</span>
                    <div class="chapter-progress-bar">
                        <div class="chapter-progress-fill ${ch.status}" style="width: ${progressWidth}%"></div>
                    </div>
                </div>
                <div class="chapter-right">
                    <span class="chapter-status ${ch.status}">${translateStatus(ch.status)}</span>
                    ${!isProcessing && ch.status !== 'completed' ? `
                        <button class="btn-chapter-download" onclick="downloadChapter(${ch.id})" title="Télécharger">
                            <svg viewBox="0 0 24 24" width="22" height="22"><path fill="currentColor" d="M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M12,4A8,8 0 0,1 20,12A8,8 0 0,1 12,20A8,8 0 0,1 4,12A8,8 0 0,1 12,4M11,8V13H8L12,17L16,13H13V8H11Z"/></svg>
                        </button>
                    ` : ''}
                    <button class="btn-chapter-delete" onclick="deleteChapter(${ch.id})" title="Supprimer le chapitre">
                        <svg viewBox="0 0 24 24" width="20" height="20"><path fill="currentColor" d="M19,4H15.5L14.5,3H9.5L8.5,4H5V6H19M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19Z"/></svg>
                    </button>
                </div>
            </div>
        `;
    }).join('');
    
    showView('details');
}

// Lecteur Webtoon / Manga
function renderReader() {
    document.getElementById("reader-chapter-title").innerText = state.activeChapter.title;
    
    const container = document.getElementById("reader-images-container");
    container.innerHTML = "";
    
    if (state.pages.length === 0) {
        container.innerHTML = `
            <div class="loading-placeholder" style="padding: 100px 20px;">
                Ce chapitre n'est pas encore téléchargé.<br><br>
                <button class="btn btn-primary" onclick="downloadChapter(${state.activeChapter.id}); exitReader();">
                    Lancer le téléchargement & Traduction
                </button>
            </div>
        `;
        return;
    }
    
    // Récupérer le mode de lecture de la série active
    const activeSeries = state.series.find(s => s.id === state.activeSeriesId);
    const readingMode = activeSeries ? (activeSeries.reading_mode || 'vertical') : 'vertical';
    
    // Gérer l'icône du bouton de format de lecture dans la barre d'outils
    const toggleBtn = document.getElementById("btn-toggle-reading-mode");
    if (toggleBtn) {
        if (readingMode === 'vertical') {
            toggleBtn.innerHTML = `
                <svg viewBox="0 0 24 24" width="22" height="22">
                    <path fill="currentColor" d="M7,2H17A2,2 0 0,1 19,4V20A2,2 0 0,1 17,22H7A2,2 0 0,1 5,20V4A2,2 0 0,1 7,2M7,4V8H17V4H7M7,10V14H17V10H7M7,16V20H17V16H7Z"/>
                </svg>
            `;
            toggleBtn.title = "Format actuel : Webtoon (Défilement). Cliquer pour passer en mode Manga (Page par page)";
        } else {
            toggleBtn.innerHTML = `
                <svg viewBox="0 0 24 24" width="22" height="22">
                    <path fill="currentColor" d="M19,2H14V20H19A2,2 0 0,0 21,18V4A2,2 0 0,0 19,2M10,2H5A2,2 0 0,0 3,4V18A2,2 0 0,0 5,20H10V2M10,18H5V4H10V18M19,18H14V4H19V18Z"/>
                </svg>
            `;
            toggleBtn.title = "Format actuel : Manga (Page par page). Cliquer pour passer en mode Webtoon (Défilement)";
        }
    }
    
    if (readingMode === 'vertical') {
        // Mode défilement vertical classique (Webtoon)
        container.style.display = "block";
        container.style.padding = "0";
        
        state.pages.forEach(p => {
            const img = document.createElement("img");
            img.className = "webtoon-page";
            
            const cacheBuster = "?t=" + new Date().getTime();
            const baseSrc = state.voMode ? `${API_BASE}${p.original_url}` : (p.translated_url ? `${API_BASE}${p.translated_url}` : `${API_BASE}${p.original_url}`);
            img.src = baseSrc + cacheBuster;
            img.alt = `Page ${p.idx}`;
            img.loading = "lazy";
            
            img.onerror = () => {
                if (p.original_url) {
                    const fallbackSrc = `${API_BASE}${p.original_url}` + cacheBuster;
                    if (img.src !== fallbackSrc) {
                        img.src = fallbackSrc;
                    }
                }
            };
            
            container.appendChild(img);
        });
        
        document.getElementById("reader-progress-indicator").innerText = `Total : ${state.pages.length} pages`;
    } else {
        // Mode page par page (Manga traditionnel)
        container.style.display = "flex";
        container.style.justifyContent = "center";
        container.style.alignItems = "center";
        container.style.minHeight = "calc(100vh - 128px)";
        container.style.padding = "20px 0";
        container.style.position = "relative";
        
        if (state.currentPageIdx === undefined || state.currentPageIdx < 0 || state.currentPageIdx >= state.pages.length) {
            state.currentPageIdx = 0;
        }
        
        // Masquer l'édition de traduction en mode VO
        const btnEdit = document.getElementById("btn-edit-translation");
        if (btnEdit) {
            btnEdit.style.display = state.voMode ? "none" : "inline-flex";
        }
        
        const activeSeries = state.series.find(s => s.id === state.activeSeriesId);
        const direction = activeSeries ? (activeSeries.reading_direction || 'ltr') : 'ltr';
        
        if (state.doublePage && state.pages.length > 1) {
            // Double Page Layout
            const doubleContainer = document.createElement("div");
            doubleContainer.className = "double-page-container";
            
            const p1Idx = state.currentPageIdx;
            const p2Idx = state.currentPageIdx + 1;
            
            const p1 = state.pages[p1Idx];
            const p2 = p2Idx < state.pages.length ? state.pages[p2Idx] : null;
            
            const img1 = createPageImageElement(p1);
            const img2 = p2 ? createPageImageElement(p2) : null;
            
            if (direction === 'rtl') {
                if (img2) doubleContainer.appendChild(img2);
                doubleContainer.appendChild(img1);
            } else {
                doubleContainer.appendChild(img1);
                if (img2) doubleContainer.appendChild(img2);
            }
            
            const prevPageBtn = createChevronBtn("left", () => flipPage(direction === 'rtl' ? (img2 ? 2 : 1) : -1));
            const nextPageBtn = createChevronBtn("right", () => flipPage(direction === 'rtl' ? -1 : (img2 ? 2 : 1)));
            
            container.appendChild(prevPageBtn);
            container.appendChild(doubleContainer);
            container.appendChild(nextPageBtn);
            
            const pagesText = img2 ? `Pages ${p1Idx + 1}-${p2Idx + 1} / ${state.pages.length}` : `Page ${p1Idx + 1} / ${state.pages.length}`;
            document.getElementById("reader-progress-indicator").innerText = pagesText;
        } else {
            // Single Page Layout
            const p = state.pages[state.currentPageIdx];
            const img = createPageImageElement(p);
            
            const prevPageBtn = createChevronBtn("left", () => flipPage(direction === 'rtl' ? 1 : -1));
            const nextPageBtn = createChevronBtn("right", () => flipPage(direction === 'rtl' ? -1 : 1));
            
            container.appendChild(prevPageBtn);
            container.appendChild(img);
            container.appendChild(nextPageBtn);
            
            document.getElementById("reader-progress-indicator").innerText = `Page ${state.currentPageIdx + 1} / ${state.pages.length}`;
        }
    }
    
    // Gérer les boutons de navigation Chapitre Suivant / Précédent
    updateReaderNavigationButtons();
}

function updateReaderNavigationButtons() {
    const chapters = state.series.find(s => s.id === state.activeSeriesId)?.chapters || [];
    const currentIdx = state.activeChapter.idx;
    
    const prevBtn = document.getElementById("btn-prev-chap");
    const nextBtn = document.getElementById("btn-next-chap");
    
    // On doit récupérer la liste complète des chapitres de la série active
    // pour naviguer intelligemment. On fait une requête rapide au besoin, 
    // mais on suppose qu'ils sont préchargés dans la structure si on a ouvert les détails.
}

// ==========================================
// ACTIONS & CONTROLES GHOST UI DU LECTEUR
// ==========================================

function toggleReaderControls() {
    setReaderControlsVisible(!state.controlsVisible);
}

function setReaderControlsVisible(visible) {
    state.controlsVisible = visible;
    const topBar = document.getElementById("reader-top-bar");
    const bottomBar = document.getElementById("reader-bottom-bar");
    
    if (visible) {
        topBar.classList.remove("hidden");
        bottomBar.classList.remove("hidden");
    } else {
        topBar.classList.add("hidden");
        bottomBar.classList.add("hidden");
    }
}

// Défilement automatique Ghost UI : cacher les contrôles lors d'un scroll vers le bas
function handleReaderScroll() {
    const container = document.getElementById("reader-images-container");
    const st = container.scrollTop;
    
    // Détecter direction
    if (st > state.lastScrollTop && st > 60) {
        // Scroll vers le bas -> Cacher contrôles
        setReaderControlsVisible(false);
    } else if (st < state.lastScrollTop) {
        // Scroll vers le haut -> Afficher contrôles
        setReaderControlsVisible(true);
    }
    state.lastScrollTop = st <= 0 ? 0 : st;
    
    // Sauvegarder la progression de défilement Y
    saveProgress(st);
    
    // Mettre à jour l'indicateur de progression (estimé à partir des pages dans le viewport)
    updatePageIndicator(container, st);
}

function updatePageIndicator(container, scrollTop) {
    const pages = container.querySelectorAll(".webtoon-page");
    if (pages.length === 0) return;
    
    let activePageIdx = 1;
    let accumulatedHeight = 0;
    
    for (let i = 0; i < pages.length; i++) {
        accumulatedHeight += pages[i].clientHeight;
        if (scrollTop < accumulatedHeight) {
            activePageIdx = i + 1;
            break;
        }
    }
    
    document.getElementById("reader-progress-indicator").innerText = `Page ${activePageIdx}/${pages.length}`;
}

// Zoom : Manuel (Slider)
function handleZoomSlider() {
    const slider = document.getElementById("slider-zoom");
    applyZoom(parseInt(slider.value));
}

function applyZoom(level) {
    state.zoomLevel = level;
    document.getElementById("slider-zoom").value = level;
    document.getElementById("txt-zoom-val").innerText = `${level}%`;
    
    const container = document.getElementById("reader-images-container");
    // Appliquer le zoom par transform scale sur le container d'images
    const scale = level / 100;
    container.style.transform = `scale(${scale})`;
    container.style.width = `${100 / scale}%`;
}

function resetZoom() {
    applyZoom(100);
}

function toggleQuickZoom() {
    if (state.zoomLevel > 100) {
        applyZoom(100);
    } else {
        applyZoom(180);
    }
}

// Gérer le Pinch-To-Zoom tactile sur mobile
function setupPinchToZoom(element) {
    let touchStartDist = 0;
    let startZoom = 100;
    
    element.addEventListener("touchstart", (e) => {
        if (e.touches.length === 2) {
            touchStartDist = getTouchDistance(e.touches[0], e.touches[1]);
            startZoom = state.zoomLevel;
        }
    });
    
    element.addEventListener("touchmove", (e) => {
        if (e.touches.length === 2 && touchStartDist > 0) {
            e.preventDefault();
            const currentDist = getTouchDistance(e.touches[0], e.touches[1]);
            const scaleFactor = currentDist / touchStartDist;
            let targetZoom = Math.min(300, Math.max(100, startZoom * scaleFactor));
            applyZoom(Math.round(targetZoom));
        }
    });
    
    element.addEventListener("touchend", () => {
        touchStartDist = 0;
    });
}

function getTouchDistance(touch1, touch2) {
    return Math.hypot(touch2.clientX - touch1.clientX, touch2.clientY - touch1.clientY);
}

// Changement de couleur de fond (Noir/Blanc)
function toggleReaderTheme() {
    const nextTheme = state.theme === 'dark' ? 'light' : 'dark';
    applyReaderTheme(nextTheme);
}

function applyReaderTheme(theme) {
    state.theme = theme;
    const reader = document.getElementById("view-reader");
    const icon = document.getElementById("theme-icon");
    
    if (theme === 'dark') {
        reader.className = "view reader-view-mode active bg-dark";
        document.body.classList.add("dark-theme");
        document.body.classList.remove("light-theme");
        icon.innerHTML = `<path fill="currentColor" d="M12,18C11.11,18 10.26,17.8 9.5,17.45C11.56,16.5 13,14.42 13,12C13,9.58 11.56,7.5 9.5,6.55C10.26,6.2 11.11,6 12,6A6,6 0 0,1 18,12A6,6 0 0,1 12,18M20,8.69V4H15.31L12,0.69L8.69,4H4V8.69L0.69,12L4,15.31V20H8.69L12,23.31L15.31,20H20V15.31L23.31,12L20,8.69Z"/>`;
    } else {
        reader.className = "view reader-view-mode active bg-light";
        document.body.classList.add("light-theme");
        document.body.classList.remove("dark-theme");
        icon.innerHTML = `<path fill="currentColor" d="M12,9C10.35,9 9,10.35 9,12C9,13.65 10.35,15 12,15C13.65,15 15,13.65 15,12C15,10.35 13.65,9 12,9M12,17C9.24,17 7,14.76 7,12C7,9.24 9.24,7 12,7C14.76,7 17,9.24 17,12C17,14.76 14.76,17 12,17M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M12,20A8,8 0 0,1 4,12A8,8 0 0,1 12,4A8,8 0 0,1 20,12A8,8 0 0,1 12,20Z"/>`;
    }
}

// Navigation Chapitres (Suivant/Précédent)
async function navigateChapter(direction) {
    if (!state.activeSeriesId || !state.activeChapter) return;
    
    // Aller chercher la liste des chapitres de cette série
    try {
        const response = await fetch(`${API_BASE}/api/series/${state.activeSeriesId}`);
        if (!response.ok) return;
        const data = await response.json();
        
        const currentIdx = state.activeChapter.idx;
        const targetIdx = currentIdx + direction;
        
        const targetCh = data.chapters.find(ch => ch.idx === targetIdx);
        if (targetCh) {
            // Ouvrir le chapitre cible
            openReader(targetCh.id);
        } else {
            alert(direction > 0 ? "Vous avez atteint le dernier chapitre !" : "Vous êtes sur le premier chapitre !");
        }
    } catch (e) {
        console.error("navigateChapter error:", e);
    }
}

function exitReader() {
    showView('details');
    if (state.activeSeriesId) {
        fetchSeriesDetails(state.activeSeriesId);
    }
}

// Plein Écran
function toggleFullscreen() {
    const doc = window.document;
    const docEl = doc.documentElement;
    
    const requestFullScreen = docEl.requestFullscreen || docEl.mozRequestFullScreen || docEl.webkitRequestFullScreen || docEl.msRequestFullscreen;
    const cancelFullScreen = doc.exitFullscreen || doc.mozCancelFullScreen || doc.webkitExitFullscreen || doc.msExitFullscreen;
    
    if (!doc.fullscreenElement && !doc.mozFullScreenElement && !doc.webkitFullscreenElement && !doc.msFullscreenElement) {
        requestFullScreen.call(docEl);
    } else {
        cancelFullScreen.call(doc);
    }
}

function exitFullscreenMode() {
    const doc = window.document;
    const cancelFullScreen = doc.exitFullscreen || doc.mozCancelFullScreen || doc.webkitExitFullscreen || doc.msExitFullscreen;
    if (doc.fullscreenElement || doc.mozFullScreenElement || doc.webkitFullscreenElement || doc.msFullscreenElement) {
        cancelFullScreen.call(doc);
    }
}

// ==========================================
// UTILITAIRES DE TEXTE / TRADUCTION
// ==========================================
function translateStatus(status) {
    const list = {
        'idle': 'En attente',
        'pending': 'En file d\'attente',
        'downloading': 'Téléchargement',
        'translating': 'Traduction IA',
        'completed': 'Prêt à lire',
        'failed': 'Échoué'
    };
    return list[status] || status;
}

// ==========================================
// COLLECTIONS & SUPPRESSION DE CHAPITRE
// ==========================================

// Supprimer un chapitre
async function deleteChapter(chapterId) {
    if (!confirm("Voulez-vous vraiment supprimer ce chapitre et ses images de l'appareil ?")) {
        return;
    }
    
    try {
        const response = await apiFetch(`${API_BASE}/api/chapters/${chapterId}`, {
            method: "DELETE"
        });
        if (!response.ok) throw new Error("Erreur lors de la suppression");
        
        // Rafraîchir
        if (state.activeSeriesId) {
            fetchSeriesDetails(state.activeSeriesId);
        }
    } catch (e) {
        alert(e.message);
    }
}

// Charger les collections
async function fetchCollections(silent = false) {
    try {
        const response = await apiFetch(`${API_BASE}/api/collections`);
        if (!response.ok) throw new Error("Erreur de chargement des collections");
        state.collections = await response.json();
        renderCollectionsTabs();
    } catch (e) {
        console.error("fetchCollections failed:", e);
    }
}

// Dessiner les onglets des collections
function renderCollectionsTabs() {
    const tabsContainer = document.getElementById("collections-tabs");
    if (!tabsContainer) return;
    
    let html = `<span class="tab-item ${state.activeCollectionId === 'all' ? 'active' : ''}" data-id="all" onclick="toggleCollectionFilter('all')">Toutes</span>`;
    
    state.collections.forEach(col => {
        const isActive = state.activeCollectionId == col.id;
        html += `
            <span class="tab-item ${isActive ? 'active' : ''}" data-id="${col.id}" onclick="toggleCollectionFilter(${col.id})">
                ${col.name}
                <button class="btn-delete-tab" onclick="event.stopPropagation(); handleDeleteCollection(${col.id}, '${col.name}')" title="Supprimer la collection">
                    <svg viewBox="0 0 24 24" width="12" height="12"><path fill="currentColor" d="M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z"/></svg>
                </button>
            </span>
        `;
    });
    
    tabsContainer.innerHTML = html;
    
    // Gérer l'affichage du bouton de suppression globale de la collection active
    const deleteActiveBtn = document.getElementById("btn-delete-active-collection");
    if (deleteActiveBtn) {
        if (state.activeCollectionId !== 'all') {
            deleteActiveBtn.style.display = "inline-flex";
        } else {
            deleteActiveBtn.style.display = "none";
        }
    }
}

// Créer une collection
async function handleCreateCollection() {
    const name = prompt("Entrez le nom de la nouvelle collection / genre :");
    if (!name || !name.trim()) return;
    
    try {
        const response = await apiFetch(`${API_BASE}/api/collections`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: name.trim() })
        });
        
        if (!response.ok) {
            const err = await response.json();
            throw new Error(err.detail || "Erreur de création");
        }
        
        await fetchCollections();
    } catch (e) {
        alert(e.message);
    }
}

// Supprimer une collection
async function handleDeleteCollection(colId, colName) {
    if (!confirm(`Voulez-vous supprimer la collection "${colName}" ? (Les séries associées ne seront pas supprimées)`)) {
        return;
    }
    
    try {
        const response = await apiFetch(`${API_BASE}/api/collections/${colId}`, {
            method: "DELETE"
        });
        if (!response.ok) throw new Error("Erreur de suppression");
        
        if (state.activeCollectionId == colId) {
            state.activeCollectionId = 'all';
        }
        
        await fetchCollections();
        renderDashboard();
    } catch (e) {
        alert(e.message);
    }
}

// Basculer le filtre de collection
function toggleCollectionFilter(colId) {
    state.activeCollectionId = colId;
    renderCollectionsTabs();
    renderDashboard();
}

// Gérer le changement d'état d'une case à cocher de collection
async function handleCollectionCheckboxChange(colId, seriesId, checked) {
    try {
        const method = checked ? "POST" : "DELETE";
        const url = checked 
            ? `${API_BASE}/api/collections/${colId}/series`
            : `${API_BASE}/api/collections/${colId}/series/${seriesId}`;
            
        const options = { method };
        if (checked) {
            options.headers = { "Content-Type": "application/json" };
            options.body = JSON.stringify({ series_id: seriesId });
        }
        
        const response = await apiFetch(url, options);
        if (!response.ok) throw new Error("Erreur de mise à jour de la collection");
        
        // Mettre à jour silencieusement l'état local
        const col = state.collections.find(c => c.id == colId);
        if (col) {
            if (checked) {
                if (!col.series_ids.includes(seriesId)) col.series_ids.push(seriesId);
            } else {
                col.series_ids = col.series_ids.filter(id => id != seriesId);
            }
        }
        
        // Feedback visuel sur le label
        const label = document.getElementById(`label-col-${colId}`);
        if (label) {
            if (checked) label.classList.add("selected");
            else label.classList.remove("selected");
        }
    } catch (e) {
        alert(e.message);
    }
}

// Gérer la suppression de la collection actuellement filtrée
async function handleDeleteActiveCollection() {
    if (state.activeCollectionId === 'all') return;
    const col = state.collections.find(c => c.id == state.activeCollectionId);
    if (!col) return;
    await handleDeleteCollection(col.id, col.name);
}

// Supprimer la série en cours
async function handleDeleteActiveSeries() {
    if (!state.activeSeriesId) return;
    const title = document.getElementById("detail-title").innerText;
    if (!confirm(`Voulez-vous vraiment supprimer la série "${title}" de votre bibliothèque ?\n(Cela effacera également son historique et ses chapitres si aucun autre utilisateur ne la possède)`)) {
        return;
    }
    
    try {
        const response = await apiFetch(`${API_BASE}/api/series/${state.activeSeriesId}`, {
            method: "DELETE"
        });
        if (!response.ok) throw new Error("Erreur de suppression de la série");
        
        state.activeSeriesId = null;
        showView("dashboard");
        await fetchSeries();
    } catch (e) {
        alert(e.message);
    }
}

// Basculer le format de lecture (Webtoon <=> Manga)
async function toggleReadingFormat() {
    const activeSeries = state.series.find(s => s.id === state.activeSeriesId);
    if (!activeSeries) return;
    
    const newMode = (activeSeries.reading_mode || 'vertical') === 'vertical' ? 'page' : 'vertical';
    
    try {
        const response = await apiFetch(`${API_BASE}/api/series/${activeSeries.id}/reading-mode`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ reading_mode: newMode })
        });
        if (!response.ok) throw new Error("Erreur de mise à jour");
        
        activeSeries.reading_mode = newMode;
        
        // Reset current page index
        state.currentPageIdx = 0;
        
        // Redessiner le lecteur
        renderReader();
        
        // Synchroniser le sélecteur de la page de détails s'il existe
        const selectMode = document.getElementById("select-reading-mode");
        if (selectMode) selectMode.value = newMode;
        
    } catch (err) {
        alert(err.message);
    }
}

// Tourner les pages en mode Manga
function flipPage(direction) {
    if (!state.pages || state.pages.length === 0) return;
    
    const newIdx = state.currentPageIdx + direction;
    if (newIdx >= 0 && newIdx < state.pages.length) {
        state.currentPageIdx = newIdx;
        renderReader();
        // Sauvegarder la progression avec l'index de page comme scroll_y
        saveProgress(state.currentPageIdx);
    } else if (newIdx >= state.pages.length) {
        // Aller au chapitre suivant
        navigateChapter(1);
    } else if (newIdx < 0) {
        // Aller au chapitre précédent
        navigateChapter(-1);
    }
}

// Créer un élément image pour le mode page
function createPageImageElement(p) {
    const img = document.createElement("img");
    img.style.maxWidth = "100%";
    img.style.maxHeight = "calc(100vh - 168px)";
    img.style.objectFit = "contain";
    img.style.cursor = "pointer";
    
    const cacheBuster = "?t=" + new Date().getTime();
    const baseSrc = state.voMode ? `${API_BASE}${p.original_url}` : (p.translated_url ? `${API_BASE}${p.translated_url}` : `${API_BASE}${p.original_url}`);
    img.src = baseSrc + cacheBuster;
    img.alt = `Page ${p.idx}`;
    img.onerror = () => {
        if (p.original_url) {
            img.src = `${API_BASE}${p.original_url}` + cacheBuster;
        }
    };
    
    img.onclick = (e) => {
        const rect = img.getBoundingClientRect();
        const clickX = e.clientX - rect.left;
        const activeSeries = state.series.find(s => s.id === state.activeSeriesId);
        const direction = activeSeries ? (activeSeries.reading_direction || 'ltr') : 'ltr';
        
        const step = state.doublePage ? 2 : 1;
        if (clickX > rect.width / 2) {
            flipPage(direction === 'rtl' ? -step : step);
        } else {
            flipPage(direction === 'rtl' ? step : -step);
        }
    };
    return img;
}

// Créer les boutons de navigation latéraux
function createChevronBtn(side, onClick) {
    const btn = document.createElement("button");
    btn.className = `reader-page-nav ${side}`;
    btn.innerHTML = side === 'left' 
        ? `<svg viewBox="0 0 24 24" width="36" height="36"><path fill="currentColor" d="M15.41,16.58L10.83,12L15.41,7.41L14,6L8,12L14,18L15.41,16.58Z"/></svg>`
        : `<svg viewBox="0 0 24 24" width="36" height="36"><path fill="currentColor" d="M8.59,16.58L13.17,12L8.59,7.41L10,6L16,12L10,18L8.59,16.58Z"/></svg>`;
    btn.onclick = (e) => {
        e.stopPropagation();
        onClick();
    };
    return btn;
}

// Basculer VO / VF
function toggleVOVF() {
    state.voMode = !state.voMode;
    const btn = document.getElementById("btn-toggle-vovf");
    if (state.voMode) {
        btn.classList.add("active-vo");
        btn.classList.remove("active-vf");
        btn.querySelector("span").innerText = "VO";
    } else {
        btn.classList.remove("active-vo");
        btn.classList.add("active-vf");
        btn.querySelector("span").innerText = "VF";
    }
    renderReader();
}

// Gérer les Paramètres de lecture
function openReaderSettings() {
    const activeSeries = state.series.find(s => s.id === state.activeSeriesId);
    if (!activeSeries) return;
    
    document.getElementById("select-settings-reading-mode").value = activeSeries.reading_mode || 'vertical';
    document.getElementById("select-settings-reading-direction").value = activeSeries.reading_direction || 'ltr';
    document.getElementById("chk-settings-double-page").checked = state.doublePage;
    document.getElementById("select-settings-font").value = activeSeries.font_family || 'comic';
    
    toggleDirectionGroup();
    document.getElementById("select-settings-reading-mode").onchange = toggleDirectionGroup;
    
    document.getElementById("modal-reader-settings").style.display = "flex";
}

function toggleDirectionGroup() {
    const mode = document.getElementById("select-settings-reading-mode").value;
    const directionGroup = document.getElementById("settings-direction-group");
    if (mode === 'page') {
        directionGroup.style.display = "block";
    } else {
        directionGroup.style.display = "none";
    }
}

function closeReaderSettings() {
    document.getElementById("modal-reader-settings").style.display = "none";
}

async function saveReaderSettings() {
    const activeSeries = state.series.find(s => s.id === state.activeSeriesId);
    if (!activeSeries) return;
    
    const newMode = document.getElementById("select-settings-reading-mode").value;
    const newDirection = document.getElementById("select-settings-reading-direction").value;
    const newFont = document.getElementById("select-settings-font").value;
    state.doublePage = document.getElementById("chk-settings-double-page").checked;
    
    try {
        if (newMode !== activeSeries.reading_mode) {
            await apiFetch(`${API_BASE}/api/series/${activeSeries.id}/reading-mode`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ reading_mode: newMode })
            });
            activeSeries.reading_mode = newMode;
            state.currentPageIdx = 0;
        }
        
        await apiFetch(`${API_BASE}/api/series/${activeSeries.id}/reading-direction`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ reading_direction: newDirection })
        });
        activeSeries.reading_direction = newDirection;
        
        await apiFetch(`${API_BASE}/api/series/${activeSeries.id}/font-family`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ font_family: newFont })
        });
        activeSeries.font_family = newFont;
        
        closeReaderSettings();
        renderReader();
        
        const selectMode = document.getElementById("select-reading-mode");
        if (selectMode) selectMode.value = newMode;
    } catch (err) {
        alert("Erreur : " + err.message);
    }
}

// Gérer l'Édition interactive des textes
let currentEditPageId = null;

async function openEditTranslation() {
    if (!state.pages || state.pages.length === 0) return;
    const page = state.pages[state.currentPageIdx];
    if (!page) return;
    
    currentEditPageId = page.id;
    const fieldsContainer = document.getElementById("edit-translation-fields");
    fieldsContainer.innerHTML = "<p style='text-align:center;'>Chargement des textes...</p>";
    
    document.getElementById("modal-edit-translation").style.display = "flex";
    
    try {
        const res = await apiFetch(`${API_BASE}/api/pages/${page.id}/regions`);
        const data = await res.json();
        
        if (!data.success) throw new Error("Impossible de charger les textes.");
        
        const regions = data.text_regions;
        if (!regions || regions.length === 0) {
            fieldsContainer.innerHTML = "<p style='text-align:center;color:var(--text-muted);'>Aucun texte détecté sur cette page.</p>";
            return;
        }
        
        fieldsContainer.innerHTML = "";
        regions.forEach(r => {
            const row = document.createElement("div");
            row.className = "translation-edit-row";
            
            const label = document.createElement("label");
            label.innerText = `Bloc #${r.id} (Original : "${r.text}")`;
            
            const textarea = document.createElement("textarea");
            textarea.id = `edit-region-${r.id}`;
            textarea.value = r.translated_text || r.text;
            textarea.dataset.regionData = JSON.stringify(r);
            
            row.appendChild(label);
            row.appendChild(textarea);
            fieldsContainer.appendChild(row);
        });
    } catch (err) {
        fieldsContainer.innerHTML = `<p style='color:var(--accent-red);text-align:center;'>Erreur : ${err.message}</p>`;
    }
}

function closeEditTranslation() {
    document.getElementById("modal-edit-translation").style.display = "none";
}

async function saveTranslation() {
    if (!currentEditPageId) return;
    
    const textareas = document.querySelectorAll("#edit-translation-fields textarea");
    const updatedRegions = [];
    
    textareas.forEach(ta => {
        const region = JSON.parse(ta.dataset.regionData);
        region.translated_text = ta.value;
        updatedRegions.push(region);
    });
    
    const btn = document.getElementById("btn-save-translation");
    const originalHtml = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = "<span>Régénération...</span>";
    
    try {
        const response = await apiFetch(`${API_BASE}/api/pages/${currentEditPageId}/regions`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text_regions: updatedRegions })
        });
        
        if (!response.ok) throw new Error("Erreur de rendu.");
        
        const localPage = state.pages.find(p => p.id === currentEditPageId);
        if (localPage) {
            localPage.text_regions = updatedRegions;
        }
        
        closeEditTranslation();
        renderReader();
    } catch (err) {
        alert("Erreur de sauvegarde : " + err.message);
    } finally {
        btn.disabled = false;
        btn.innerHTML = originalHtml;
    }
}

// Gérer le choix du mode d'hébergement
function openCloudSetup() {
    const activeMode = localStorage.getItem("hosting_mode") || "local";
    document.getElementById("select-active-hosting-mode").value = activeMode;
    document.getElementById("modal-cloud-setup").style.display = "flex";
}

function closeCloudSetup() {
    document.getElementById("modal-cloud-setup").style.display = "none";
}

function saveCloudSetup() {
    const selectedMode = document.getElementById("select-active-hosting-mode").value;
    localStorage.setItem("hosting_mode", selectedMode);
    closeCloudSetup();
    
    let message = "";
    if (selectedMode === "local") {
        message = "Mode d'Hébergement configuré sur : Local (Sur votre PC actuel). Les scans resteront sur ce disque.";
    } else if (selectedMode === "fly") {
        message = "Mode d'Hébergement configuré sur : Cloud Persistant (Fly.io). Vos scans resteront sauvegardés 24h/24 en ligne.";
    } else {
        message = "Mode d'Hébergement configuré sur : Cloud Éphémère (Render.com). Vos scans seront réinitialisés à chaque redémarrage.";
    }
    
    alert(message);
}
