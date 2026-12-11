import os

import requests
from fastapi import HTTPException

NETBOX_URL = os.environ["NETBOX_URL"]
NETBOX_TOKEN = os.environ["NETBOX_TOKEN"]
N = f"{NETBOX_URL}/api/virtualization"
TIMEOUT = 10

netbox = requests.Session()
netbox.headers.update({"Authorization": f"Bearer {NETBOX_TOKEN}", "Accept": "application/json"})

def verifier(reponse):
    """Lève 502 si NetBox a refusé l'écriture."""
    if not reponse.ok:
        raise HTTPException(status_code=502, detail="Mise à jour de NetBox impossible")
    return reponse


def id_cluster():
    """Identifiant du cluster docker-local."""
    reponse = verifier(netbox.get(f"{N}/clusters/", params={"name": "docker-local"}, timeout=TIMEOUT))
    return reponse.json()["results"][0]["id"]

def creer_vm(nom):
    verifier(netbox.post(f"{N}/virtual-machines/", timeout=TIMEOUT,
                         json={"name": nom, "cluster": id_cluster(), "status": "active"}))






