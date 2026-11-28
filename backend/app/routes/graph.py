from app.core.auth import require_user
from app.core.database import AsyncSessionLocal
from app.models import Document, DocumentChunk, GraphEdge, GraphNode
from app.services.ingestion.manual_corpus import audience_filter, corpus_ready
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select

router = APIRouter()


@router.get("/api/v1/graph/visualize")
async def get_knowledge_graph_data(user=Depends(require_user)):
    if not await corpus_ready():
        raise HTTPException(503, "The manual index is unavailable.")
    async with AsyncSessionLocal() as session:
        visible_chunks = (
            select(DocumentChunk.id).join(Document).where(Document.status == "INDEXED")
        )
        if user["role"] != "ADMIN":
            visible_chunks = visible_chunks.where(audience_filter(user["role"]))
        visible = set(
            (
                await session.scalars(
                    select(GraphNode.id).where(
                        GraphNode.node_type == "CHUNK",
                        GraphNode.entity_id.in_(visible_chunks),
                    )
                )
            ).all()
        )
        edge_rows = (
            await session.scalars(
                select(GraphEdge).where(
                    GraphEdge.target_node_id.in_(visible),
                    or_(
                        GraphEdge.relationship_type != "NEXT_CHUNK",
                        GraphEdge.source_node_id.in_(visible),
                    ),
                )
            )
        ).all()
        visible.update(edge.source_node_id for edge in edge_rows)
        scoped = select(GraphNode.id).where(
            GraphNode.id.in_(visible),
            or_(
                GraphNode.node_type.in_(("ISSUE", "PROCEDURE", "CONDITION", "RULE")),
                (GraphNode.node_type == "TOPIC")
                & (GraphNode.metadata_["generated_by"].as_string() == "groq"),
            ),
        )
        role_ids = select(GraphNode.id).where(GraphNode.node_type == "ROLE")
        if user["role"] != "ADMIN":
            role_ids = role_ids.where(GraphNode.name == user["role"])
        ontology_edges = (
            await session.scalars(
                select(GraphEdge).where(
                    GraphEdge.target_node_id.in_(scoped),
                    or_(
                        GraphEdge.source_node_id.in_(scoped),
                        (GraphEdge.relationship_type == "MAY_ACCESS")
                        & GraphEdge.source_node_id.in_(role_ids),
                    ),
                )
            )
        ).all()
        edge_rows.extend(ontology_edges)
        visible.update(edge.source_node_id for edge in ontology_edges)
        nodes_res = await session.execute(
            select(GraphNode).where(GraphNode.id.in_(visible))
        )
        nodes = [
            {
                "id": str(n.id),
                "name": n.name,
                "node_type": n.node_type,
                "description": n.description,
            }
            for n in nodes_res.scalars().all()
        ]

        edges = [
            {
                "id": str(e.id),
                "source": str(e.source_node_id),
                "target": str(e.target_node_id),
                "relationship_type": e.relationship_type,
                "weight": e.weight,
            }
            for e in edge_rows
        ]

        return {
            "total_nodes": len(nodes),
            "total_edges": len(edges),
            "nodes": nodes,
            "edges": edges,
        }
