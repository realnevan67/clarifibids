"""Retrieve manual evidence using typed graph edges and stable chunk IDs."""

import re
from collections import defaultdict, deque
from uuid import UUID

from app.core.database import AsyncSessionLocal
from app.models import Document, DocumentChunk, DocumentEmbedding, GraphEdge, GraphNode
from app.services.embedding.embedding_service import embedding_service
from app.services.ingestion.knowledge_ontology import HOP_RELATIONS
from app.services.ingestion.manual_corpus import TOPICS, audience_filter, mentions
from app.services.response.prompt_service import (
    COMPANY_NAME_CHANGE,
    PDF_PAGE_HEADER,
    SHORT_EVIDENCE_LENGTH,
    SHORT_EVIDENCE_PENALTY,
)
from app.services.retrieval.graph_path_ranking import rerank_graph_paths
from app.services.retrieval.graph_seeds import SeedCandidate, choose_graph_seeds
from sqlalchemy import or_, select
from sqlalchemy.orm import aliased

# Reviewed section boundaries for focused guide questions.

GUIDE_SECTIONS = (
    (COMPANY_NAME_CHANGE, "ChecklistForBidders.pdf", (5, 5)),
    (
        r"(?=.*\bconfidentiality (?:paperwork|agreement)\b)(?=.*\b(?:sign\w*|send|upload)\b)",
        "Bid submission with NDA.pdf",
        (8, 9),
    ),
    (
        r"(?=.*\bemd\b)(?=.*\b(?:stand|meaning|define)\b)",
        "Bidder user manual for QCBS flow.pdf",
        (3, 3),
    ),
    (r"\bwhat (?:is|does) qcbs\b", "Bidder user manual for QCBS flow.pdf", (3, 3)),
    (
        r"(?=.*\bqcbs\b)(?=.*\b(?:log in|login|sign in)\b)",
        "Bidder user manual for QCBS flow.pdf",
        (3, 5),
    ),
    (
        r"(?=.*\b(?:overseas supplier|international vendor)\b)(?=.*\b(?:register|enroll)\b)",
        "Bidder_Enrollment_Manual.pdf",
        (16, 18),
    ),
    (
        r"\b(?:foreign|overseas|international) bidder\b.*\b(?:enrol\w*|regist\w*)\b|"
        r"\b(?:enrol\w*|regist\w*)\b.*\b(?:foreign|overseas|international) bidder\b",
        "Bidder_Enrollment_Manual.pdf",
        (16, 18),
    ),
    (
        r"(?=.*\b(?:enrol\w*|regist\w*)\b)(?=.*\b(?:form|fields)\b)",
        "Bidder_Enrollment_Manual.pdf",
        (4, 8),
    ),
    (
        r"(?=.*\b(?:stage\s*2|second stage)\b)(?=.*\b(?:bid|bidding|tender)\b)",
        "Bid submission_2 Stage Bidding.pdf",
        (15, 23),
    ),
    (
        r"\bqcbs\b.*\b(?:cover|scope|purpose)\b|\b(?:cover|scope|purpose)\b.*\bqcbs\b",
        "Bidder user manual for QCBS flow.pdf",
        (3, 3),
    ),
    (
        r"(?=.*\b(?:dsc|digital signature)\b)(?=.*\bdeactivat\w*\b)",
        "ChecklistForBidders.pdf",
        (4, 4),
    ),
)


