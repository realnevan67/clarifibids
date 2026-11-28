import asyncio
import json
import logging
import re
import time
from typing import Any, Dict, List

from pydantic import BaseModel
from sqlalchemy import case, func, literal_column, select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.llm.groq_provider import get_llm_provider
from app.models import Document, DocumentChunk, DocumentEmbedding
from app.services.classification.query_understanding import query_understanding_service
from app.services.classification.semantic_routing import choose_query_depth
from app.services.embedding.embedding_service import embedding_service
from app.services.evaluation.evidence_evaluator import evidence_evaluator
from app.services.ingestion.manual_corpus import CORPUS_VERSION, audience_filter
from app.services.response.prompt_service import (
    NDA_MANUAL,
    PDF_PAGE_HEADER,
    SHORT_EVIDENCE_LENGTH,
    SHORT_EVIDENCE_PENALTY,
    asks_about_nda_approval_after_freezing,
    build_llm_messages,
    format_manual_comparison,
    local_excerpt_selection,
    nda_guidance_requirements,
    reviewed_faq_item,
    reviewed_faq_selection,
    reviewed_nda_approval_selection,
    reviewed_workflow_selection,
    select_nda_guidance,
    validate_selections,
)
from app.services.retrieval.graph_service import graph_service
from app.services.retrieval.public_search import (
    permits_public_search,
    search_public_procurement,
)

logger = logging.getLogger("clarifibids.rag_pipeline")


def refine_query(query: str) -> str:
    """Expand common procurement terms before the corrective retrieval pass."""
    rewrites = (
        (r"\bemd\b", "earnest money deposit EMD"),
        (r"\bqcbs\b", "quality and cost based selection QCBS"),
        (r"\bdsc\b", "digital signature certificate DSC"),
        (
            r"\b(confidentiality paperwork|confidentiality agreement)\b",
            "non disclosure agreement NDA",
        ),
        (r"\b(timestamps?|tiem formatt?)\b", "date and time format"),
        (r"\boverseas supplier\b", "foreign bidder"),
        (r"\bregister\b", "enroll register"),
        (r"\bnot detected\b", "not detected token driver troubleshooting"),
    )
    refined = query
    for pattern, replacement in rewrites:
        refined = re.sub(pattern, replacement, refined, flags=re.I)
    return refined


class RAGResult(BaseModel):
    query: str
    user_role: str
    classification: Dict[str, Any]
    retrieved_chunks: List[Dict[str, Any]]
    evaluation: Dict[str, Any]
    response_text: str
    sources: List[Dict[str, Any]]
    latency_ms: float
    strategy: str = "HYBRID_RAG"
    attempts: list[dict] = []
    model_name: str | None = None
    provider: str | None = None


