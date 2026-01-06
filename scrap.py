import requests
import pandas as pd
import folium
from folium.plugins import MarkerCluster
import io
import time
import json
import numpy as np
import webbrowser
import os

# --- CONFIGURATION ---
# Identité navigateur pour éviter les blocages
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
}
URL_OFFICIELLE_CSV = "https://autoecoles.securite-routiere.gouv.fr/sites/default/files/certified-schools/auto-ecoles.csv"
# URL d'un fichier GeoJSON des départements français (nécessaire pour la 2ème carte)
URL_GEOJSON_DEPARTEMENTS = "https://france-geojson.gregoiredavid.fr/repo/departements.geojson"


# ==============================================================================
# FONCTIONS UTILITAIRES (Téléchargement et Géocodage)
# ==============================================================================

def telecharger_donnees_officielles():
    print("Téléchargement des données officielles...")
    try:
        r = requests.get(URL_OFFICIELLE_CSV, headers=HEADERS, timeout=15)
        r.raise_for_status()
        # Lecture avec gestion des guillemets et séparateur ','
        df = pd.read_csv(io.BytesIO(r.content), sep=',', quotechar='"', on_bad_lines='skip', encoding='utf-8')
        # Nettoyage des noms de colonnes
        df.columns = [c.replace('"', '').strip() for c in df.columns]
        return df
    except Exception as e:
        print(f"Erreur critique de téléchargement : {e}")
        return pd.DataFrame()

def obtenir_gps_via_api(adresse, codepostal, ville):
    """ Interroge l'API Adresse pour obtenir les coordonnées GPS """
    if pd.isna(adresse) or pd.isna(ville): return None, None
    query = f"{str(adresse)} {str(codepostal)} {str(ville)}"
    url_api = "https://api-adresse.data.gouv.fr/search/"
    params = {'q': query, 'limit': 1}
    try:
        r = requests.get(url_api, params=params, timeout=3)
        data = r.json()
        if data['features']:
            coords = data['features'][0]['geometry']['coordinates']
            return coords[1], coords[0] # Renvoie (Lat, Lon)
    except: pass
    return None, None


# ==============================================================================
# CARTE 1 : CARTE À POINTS (AUTO-ÉCOLES) CORRIGÉE
# ==============================================================================

def generer_carte_points_corrigee(df_complete):
    print("\n--- GÉNÉRATION CARTE 1 : POINTS AUTO-ÉCOLES ---")
    if df_complete.empty: return

    # 1. Filtrage et Préparation
    col_cp = next((c for c in df_complete.columns if 'codepostal' in c or 'cp' in c), None)
    col_taux = next((c for c in df_complete.columns if 'taux' in c and 'b_' in c), None)
    col_nom = next((c for c in df_complete.columns if 'raison' in c or 'nom' in c), None)

    if not col_cp or not col_taux:
        print("Colonnes nécessaires manquantes pour la carte à points.")
        return

    # On filtre sur une zone (ex: Niort 79000 et alentours) pour l'exemple
    df_filtre = df_complete[df_complete[col_cp].astype(str).str.startswith('790')].copy()
    
    # LIMITATION POUR LE TEST (à retirer pour le projet final)
    df_filtre = df_filtre.head(30) 
    print(f"Traitement de {len(df_filtre)} auto-écoles pour la carte à points...")

    # 2. Géocodage
    lats, lons = [], []
    for idx, row in df_filtre.iterrows():
        lat, lon = obtenir_gps_via_api(row.get('aue_adresse'), row.get(col_cp), row.get('aue_commune'))
        lats.append(lat)
        lons.append(lon)
        time.sleep(0.05) # Petite pause pour l'API
    
    df_filtre['latitude'] = lats
    df_filtre['longitude'] = lons
    df_finale = df_filtre.dropna(subset=['latitude', 'longitude'])

    # 3. Création de la carte avec calcul corrigé du taux
    carte = folium.Map(location=[46.3237, -0.4648], zoom_start=12)
    marker_cluster = MarkerCluster().add_to(carte)

    for idx, row in df_finale.iterrows():
        nom = row.get(col_nom, 'Inconnu')
        raw_taux = row.get(col_taux)
        
        # --- CORRECTION DEMANDÉE : Taux * 100 et arrondi à 2 décimales ---
        try:
            # On remplace la virgule éventuelle par un point et on convertit en float
            taux_val = float(str(raw_taux).replace(',', '.'))
            # On multiplie par 100 et on arrondit
            taux_formatte = round(taux_val * 100, 2)
            taux_str = f"{taux_formatte} %"
            
            # Couleur selon le taux (orange si < 50%)
            couleur = 'orange' if taux_formatte < 50 else 'green'
        except:
            taux_str = "N/A"
            couleur = 'gray'
        # ----------------------------------------------------------------

        popup_html = f"<b>{nom}</b><br>Taux Permis B: {taux_str}"
        folium.Marker(
            location=[row['latitude'], row['longitude']],
            popup=popup_html,
            icon=folium.Icon(color=couleur, icon='car', prefix='fa')
        ).add_to(marker_cluster)

    nom_fichier1 = "Info3_Carte1_Points_Corrigee.html"
    carte.save(nom_fichier1)
    print(f"[OK] Carte 1 générée : {nom_fichier1}")


