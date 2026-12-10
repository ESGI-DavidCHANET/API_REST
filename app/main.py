from fastapi import FastAPI

app = FastAPI(
    title="API d'administration de conteneurs",
    description="Pilote les conteneurs Docker étiquetés adminapi.managed=true "
                "et répercute leur état dans NetBox.",
    version="1.0.0",
)

@app.get("/health", tags=["supervision"], summary="Vérifie que l'API répond")
def sante():
    return {"status": "ok"}
