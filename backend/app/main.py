from contextlib import asynccontextmanager

from app.core.auth import signing_key
from app.routes import accounts, chat, documents, evaluation, graph
from app.services.classification.query_understanding import CATEGORY_DESCRIPTIONS
from app.services.ingestion.manual_corpus import corpus_ready
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from setup_db import ensure_database_initialized, refresh_ontology


@asynccontextmanager
async def lifespan(_: FastAPI):
    signing_key()
    await ensure_database_initialized()
    await refresh_ontology()
    yield


app = FastAPI(
    title="ClarifiBids API",
    description="Intelligent Assistance Layer over GePNIC eProcurement Portal",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (
    accounts.router,
    chat.router,
    documents.router,
    evaluation.router,
    graph.router,
):
    app.include_router(router)


@app.get("/api/v1/health")
async def health_check():
    ready = await corpus_ready()
    return JSONResponse(
        {"status": "healthy" if ready else "not_ready", "corpus_ready": ready},
        status_code=200 if ready else 503,
    )


@app.get("/api/v1/taxonomy/categories")
def get_categories():
    return [
        {"name": name, "description": desc}
        for name, desc in CATEGORY_DESCRIPTIONS.items()
    ]
