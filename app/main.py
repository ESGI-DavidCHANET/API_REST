import os

import requests
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import PlainTextResponse
from app.securite import exiger_admin, exiger_lecture, verifier_secret_webhook
from typing import Literal
from pydantic import BaseModel, Field
from app import netbox_client

DOCKER = os.environ.get("DOCKER_API_URL", "http://127.0.0.1:2375")
ETIQUETTE = "adminapi.managed"
TIMEOUT = 10
ERREURS = {
    401: {"description": "Token ou secret absent ou inconnu"},
    403: {"description": "Action réservée au token admin"},
    404: {"description": "Conteneur inconnu ou non géré par l'API"},
    409: {"description": "Conflit avec l'état actuel du conteneur"},
}

def erreurs(*codes):
    """Sélectionne les réponses d'erreur à documenter pour une route."""
    return {code: ERREURS[code] for code in codes}

class ConteneurACreer(BaseModel):
    """Corps attendu par POST /containers."""
    name: str = Field(pattern=r"^[a-z][a-z0-9-]{1,30}$", examples=["web1"])
    image: Literal["nginx:alpine", "redis:alpine", "httpd:alpine"]

class Alerte(BaseModel):
    """Corps attendu par POST /webhooks/alerts."""
    alert: Literal["container_down"]
    container: str = Field(pattern=r"^[a-z][a-z0-9-]{1,30}$", examples=["web2"])

session = requests.Session()
remediations = 0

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

@app.post("/containers", status_code=201, tags=["conteneurs"], summary="Crée et démarre un conteneur", responses=erreurs(401, 403, 409))
def creer(conteneur: ConteneurACreer, role: str = Depends(exiger_admin)):
    reponse = session.post(
        f"{DOCKER}/containers/create",
        params={"name": conteneur.name},
        json={"Image": conteneur.image, "Labels": {ETIQUETTE: "true"}},
        timeout=TIMEOUT,
    )
    if reponse.status_code == 409:
        raise HTTPException(status_code=409, detail="Nom déjà pris")
    reponse.raise_for_status()
    identifiant = reponse.json()["Id"]

    session.post(f"{DOCKER}/containers/{identifiant}/start", timeout=TIMEOUT).raise_for_status()
    netbox_client.creer_vm(conteneur.name)

    return lire(identifiant, role)

@app.post("/containers/{identifiant}/stop", tags=["conteneurs"], summary="Arrête un conteneur", responses=erreurs(401, 403, 404, 409))
def arreter(identifiant: str, role: str = Depends(exiger_admin)):
    detail = lire_conteneur_gere(identifiant)
    reponse = session.post(
        f"{DOCKER}/containers/{detail['Id']}/stop", params={"t": 2}, timeout=30
    )
    if reponse.status_code == 304:
        raise HTTPException(status_code=409, detail="Conteneur déjà arrêté")
    reponse.raise_for_status()
    netbox_client.changer_statut_vm(detail["Name"].lstrip("/"), "offline")
    return lire(detail["Id"], role)

@app.post("/containers/{identifiant}/start", tags=["conteneurs"], summary="Démarre un conteneur arrêté", responses=erreurs(401, 403, 404, 409))
def demarrer(identifiant: str, role: str = Depends(exiger_admin)):
    detail = lire_conteneur_gere(identifiant)
    reponse = session.post(f"{DOCKER}/containers/{detail['Id']}/start", timeout=TIMEOUT)
    if reponse.status_code == 304:
        raise HTTPException(status_code=409, detail="Conteneur déjà démarré")
    reponse.raise_for_status()
    netbox_client.changer_statut_vm(detail["Name"].lstrip("/"), "active")
    return lire(detail["Id"], role)

@app.get("/health", tags=["supervision"], summary="Vérifie que l'API répond")
def sante():
    return {"status": "ok"}


@app.get("/containers", tags=["conteneurs"], summary="Liste les conteneurs gérés", responses=erreurs(401))
def lister(role: str = Depends(exiger_lecture)):
    reponse = session.get(
        f"{DOCKER}/containers/json",
        params={
            "all": "true",
            "filters": f'{{"label": ["{ETIQUETTE}=true"]}}',
        },
        timeout=TIMEOUT,
    )
    reponse.raise_for_status()
    return [vers_contrat(c) for c in reponse.json()]

@app.get("/containers/{identifiant}", tags=["conteneurs"], summary="Détail d'un conteneur géré", responses=erreurs(401, 404))
def lire(identifiant: str, role: str = Depends(exiger_lecture)):
    detail = lire_conteneur_gere(identifiant)
    return {
        "id": detail["Id"],
        "name": detail["Name"].lstrip("/"),
        "image": detail["Config"]["Image"],
        "state": detail["State"]["Status"],
    }

@app.get(
    "/metrics",
    response_class=PlainTextResponse,
    tags=["supervision"],
    summary="Expose les métriques au format Prometheus",
)
def metriques():
    compte = {"running": 0, "exited": 0}
    for c in lister(role=None):
        etat = c["state"]
        compte[etat] = compte.get(etat, 0) + 1

    lignes = [
        "# HELP adminapi_containers Nombre de conteneurs gérés, par état",
        "# TYPE adminapi_containers gauge",
    ]
    for etat, n in compte.items():
        lignes.append(f'adminapi_containers{{state="{etat}"}} {n}')

    lignes += [
        "# HELP adminapi_remediations_total Redémarrages déclenchés par le webhook",
        "# TYPE adminapi_remediations_total counter",
        f"adminapi_remediations_total {remediations}",
    ]
    return "\n".join(lignes) + "\n"

@app.delete("/containers/{identifiant}", status_code=204, tags=["conteneurs"], summary="Supprime un conteneur", responses=erreurs(401, 403, 404))
def supprimer(identifiant: str, role: str = Depends(exiger_admin)):
    detail = lire_conteneur_gere(identifiant)
    session.delete(
        f"{DOCKER}/containers/{detail['Id']}", params={"force": "true"}, timeout=30
    ).raise_for_status()
    netbox_client.supprimer_vm(detail["Name"].lstrip("/"))
    return Response(status_code=204)

@app.post("/webhooks/alerts", status_code=202, tags=["webhooks"], summary="Reçoit une alerte et redémarre le conteneur visé", responses=erreurs(401, 404))
def recevoir_alerte(alerte: Alerte, x_webhook_secret: str | None = Header(default=None)):
    global remediations
    verifier_secret_webhook(x_webhook_secret)
    detail = lire_conteneur_gere(alerte.container)

    if detail["State"]["Running"]:
        return {"action": "aucune"}

    session.post(f"{DOCKER}/containers/{detail['Id']}/start", timeout=TIMEOUT).raise_for_status()
    remediations += 1
    netbox_client.changer_statut_vm(alerte.container, "active")
    return {"action": "redemarre"}