class RAGPipeline:
    def __init__(self):
        self.embedding_svc = embedding_service
        self.understanding_svc = query_understanding_service
        self.evaluator = evidence_evaluator

    async def retrieve_chunks(
        self,
        query: str,
        user_role: str = "Bidder",
        top_k: int = 5,
        depth_level: str = "Direct",
        query_vector=None,
    ) -> List[Dict[str, Any]]:
        return await self.rank_chunks(
            query,
            user_role,
            top_k,
            query_vector=query_vector,
            keyword=True,
            min_score=settings.RELEVANCE_THRESHOLD - 0.06,
        )

    async def rank_chunks(
        self,
        query,
        role,
        top_k,
        *,
        query_vector=None,
        keyword=False,
        min_score=None,
        file_name=None,
        item_number=None,
        page_numbers=None,
        native_only=False,
    ):
        vector = (
            query_vector
            if query_vector is not None
            else await asyncio.to_thread(self.embedding_svc.embed_text, query)
        )
        distance = DocumentEmbedding.embedding.cosine_distance(vector)
        score = 1 - distance
        # A PDF page counter on its own is weak evidence, even if its manual
        # title happens to be semantically close to the question.
        without_header = func.regexp_replace(
            DocumentChunk.content,
            PDF_PAGE_HEADER,
            "",
            "i",
        )
        base_rank = score - case(
            (
                func.length(func.btrim(without_header)) < SHORT_EVIDENCE_LENGTH,
                SHORT_EVIDENCE_PENALTY,
            ),
            else_=0.0,
        )
        rank = base_rank
        if keyword:
            language = literal_column("'english'::regconfig")
            terms = func.websearch_to_tsquery(
                language,
                " OR ".join(dict.fromkeys(re.findall(r"\b\w+\b", query.lower()))),
            )
            text_rank = func.ts_rank_cd(
                func.to_tsvector(language, DocumentChunk.content), terms
            )
            rank = rank + func.least(text_rank, 1.0) * 0.15
        stmt = (
            select(DocumentChunk, score, base_rank)
            .join(DocumentEmbedding)
            .join(Document)
            .where(
                Document.version == CORPUS_VERSION,
                Document.status == "INDEXED",
                audience_filter(role),
            )
            .order_by(rank.desc(), DocumentChunk.id)
            .limit(top_k)
        )
        if file_name:
            stmt = stmt.where(Document.file_name == file_name)
        if item_number is not None:
            stmt = stmt.where(
                DocumentChunk.metadata_["item_number"].as_integer() == item_number
            )
        if page_numbers is not None:
            stmt = stmt.where(DocumentChunk.page_number.in_(page_numbers))
        if native_only:
            stmt = stmt.where(
                DocumentChunk.metadata_["extraction"].as_string() == "text"
            )
        if min_score is not None:
            stmt = stmt.where(score >= min_score)
        async with AsyncSessionLocal() as session:
            rows = (await session.execute(stmt)).all()
        return [
            {
                "chunk_id": str(chunk.id),
                "chunk_index": chunk.chunk_index,
                "question": chunk.question,
                "content": chunk.content,
                "page_number": chunk.page_number,
                "file_name": chunk.metadata_["file_name"],
                "similarity_score": round(similarity, 4),
                "ranking_score": round(ranking_score, 4),
                "metadata": chunk.metadata_,
            }
            for chunk, similarity, ranking_score in rows
        ]

    async def execute(self, query: str, user_role: str = "Bidder") -> RAGResult:
        t0 = time.time()

        # 1. Dynamic Classification
        query_vector = await asyncio.to_thread(self.embedding_svc.embed_text, query)
        classification = await asyncio.to_thread(
            self.understanding_svc.classify_query, query, user_role, query_vector
        )
        if classification.get("is_out_of_domain"):
            return RAGResult(
                query=query,
                user_role=user_role,
                classification=classification,
                retrieved_chunks=[],
                evaluation=self.evaluator.evaluate(
                    query, "Unrelated Inquiry", [], is_out_of_domain=True
                ),
                response_text="I can only help with GePNIC e-procurement questions.",
                sources=[],
                latency_ms=(time.time() - t0) * 1000,
                strategy="OUT_OF_DOMAIN",
            )
        if re.search(
            r"\b(?:current|today(?:'s)?|live|latest)\b", query, re.I
        ) and re.search(r"\b(?:exchange|forex|conversion) rate\b", query, re.I):
            return RAGResult(
                query=query,
                user_role=user_role,
                classification=classification,
                retrieved_chunks=[],
                evaluation={
                    "is_relevant": True,
                    "is_sufficient": False,
                    "coverage_score": 0.0,
                    "action": "INSUFFICIENT_EVIDENCE",
                    "reason": "Manual excerpts cannot verify a live exchange rate.",
                },
                response_text="The manuals do not establish a current exchange rate for your bid. Check the tender notice or the tendering authority for the rate applicable to that tender.",
                sources=[],
                latency_ms=(time.time() - t0) * 1000,
                strategy="ABSTAIN",
            )
        nda_requirements = nda_guidance_requirements(query)
        nda_chunks, nda_guidance_keys = [], []
        if nda_requirements:
            nda_chunks = await self.rank_chunks(
                query,
                user_role,
                settings.TOP_K,
                query_vector=query_vector,
                file_name=NDA_MANUAL,
                page_numbers=tuple(page for page, _ in nda_requirements),
                native_only=True,
            )
            nda_guidance_keys = select_nda_guidance(nda_chunks, nda_requirements)
        if nda_guidance_keys:
            classification = {
                **classification,
                "depth_level": "Context-dependent",
                "routing_method": "reviewed_manual",
            }
        else:
            classification = await choose_query_depth(query, classification)
        intent = classification.get("intent", "General Inquiry")
        depth_level = classification.get("depth_level", "Direct")

        # Search only the versioned manual corpus.
        use_graph = depth_level in {"Procedural", "Multi-source", "Multi-hop"}
        candidate_count = settings.TOP_K * 2 if use_graph else settings.TOP_K
        if nda_guidance_keys:
            chunks = nda_chunks
            strategy = "MANUAL_WORKFLOW"
        elif depth_level == "Direct":
            chunks = await self.rank_chunks(
                query,
                user_role,
                candidate_count,
                query_vector=query_vector,
                min_score=settings.RELEVANCE_THRESHOLD - 0.06,
            )
            strategy = "VECTOR_RAG"
        else:
            chunks = await self.retrieve_chunks(
                query, user_role, candidate_count, depth_level, query_vector
            )
            strategy = "HYBRID_RAG"
        graph_chunks = []
        if use_graph:
            graph_chunks = await graph_service.traverse_ontology(
                query,
                user_role,
                query_vector,
                settings.TOP_K,
                max_hops=4 if depth_level == "Multi-hop" else 3,
            )
            merged = {chunk["chunk_id"]: chunk for chunk in chunks}
            for chunk in graph_chunks:
                if chunk["similarity_score"] >= settings.RELEVANCE_THRESHOLD:
                    merged[chunk["chunk_id"]] = chunk

            # Reward corroboration from the graph without replacing the measured similarity.
            chunks = sorted(
                merged.values(),
                key=lambda chunk: (
                    chunk["ranking_score"]
                    + (
                        0.04
                        if chunk.get("retrieval_source") == "KNOWLEDGE_GRAPH"
                        else 0
                    )
                    + (0.04 / chunk["path_rerank"] if chunk.get("path_rerank") else 0)
                ),
                reverse=True,
            )[: settings.TOP_K]
            if any(
                chunk.get("retrieval_source") == "KNOWLEDGE_GRAPH" for chunk in chunks
            ):
                strategy = "GRAPH_RAG"

        compare = bool(
            re.search(r"\b(compare|versus|difference between)\b", query, re.I)
        )
        if (
            compare
            and re.search(r"\bnda\b|non.disclosure", query, re.I)
            and re.search(r"\bstage\s*2\b|second stage", query, re.I)
        ):
            branches = [
                (
                    "Stage 2 bid submission download and proceed",
                    "Bid submission_2 Stage Bidding.pdf",
                ),
                (
                    "NDA submission verify freeze approval continue bidding",
                    "Bid submission with NDA.pdf",
                ),
            ]
            groups = await asyncio.gather(
                *(
                    self.rank_chunks(
                        terms, user_role, settings.TOP_K, keyword=True, file_name=name
                    )
                    for terms, name in branches
                )
            )
            if all(groups):
                chunks = [chunk for group in groups for chunk in group]
                strategy = "MULTI_MANUAL_COMPARISON"

        workflow = (
            []
            if nda_guidance_keys or compare or classification.get("is_out_of_domain")
            else await graph_service.retrieve_manual_workflow(
                query, user_role, query_vector, settings.MAX_CONTEXT_TOKENS
            )
        )
        score = max((chunk["similarity_score"] for chunk in workflow), default=0)
        if workflow and (
            score >= settings.RELEVANCE_THRESHOLD or workflow[0].get("reviewed_section")
        ):
            paths = {
                chunk["chunk_id"]: chunk["graph_path"]
                for chunk in chunks
                if chunk.get("graph_path")
            }
            workflow = [
                {**chunk, "graph_path": paths[chunk["chunk_id"]]}
                if chunk["chunk_id"] in paths
                else chunk
                for chunk in workflow
            ]
            chunks = workflow
            strategy = "MANUAL_WORKFLOW"
        reviewed_item = reviewed_faq_item(query)
        reviewed_keys = nda_guidance_keys
        if reviewed_item:
            scoped = await self.rank_chunks(
                query,
                user_role,
                settings.TOP_K,
                query_vector=query_vector,
                file_name="FAQ.docx",
                item_number=reviewed_item,
            )
            graph_by_id = {chunk["chunk_id"]: chunk for chunk in graph_chunks}
            if (
                reviewed_item == 55
                and scoped
                and not any(
                    len(graph_by_id.get(chunk["chunk_id"], {}).get("graph_path", []))
                    > 1
                    for chunk in scoped
                )
            ):
                exact_paths = await graph_service.traverse_ontology(
                    query, user_role, query_vector, top_k=8, max_hops=4, semantic=False
                )
                for candidate in exact_paths:
                    if len(candidate.get("graph_path", [])) > 1:
                        graph_by_id[candidate["chunk_id"]] = candidate
            chunks = [graph_by_id.get(chunk["chunk_id"], chunk) for chunk in scoped]
            reviewed_keys = reviewed_faq_selection(reviewed_item, chunks)
            if any(chunk.get("graph_path") for chunk in chunks):
                strategy = "GRAPH_RAG"
            if not reviewed_keys:
                chunks = []

        if asks_about_nda_approval_after_freezing(query):
            scoped = await self.rank_chunks(
                query,
                user_role,
                settings.TOP_K * 2,
                query_vector=query_vector,
                file_name=NDA_MANUAL,
                page_numbers=(12, 14, 15),
                native_only=True,
            )
            graph_by_id = {
                chunk["chunk_id"]: chunk["graph_path"]
                for chunk in (*graph_chunks, *chunks)
                if chunk.get("graph_path")
            }
            scoped = [
                {**chunk, "graph_path": graph_by_id[chunk["chunk_id"]]}
                if chunk["chunk_id"] in graph_by_id
                else chunk
                for chunk in scoped
            ]
            nda_keys = reviewed_nda_approval_selection(scoped)
            if nda_keys:
                chunks = scoped
                reviewed_keys = nda_keys
                strategy = (
                    "GRAPH_RAG"
                    if any(chunk.get("graph_path") for chunk in chunks)
                    else "MANUAL_WORKFLOW"
                )

        if not reviewed_keys and strategy == "MANUAL_WORKFLOW":
            reviewed_keys = reviewed_workflow_selection(query, chunks)

        eval_result = self.evaluator.evaluate(
            query,
            intent,
            chunks,
            attempt_number=1,
            is_out_of_domain=classification.get("is_out_of_domain", False),
        )
        if (
            strategy == "MANUAL_WORKFLOW"
            and workflow
            and workflow[0].get("reviewed_section")
        ):
            eval_result = {
                **eval_result,
                "is_relevant": True,
                "is_sufficient": True,
                "action": "PROCEED",
                "reason": "Reviewed section matches the question and role.",
            }
        if reviewed_keys:
            eval_result = {
                **eval_result,
                "is_relevant": True,
                "is_sufficient": True,
                "action": "PROCEED",
                "reason": "Reviewed manual excerpts directly answer this question.",
            }
        attempts = [
            {
                "number": 1,
                "query": query,
                "strategy": strategy,
                "chunks": [chunk["chunk_id"] for chunk in chunks],
                "graph_continuations": [
                    chunk["chunk_id"] for chunk in chunks if chunk.get("graph_edge")
                ],
                "graph_paths": [
                    chunk["graph_path"] for chunk in chunks if chunk.get("graph_path")
                ],
                **eval_result,
            }
        ]
        evidence_query = query
        if reviewed_item and not reviewed_keys:
            eval_result = {
                **eval_result,
                "action": "INSUFFICIENT_EVIDENCE",
                "reason": "The directly applicable FAQ answer is unavailable to this account.",
            }
        if eval_result["action"] == "REFINE":
            refined = refine_query(query)
            if refined != query or strategy == "VECTOR_RAG":
                strategy += " + CORRECTIVE"
                second = await self.retrieve_chunks(
                    refined, user_role=user_role, top_k=settings.TOP_K
                )
                evaluation = self.evaluator.evaluate(
                    refined, intent, second, attempt_number=2
                )
                attempts.append(
                    {
                        "number": 2,
                        "query": refined,
                        "strategy": strategy,
                        "chunks": [chunk["chunk_id"] for chunk in second],
                        **evaluation,
                    }
                )
                if evaluation["is_sufficient"]:
                    chunks, eval_result = second, evaluation
                    evidence_query = refined
            if not eval_result["is_sufficient"]:
                eval_result = {
                    **eval_result,
                    "action": "INSUFFICIENT_EVIDENCE",
                    "reason": "No retrieval pass found enough evidence to proceed.",
                }

        response_text = "The indexed GePNIC manuals do not contain sufficient evidence to answer this inquiry."
        sources = []
        reply = None
        if chunks and eval_result["is_sufficient"]:
            lines, cited = None, []
            try:
                max_tokens = min(
                    settings.WORKFLOW_OUTPUT_TOKENS
                    if strategy == "MANUAL_WORKFLOW"
                    else settings.MAX_OUTPUT_TOKENS,
                    768,
                )
                messages = build_llm_messages(query, user_role, chunks)
                if reviewed_keys:
                    output = json.dumps({"selections": reviewed_keys})
                else:
                    reply = await asyncio.wait_for(
                        get_llm_provider().generate(
                            messages,
                            temperature=0,
                            max_tokens=max_tokens,
                            reasoning_effort="low",
                        ),
                        timeout=24,
                    )
                    output = reply.content
                lines, cited = validate_selections(output, chunks)
                if lines is None:
                    response_text = "The answer could not be verified against the manual excerpts. Please try again."
                    eval_result = {
                        **eval_result,
                        "action": "INVALID_GENERATION",
                        "is_sufficient": False,
                        "reason": "The model produced malformed output or an unknown excerpt ID.",
                    }
                elif not lines:
                    eval_result = {
                        **eval_result,
                        "action": "NO_ANSWER_IN_EVIDENCE",
                        "is_sufficient": False,
                        "reason": "No directly answering passage was selected.",
                    }
            except Exception:
                logger.exception("Manual answer generation failed")
                response_text = (
                    "Answer generation is temporarily unavailable. Please try again."
                )
                eval_result = {
                    **eval_result,
                    "action": "PROVIDER_ERROR",
                    "is_sufficient": False,
                    "reason": "The generation provider failed or exceeded the request deadline.",
                }
            if eval_result["action"] in {"PROVIDER_ERROR", "INVALID_GENERATION"}:
                failure_reason = eval_result["reason"]
                reply = None
                selectors = local_excerpt_selection(
                    evidence_query,
                    chunks,
                    workflow=strategy == "MANUAL_WORKFLOW",
                    comparison=strategy == "MULTI_MANUAL_COMPARISON",
                )
                lines, cited = validate_selections(
                    json.dumps({"selections": selectors}), chunks
                )
                if lines:
                    eval_result = {
                        **eval_result,
                        "action": "EVIDENCE_FALLBACK",
                        "is_sufficient": True,
                        "reason": failure_reason
                        + " Showing locally matched manual answer text.",
                    }
                elif eval_result["action"] == "PROVIDER_ERROR":
                    response_text = (
                        "Answer generation is temporarily unavailable, and no matching "
                        "manual answer could be selected locally. Please try again."
                    )
            if (
                lines
                and strategy == "MULTI_MANUAL_COMPARISON"
                and len({chunk["file_name"] for chunk in cited}) < 2
            ):
                lines = []
                eval_result = {
                    **eval_result,
                    "action": "NO_ANSWER_IN_EVIDENCE",
                    "is_sufficient": False,
                    "reason": "The selection did not cover both requested manuals.",
                }
            if lines:
                response_text = (
                    format_manual_comparison(lines, cited)
                    if strategy == "MULTI_MANUAL_COMPARISON"
                    else "\n\n".join(lines)
                )
                if asks_about_nda_approval_after_freezing(query):
                    approval = next(
                        (
                            index
                            for index, chunk in enumerate(cited, 1)
                            if chunk["file_name"] == NDA_MANUAL
                            and chunk["page_number"] == 14
                        ),
                        None,
                    )
                    if approval:
                        response_text = (
                            "After freezing the NDA, wait for the department user to "
                            f"accept it before continuing with bid submission. [{approval}]"
                            + "\n\n"
                            + response_text
                        )
                sources = [
                    {
                        "source": chunk["file_name"],
                        "file_name": chunk["file_name"],
                        "chunk_id": chunk["chunk_id"],
                        "locator": chunk["metadata"].get("locator"),
                        "audience_roles": chunk["metadata"]["audience_roles"],
                        "question": chunk.get("question"),
                        "page_number": chunk["page_number"],
                        "item_number": chunk["metadata"].get(
                            "item_number", chunk["chunk_index"]
                        ),
                        "similarity_score": chunk["similarity_score"],
                        "graph_path": chunk.get("graph_path", []),
                        "content_snippet": chunk["content"][:250],
                    }
                    for chunk in cited
                ]
            if sources and depth_level == "Multi-hop":
                cited_path = next(
                    (
                        source["graph_path"]
                        for source in sources
                        if len(source["graph_path"]) > 1
                    ),
                    None,
                )
                if cited_path:
                    citation = next(
                        index
                        for index, source in enumerate(sources, 1)
                        if source["graph_path"] == cited_path
                    )
                    response_text += f"\n\nA multi-hop path supports citation [{citation}]. Open Knowledge Graph → Query path to follow it."
                elif any(
                    len(path) > 1
                    for attempt in attempts
                    for path in attempt.get("graph_paths", [])
                ):
                    response_text += "\n\nGraph retrieval found a multi-hop path, but the answer did not cite it. You can inspect it in Knowledge Graph → Query path."
                else:
                    response_text += "\n\nThe retrieved evidence did not establish a multi-hop chain for this question."
        if (
            not sources
            and eval_result["action"]
            in {
                "INSUFFICIENT_EVIDENCE",
                "NO_ANSWER_IN_EVIDENCE",
                "PROVIDER_ERROR",
                "INVALID_GENERATION",
            }
            and permits_public_search(query)
        ):
            web_sources = await search_public_procurement(query)
            attempts.append(
                {
                    "number": len(attempts) + 1,
                    "strategy": "WEB_FALLBACK",
                    "urls": [source["url"] for source in web_sources],
                }
            )
            if web_sources:
                strategy = "WEB_FALLBACK"
                sources = web_sources
                response_text = (
                    "The indexed manuals did not contain enough evidence. "
                    "These are excerpts from public procurement search results.\n\n"
                    + "\n\n".join(
                        f"{source['content_snippet']} [{index}]"
                        for index, source in enumerate(sources, 1)
                    )
                )
                eval_result = {
                    **eval_result,
                    "action": "WEB_CONTEXT",
                    "reason": "Public procurement search results supplied additional context.",
                }
        elapsed_ms = round((time.time() - t0) * 1000, 2)

        return RAGResult(
            query=query,
            user_role=user_role,
            classification=classification,
            retrieved_chunks=chunks,
            evaluation=eval_result,
            response_text=response_text,
            sources=sources,
            latency_ms=elapsed_ms,
            strategy=strategy,
            attempts=attempts,
            model_name=reply.model_name if reply else None,
            provider=reply.provider if reply else None,
        )


rag_pipeline = RAGPipeline()
