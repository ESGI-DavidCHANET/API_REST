import os

import requests
from fastapi import HTTPException

NETBOX_URL = os.environ["NETBOX_URL"]
NETBOX_TOKEN = os.environ["NETBOX_TOKEN"]
N = f"{NETBOX_URL}/api/virtualization"
TIMEOUT = 10

netbox = requests.Session()
netbox.headers.update({"Authorization": f"Bearer {NETBOX_TOKEN}", "Accept": "application/json"})

# Docker et NetBox : deux écritures, pas de transaction entre les deux.
# Attitude choisie : SIGNALER. Si NetBox échoue, on répond 502 et on laisse
# l'incohérence (le conteneur, lui, a bien été créé / arrêté / supprimé).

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

def trouver_vm(nom):
    """Identifiant de la machine virtuelle, ou None si elle n'existe pas."""
    trouvee = verifier(netbox.get(f"{N}/virtual-machines/", timeout=TIMEOUT,
                                  params={"name": nom, "cluster_id": id_cluster()})).json()["results"]
    return trouvee[0]["id"] if trouvee else None

def changer_statut_vm(nom, statut):
    id_vm = trouver_vm(nom)
    if id_vm is not None:
        verifier(netbox.patch(f"{N}/virtual-machines/{id_vm}/", json={"status": statut}, timeout=TIMEOUT))

def supprimer_vm(nom):
    id_vm = trouver_vm(nom)
    if id_vm is not None:
        verifier(netbox.delete(f"{N}/virtual-machines/{id_vm}/", timeout=TIMEOUT))


