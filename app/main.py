import os

import requests
from fastapi import FastAPI, HTTPException

DOCKER = os.environ.get("DOCKER_API_URL", "http://127.0.0.1:2375")
ETIQUETTE = "adminapi.managed"
TIMEOUT = 10

session = requests.Session()

app = FastAPI(
    title="API d'administration de conteneurs",
    description="Pilote les conteneurs Docker étiquetés adminapi.managed=true "
                "et répercute leur état dans NetBox.",
    version="1.0.0",
)


def vers_contrat(c):
    """Transforme un conteneur de la liste Docker au format du contrat."""
    return {
        "id": c["Id"],
        "name": c["Names"][0].lstrip("/"),
        "image": c["Image"],
        "state": c["State"],
    }

def lire_conteneur_gere(identifiant):
    """Renvoie le détail Docker du conteneur, ou lève 404 s'il est inconnu ou non géré."""
    reponse = session.get(f"{DOCKER}/containers/{identifiant}/json", timeout=TIMEOUT)
    if reponse.status_code == 404:
        raise HTTPException(status_code=404, detail="Conteneur inconnu")
    reponse.raise_for_status()
    detail = reponse.json()

    labels = detail["Config"]["Labels"] or {}     # Labels peut valoir None
    if labels.get(ETIQUETTE) != "true":
        raise HTTPException(status_code=404, detail="Conteneur inconnu")
    return detail

@app.get("/health", tags=["supervision"], summary="Vérifie que l'API répond")
def sante():
    return {"status": "ok"}


@app.get("/containers", tags=["conteneurs"], summary="Liste les conteneurs gérés")
def lister():
    reponse = session.get(
        f"{DOCKER}/containers/json",
        params={
            "all": "true",                                    # aussi les conteneurs arrêtés
            "filters": f'{{"label": ["{ETIQUETTE}=true"]}}',  # seulement les étiquetés
        },
        timeout=TIMEOUT,
    )
    reponse.raise_for_status()
    return [vers_contrat(c) for c in reponse.json()]

@app.get("/containers/{identifiant}", tags=["conteneurs"], summary="Détail d'un conteneur géré")
def lire(identifiant: str):
    detail = lire_conteneur_gere(identifiant)
    return {
        "id": detail["Id"],
        "name": detail["Name"].lstrip("/"),
        "image": detail["Config"]["Image"],
        "state": detail["State"]["Status"],
    }