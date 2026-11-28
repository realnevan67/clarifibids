import logging
from typing import Any
from uuid import UUID

from app.core.auth import BUSINESS_ROLES, require_user
from app.services.ingestion.manual_corpus import corpus_ready
from app.services.retrieval.query_audit import save_query_audit
from app.services.retrieval.rag_pipeline import RAGResult, rag_pipeline
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

router = APIRouter()


logger = logging.getLogger("uvicorn.error")


class ChatQueryRequest(BaseModel):
    query_text: str = Field(..., min_length=2, max_length=500)

    session_id: str = Field("default_session", max_length=100)

    @field_validator("query_text", mode="before")
    @classmethod
    def trim_query(cls, value):
        return value.strip() if isinstance(value, str) else value


class GraphHop(BaseModel):
    from_node: str = Field(alias="from")
    relationship: str
    to: str


class ChatQueryResponse(BaseModel):
    query: str
    user_role: str
    classification: dict[str, Any]
    answer: str
    sources: list[dict[str, Any]]
    evaluation: dict[str, Any]
    latency_ms: float
    strategy: str = "HYBRID_RAG"
    retrieved_graph_paths: list[list[GraphHop]] = Field(default_factory=list)


@router.post("/api/v1/chat/query", response_model=ChatQueryResponse)
async def handle_chat_query(req: ChatQueryRequest, user=Depends(require_user)):
    if user["role"] not in BUSINESS_ROLES:
        raise HTTPException(403, "Chat is available to procurement accounts.")
    if not await corpus_ready():
        raise HTTPException(
            503, "The eight-manual index is unavailable or out of date."
        )
    try:
        rag_result: RAGResult = await rag_pipeline.execute(
            query=req.query_text, user_role=user["role"]
        )

        try:
            await save_query_audit(rag_result, req.session_id, UUID(user["id"]))
        except Exception:
            logger.exception("Could not save the chat audit")

        return ChatQueryResponse(
            query=rag_result.query,
            user_role=rag_result.user_role,
            classification=rag_result.classification,
            answer=rag_result.response_text,
            sources=rag_result.sources,
            evaluation=rag_result.evaluation,
            latency_ms=rag_result.latency_ms,
            strategy=rag_result.strategy,
            retrieved_graph_paths=[
                [GraphHop.model_validate(hop) for hop in path]
                for attempt in rag_result.attempts
                for path in attempt.get("graph_paths", [])
            ],
        )
    except Exception:
        logger.exception("Chat request failed")
        raise HTTPException(500, "Unable to answer this request.") from None