# ==============================================================================
# CARTE 2 : CARTE DES DÉPARTEMENTS (STYLE IMAGE FOURNIE)
# ==============================================================================

def generer_carte_departements_style_image(df_complete):
    print("\n--- GÉNÉRATION CARTE 2 : DÉPARTEMENTS (STYLE IMAGE) ---")
    if df_complete.empty: return

    # 1. Préparation des données : Calculer la moyenne par département
    col_cp = next((c for c in df_complete.columns if 'codepostal' in c or 'cp' in c), None)
    col_taux = next((c for c in df_complete.columns if 'taux' in c and 'b_' in c), None)

    if not col_cp or not col_taux: return

    # Création d'une colonne 'code_dpt' (les 2 premiers chiffres du CP)
    df_complete['code_dpt'] = df_complete[col_cp].astype(str).str[:2]
    
    # Conversion du taux en numérique pour le calcul
    df_complete['taux_num'] = pd.to_numeric(df_complete[col_taux].astype(str).str.replace(',','.'), errors='coerce')
    
    # Calcul de la moyenne par département
    print("Calcul des moyennes par département...")
    df_agg = df_complete.groupby('code_dpt')['taux_num'].mean().reset_index()
    
    # --- CORRECTION : Mise en forme du taux moyen (*100 et arrondi) ---
    df_agg['taux_moyen_str'] = (round(df_agg['taux_num'] * 100, 2)).astype(str) + '%'
    # On crée un dictionnaire pour accès rapide : { '79': '65.34%', '86': '...' }
    dict_taux_dpt = pd.Series(df_agg.taux_moyen_str.values, index=df_agg.code_dpt).to_dict()


    # 2. Récupération du GeoJSON des départements
    print("Récupération des frontières des départements (GeoJSON)...")
    try:
        r_geo = requests.get(URL_GEOJSON_DEPARTEMENTS)
        geo_data = r_geo.json()
    except Exception as e:
        print(f"Erreur récupération GeoJSON : {e}")
        return

    # 3. Injection des données calculées DANS le GeoJSON
    # C'est l'astuce pour afficher nos données calculées dans les popups du GeoJSON
    for feature in geo_data['features']:
        # Le code département se trouve usually dans properties -> code
        code_dpt_geo = feature['properties']['code']
        # On cherche le taux correspondant dans notre dictionnaire
        taux_dpt = dict_taux_dpt.get(code_dpt_geo, 'N/A')
        # On l'ajoute aux propriétés du GeoJSON pour le tooltip
        feature['properties']['taux_moyen_calcule'] = taux_dpt


    # 4. Création de la carte "Style Image"
    carte_dpt = folium.Map(location=[46.5, 2.5], zoom_start=6) # Centrée sur la France

    # Définition du style (Bleu uniforme comme sur l'image)
    style_bleu_uniforme = lambda x: {
        'fillColor': '#4a80f5', # Le bleu de l'image approx.
        'color': '#333333',     # Couleur des bordures
        'weight': 1,            # Epaisseur des bordures
        'fillOpacity': 0.6      # Transparence
    }

    # Ajout de la couche GeoJSON avec style et tooltip
    folium.GeoJson(
        geo_data,
        name='Départements',
        style_function=style_bleu_uniforme,
        tooltip=folium.GeoJsonTooltip(
            # On utilise les champs du GeoJSON + celui qu'on vient d'ajouter
            fields=['code', 'nom', 'taux_moyen_calcule'],
            aliases=['Code:', 'Nom:', 'Taux Moyen (Permis B):'],
            localize=True,
            sticky=False # Le tooltip suit la souris ou non
        )
    ).add_to(carte_dpt)

    nom_fichier2 = "Info3_Carte2_Departements_StyleImage.html"
    carte_dpt.save(nom_fichier2)
    print(f"[OK] Carte 2 générée : {nom_fichier2}")


# ==============================================================================
# MAIN
# ==============================================================================

if __name__ == "__main__":
    # 1. On télécharge les données
    df_global = telecharger_donnees_officielles()
    
    # 2. Génération des cartes
    generer_carte_points_corrigee(df_global)
    generer_carte_departements_style_image(df_global)

    # --- AJOUT : OUVERTURE AUTOMATIQUE ---
    print("\nOuverture des cartes dans le navigateur...")
    
    # On récupère le chemin absolu du dossier courant
    cwd = os.getcwd()
    
    # Noms des fichiers (doivent correspondre à ceux définis dans vos fonctions)
    fichier1 = "Info3_Carte1_Points_Corrigee.html"
    fichier2 = "Info3_Carte2_Departements_StyleImage.html"
    
    # Ouverture
    webbrowser.open('file://' + os.path.join(cwd, fichier1))
    # Petite pause pour ne pas tout ouvrir en même temps si le navigateur est lent
    time.sleep(1) 
    webbrowser.open('file://' + os.path.join(cwd, fichier2))