class GraphService:
    async def retrieve_manual_workflow(self, query, role, query_vector, token_budget):

        reviewed = next(
            (
                (name, pages)
                for pattern, name, pages in GUIDE_SECTIONS
                if re.search(pattern, query, re.I)
            ),
            None,
        )

        if not reviewed and not re.search(
            r"\b(how (?:do|does|can|should|to)|steps|workflow|procedure|process)\b",
            query,
            re.I,
        ):
            return []

        async with AsyncSessionLocal() as session:
            manuals = (
                await session.scalars(
                    select(GraphNode).where(
                        GraphNode.node_type == "DOCUMENT",
                        GraphNode.entity_id.in_(
                            select(Document.id).where(Document.status == "INDEXED")
                        ),
                    )
                )
            ).all()

            if (
                reviewed
                and reviewed[0] == "ChecklistForBidders.pdf"
                and role not in {"Bidder", "Foreign Bidder"}
            ):
                return []

            if reviewed:
                name, pages = reviewed

                matches = [
                    manual
                    for manual in manuals
                    if manual.metadata_.get("file_name") == name
                ]

            else:
                pages = None

                matched_topics = [
                    terms for terms in TOPICS.values() if mentions(query, terms)
                ]

                matches = [
                    manual
                    for manual in manuals
                    if any(mentions(manual.name, terms) for terms in matched_topics)
                ]

            if len(matches) != 1:
                return []

            section = aliased(GraphNode)

            stmt = (
                select(DocumentChunk, DocumentEmbedding.embedding)
                .join(section, section.entity_id == DocumentChunk.id)
                .join(GraphEdge, GraphEdge.target_node_id == section.id)
                .join(DocumentEmbedding, DocumentEmbedding.chunk_id == DocumentChunk.id)
                .where(
                    section.node_type == "CHUNK",
                    GraphEdge.relationship_type == "CONTAINS",
                    GraphEdge.source_node_id == matches[0].id,
                    audience_filter(role),
                    ~DocumentChunk.content.ilike("%table of contents%"),
                )
                .order_by(DocumentChunk.chunk_index)
            )

            if pages:
                stmt = stmt.where(DocumentChunk.page_number.between(*pages))

            rows = (await session.execute(stmt)).all()

        chosen = []

        for chunk, vector in sorted(
            rows, key=lambda row: row[0].metadata_["extraction"] == "ocr"
        ):
            size = (chunk.token_count or 0) + 40

            if size > token_budget:
                if chunk.metadata_["extraction"] == "ocr":
                    continue

                return []

            token_budget -= size

            chosen.append((chunk, vector))

        return [
            {
                **self._evidence(chunk, vector, query_vector),
                "reviewed_section": bool(reviewed),
            }
            for chunk, vector in sorted(chosen, key=lambda row: row[0].chunk_index)
        ]

    async def traverse_ontology(
        self, query, role, query_vector, top_k=4, max_hops=4, *, semantic=True
    ):

        max_hops = min(max(max_hops, 1), 5)

        async with AsyncSessionLocal() as session:
            chunk_node = aliased(GraphNode)

            ontology_node = aliased(GraphNode)

            records = (
                await session.execute(
                    select(
                        ontology_node,
                        chunk_node.id,
                        DocumentChunk,
                        DocumentEmbedding.embedding,
                    )
                    .select_from(GraphEdge)
                    .join(ontology_node, ontology_node.id == GraphEdge.source_node_id)
                    .join(chunk_node, chunk_node.id == GraphEdge.target_node_id)
                    .join(DocumentChunk, DocumentChunk.id == chunk_node.entity_id)
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .join(
                        DocumentEmbedding,
                        DocumentEmbedding.chunk_id == DocumentChunk.id,
                    )
                    .where(
                        GraphEdge.relationship_type == "SUPPORTED_BY",
                        chunk_node.node_type == "CHUNK",
                        or_(
                            ontology_node.node_type.in_(
                                ("ISSUE", "PROCEDURE", "CONDITION", "RULE")
                            ),
                            (ontology_node.node_type == "TOPIC")
                            & (
                                semantic
                                or ontology_node.metadata_["generated_by"].as_string()
                                == "groq"
                            ),
                        ),
                        Document.status == "INDEXED",
                        audience_filter(role),
                    )
                )
            ).all()

            if not records:
                return []

            role_node = aliased(GraphNode)

            allowed = set(
                (
                    await session.scalars(
                        select(GraphEdge.target_node_id)
                        .join(role_node, role_node.id == GraphEdge.source_node_id)
                        .where(
                            role_node.node_type == "ROLE",
                            role_node.name == role,
                            GraphEdge.relationship_type == "MAY_ACCESS",
                            GraphEdge.target_node_id.in_(
                                {node.id for node, _, _, _ in records}
                            ),
                        )
                    )
                ).all()
            )

            records = [
                row
                for row in records
                if row[0].id in allowed
                or (
                    semantic
                    and row[0].node_type == "TOPIC"
                    and row[0].metadata_.get("generated_by") != "groq"
                )
            ]

            if not records:
                return []

            entities = {node.id: node for node, _, _, _ in records}

            excerpts = {
                identifier: (chunk, vector) for _, identifier, chunk, vector in records
            }

            graph = defaultdict(list)

            names = {identifier: node.name for identifier, node in entities.items()}

            names.update(
                {
                    identifier: (
                        f"{chunk.metadata_['file_name']} · {chunk.metadata_['locator']}"
                        + (
                            f" · Entry {chunk.metadata_['item_number']}"
                            if chunk.page_number is None
                            else ""
                        )
                    )
                    for identifier, (chunk, _) in excerpts.items()
                }
            )

            for node, identifier, _, _ in records:
                graph[node.id].append(("SUPPORTED_BY", identifier))

            edges = (
                await session.scalars(
                    select(GraphEdge).where(
                        GraphEdge.source_node_id.in_(entities),
                        GraphEdge.target_node_id.in_(entities),
                        GraphEdge.relationship_type.in_(HOP_RELATIONS),
                    )
                )
            ).all()

            for e in edges:
                graph[e.source_node_id].append((e.relationship_type, e.target_node_id))

            if semantic:
                next_rows = (
                    await session.execute(
                        select(
                            GraphEdge.source_node_id,
                            chunk_node.id,
                            DocumentChunk,
                            DocumentEmbedding.embedding,
                        )
                        .join(chunk_node, chunk_node.id == GraphEdge.target_node_id)
                        .join(DocumentChunk, DocumentChunk.id == chunk_node.entity_id)
                        .join(Document, Document.id == DocumentChunk.document_id)
                        .join(
                            DocumentEmbedding,
                            DocumentEmbedding.chunk_id == DocumentChunk.id,
                        )
                        .where(
                            GraphEdge.relationship_type == "NEXT_CHUNK",
                            GraphEdge.source_node_id.in_(excerpts),
                            chunk_node.node_type == "CHUNK",
                            Document.status == "INDEXED",
                            audience_filter(role),
                        )
                    )
                ).all()
                for origin, target, chunk, vector in next_rows:
                    excerpts[target] = (chunk, vector)
                    names.setdefault(
                        target,
                        f"{chunk.metadata_['file_name']} · {chunk.metadata_['locator']}"
                        + (
                            f" · Entry {chunk.metadata_['item_number']}"
                            if chunk.page_number is None
                            else ""
                        ),
                    )
                    graph[origin].append(("NEXT_CHUNK", target))

        if semantic:
            best_support = {}
            for node, _, chunk, vector in records:
                score = sum(a * b for a, b in zip(query_vector, vector, strict=True))
                if node.id not in best_support or score > best_support[node.id].score:
                    best_support[node.id] = SeedCandidate(
                        node_id=node.id,
                        name=node.name,
                        kind=node.node_type,
                        score=score,
                        aliases=tuple(node.metadata_.get("aliases", [])),
                        evidence=node.metadata_.get("evidence_quote") or chunk.content,
                    )
            seeds = await choose_graph_seeds(query, best_support.values())
        else:
            seeds = [
                node.id
                for node in sorted(
                    entities.values(),
                    key=lambda node: (
                        node.metadata_.get("generated_by") == "groq",
                        node.node_type != "ISSUE",
                        node.name,
                    ),
                )
                if mentions(query, node.metadata_.get("aliases", []))
            ]

        candidates = {}
        alternates = {}

        for seed in seeds[:8]:
            queue = deque([(seed, [], frozenset({seed}))])

            visited = 0

            while queue and visited < 96:
                identifier, path, ancestors = queue.popleft()

                visited += 1

                if identifier in excerpts:
                    chunk, vector = excerpts[identifier]

                    item = self._evidence(chunk, vector, query_vector)

                    item = {
                        **item,
                        "graph_path": path,
                        "graph_edge": path[-1]["relationship"],
                    }

                    previous = candidates.get(chunk.id)
                    has_relationship = any(
                        hop["relationship"] not in {"SUPPORTED_BY", "NEXT_CHUNK"}
                        for hop in path
                    )
                    item["has_typed_relationship"] = has_relationship
                    priority = (
                        has_relationship,
                        path[-1]["relationship"] != "NEXT_CHUNK",
                        len(path),
                    )
                    if previous is None or priority > (
                        previous["has_typed_relationship"],
                        previous["graph_edge"] != "NEXT_CHUNK",
                        len(previous["graph_path"]),
                    ):
                        candidates[chunk.id] = item
                        if semantic and previous:
                            alternates[chunk.id] = previous
                    elif (
                        semantic
                        and chunk.id not in alternates
                        and path != previous["graph_path"]
                    ):
                        alternates[chunk.id] = item

                    if path[-1]["relationship"] == "NEXT_CHUNK":
                        continue

                if len(path) >= max_hops:
                    continue

                for relationship, target in sorted(
                    graph[identifier], key=lambda pair: (pair[0], names[pair[1]])
                ):
                    if target not in ancestors:
                        hop = {
                            "from": names[identifier],
                            "relationship": relationship,
                            "to": names[target],
                        }

                        queue.append((target, path + [hop], ancestors | {target}))

        ranked = sorted(
            candidates.values(),
            key=lambda chunk: (
                -chunk["ranking_score"]
                - (0.04 if semantic and chunk["has_typed_relationship"] else 0),
                chunk["chunk_id"],
            ),
        )
        if not semantic:
            return ranked[:top_k]
        primary = ranked[:8]
        additional = [
            alternates[UUID(chunk["chunk_id"])]
            for chunk in primary
            if UUID(chunk["chunk_id"]) in alternates
        ][:4]
        ranked_paths = await rerank_graph_paths(
            query, primary + additional + ranked[8:]
        )
        by_chunk = {}
        for candidate in ranked_paths:
            by_chunk.setdefault(candidate["chunk_id"], candidate)
        return list(by_chunk.values())[:top_k]

    async def retrieve_graph_evidence(
        self, query, entities, intent, user_role="Bidder", query_vector=None, top_k=4
    ):

        async with AsyncSessionLocal() as session:
            topic_nodes = (
                await session.scalars(
                    select(GraphNode).where(GraphNode.node_type == "TOPIC")
                )
            ).all()

            topic_ids = [
                topic.id
                for topic in topic_nodes
                if mentions(
                    query, TOPICS.get(topic.name, topic.metadata_.get("aliases", []))
                )
            ]

            if not topic_ids:
                return []

            evidence_node = aliased(GraphNode)

            rows = (
                await session.execute(
                    select(
                        DocumentChunk,
                        DocumentEmbedding.embedding,
                        GraphNode.name,
                        evidence_node.name,
                    )
                    .join(evidence_node, evidence_node.entity_id == DocumentChunk.id)
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .join(GraphEdge, GraphEdge.target_node_id == evidence_node.id)
                    .join(GraphNode, GraphNode.id == GraphEdge.source_node_id)
                    .join(
                        DocumentEmbedding,
                        DocumentEmbedding.chunk_id == DocumentChunk.id,
                    )
                    .where(
                        evidence_node.node_type == "CHUNK",
                        GraphEdge.relationship_type == "SUPPORTED_BY",
                        GraphEdge.source_node_id.in_(topic_ids),
                        audience_filter(user_role),
                        Document.status == "INDEXED",
                    )
                    .distinct()
                    .order_by(GraphNode.name, evidence_node.name)
                )
            ).all()

        if query_vector is None:
            query_vector = embedding_service.embed_text(query)

        evidence = {}
        for chunk, vector, topic_name, excerpt_name in rows:
            item = self._evidence(chunk, vector, query_vector)
            item["graph_path"] = [
                {
                    "from": topic_name,
                    "relationship": "SUPPORTED_BY",
                    "to": excerpt_name,
                }
            ]
            evidence.setdefault(item["chunk_id"], item)

        direct = sorted(
            evidence.values(), key=lambda chunk: chunk["ranking_score"], reverse=True
        )[:top_k]

        if not direct:
            return []

        # Follow one directed continuation from the strongest topical excerpts.

        origin = aliased(GraphNode)

        destination = aliased(GraphNode)

        origin_paths = {
            UUID(chunk["chunk_id"]): chunk["graph_path"] for chunk in direct[:2]
        }

        async with AsyncSessionLocal() as session:
            continuation = (
                await session.execute(
                    select(
                        DocumentChunk,
                        DocumentEmbedding.embedding,
                        origin.entity_id,
                        origin.name,
                        destination.name,
                    )
                    .select_from(GraphEdge)
                    .join(origin, GraphEdge.source_node_id == origin.id)
                    .join(destination, GraphEdge.target_node_id == destination.id)
                    .join(DocumentChunk, DocumentChunk.id == destination.entity_id)
                    .join(
                        DocumentEmbedding,
                        DocumentEmbedding.chunk_id == DocumentChunk.id,
                    )
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .where(
                        GraphEdge.relationship_type == "NEXT_CHUNK",
                        origin.entity_id.in_(origin_paths),
                        destination.node_type == "CHUNK",
                        audience_filter(user_role),
                        Document.status == "INDEXED",
                    )
                    .distinct()
                    .order_by(origin.entity_id, destination.name)
                )
            ).all()

        merged = {chunk["chunk_id"]: chunk for chunk in direct}

        for chunk, vector, origin_id, origin_name, destination_name in continuation:
            item = self._evidence(chunk, vector, query_vector)

            item["graph_edge"] = "NEXT_CHUNK"
            item["graph_path"] = [
                *origin_paths[origin_id],
                {
                    "from": origin_name,
                    "relationship": "NEXT_CHUNK",
                    "to": destination_name,
                },
            ]
            merged.setdefault(item["chunk_id"], item)

        return sorted(
            merged.values(), key=lambda chunk: chunk["ranking_score"], reverse=True
        )[:top_k]

    @staticmethod
    def _evidence(chunk, vector, query_vector):

        score = sum(a * b for a, b in zip(query_vector, vector, strict=True))
        body = re.sub(PDF_PAGE_HEADER, "", chunk.content, flags=re.I).strip()
        penalty = SHORT_EVIDENCE_PENALTY if len(body) < SHORT_EVIDENCE_LENGTH else 0

        return {
            "chunk_id": str(chunk.id),
            "chunk_index": chunk.chunk_index,
            "question": chunk.question,
            "content": chunk.content,
            "page_number": chunk.page_number,
            "file_name": chunk.metadata_["file_name"],
            "similarity_score": round(score, 4),
            "ranking_score": round(score - penalty, 4),
            "metadata": chunk.metadata_,
            "retrieval_source": "KNOWLEDGE_GRAPH",
        }


graph_service = GraphService()
