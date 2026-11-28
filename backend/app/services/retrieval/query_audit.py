from uuid import UUID

from app.core.database import AsyncSessionLocal
from app.models import (
    EvidenceEvaluation,
    Query,
    QueryCategory,
    QueryClassification,
    Response,
    ResponseEvidence,
    RetrievalRun,
    RetrievedEvidence,
)
from app.services.retrieval.rag_pipeline import RAGResult
from sqlalchemy import select


async def save_query_audit(result: RAGResult, session_id: str, user_id: UUID) -> None:
    async with AsyncSessionLocal() as session:
        query = Query(
            session_id=session_id,
            user_id=user_id,
            query_text=result.query,
            user_role=result.user_role,
        )
        session.add(query)
        await session.flush()

        category_name = result.classification.get("category", "")
        category_id = await session.scalar(
            select(QueryCategory.id).where(QueryCategory.name == category_name)
        )

        classification = QueryClassification(
            query_id=query.id,
            category_id=category_id,
            depth_level=result.classification.get("depth_level", "Direct"),
            confidence_score=result.classification.get("confidence_score", 0.0),
            entities=result.classification.get("entities", []),
            required_context={
                **result.classification.get("required_context", {}),
                "routing_method": result.classification.get("routing_method"),
                "routing_reason": result.classification.get("routing_reason"),
                "attempts": result.attempts,
            },
        )
        session.add(classification)

        retrieval = RetrievalRun(
            query_id=query.id,
            strategy=result.strategy,
            attempt_number=len(result.attempts),
            top_k=len(result.retrieved_chunks),
            latency_ms=result.latency_ms,
            status="COMPLETED",
        )
        session.add(retrieval)
        await session.flush()

        selected_ids = {
            source["chunk_id"] for source in result.sources if source.get("chunk_id")
        }
        citation_records = []
        for rank, chunk in enumerate(result.retrieved_chunks, 1):
            chunk_id = chunk.get("chunk_id")
            if chunk_id:
                evidence = RetrievedEvidence(
                    retrieval_run_id=retrieval.id,
                    chunk_id=UUID(chunk_id),
                    similarity_score=chunk.get("similarity_score", 0.0),
                    rank=rank,
                    is_selected=chunk_id in selected_ids,
                )
                session.add(evidence)
                if evidence.is_selected:
                    citation_records.append(evidence)

        evaluation = EvidenceEvaluation(
            retrieval_run_id=retrieval.id,
            is_relevant=result.evaluation.get("is_relevant", False),
            is_sufficient=result.evaluation.get("is_sufficient", False),
            coverage_score=result.evaluation.get("coverage_score", 0.0),
            action_taken=result.evaluation.get("action", "PROCEED"),
            reason=result.evaluation.get("reason", ""),
        )
        session.add(evaluation)

        response = Response(
            query_id=query.id,
            retrieval_run_id=retrieval.id,
            response_text=result.response_text,
            model_name=result.model_name or "none",
            provider=result.provider or "none",
            prompt_version="extractive-v2",
            groundedness_score=None,
            latency_ms=result.latency_ms,
        )
        session.add(response)
        await session.flush()
        session.add_all(
            ResponseEvidence(response_id=response.id, retrieved_evidence_id=e.id)
            for e in citation_records
        )
        await session.commit()
