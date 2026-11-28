from pathlib import Path
from urllib.parse import quote
from uuid import UUID

from app.core.auth import require_admin_user, require_user
from app.core.database import AsyncSessionLocal
from app.models import Document, DocumentChunk
from app.services.ingestion.audience_review import load_audience_review
from app.services.ingestion.manual_corpus import (
    CORPUS_VERSION,
    MANUAL_AUDIENCES,
    MANUAL_DIR,
    audience_filter,
    corpus_ready,
)
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func, select

router = APIRouter()


def find_document_file(file_name: str) -> Path | None:
    if file_name not in MANUAL_AUDIENCES:
        return None
    path = MANUAL_DIR / file_name
    return path if path.is_file() else None


@router.post(
    "/api/v1/admin/documents/upload", dependencies=[Depends(require_admin_user)]
)
async def upload_document():
    raise HTTPException(
        status_code=403, detail="Only the eight files in the manual folder are indexed."
    )


@router.get("/api/v1/admin/documents", dependencies=[Depends(require_admin_user)])
async def list_documents():
    """Admin-only endpoint to view registered documents and chunk statistics."""
    async with AsyncSessionLocal() as session:
        stmt = (
            select(
                Document.id,
                Document.title,
                Document.file_name,
                Document.document_type,
                Document.status,
                Document.created_at,
                func.count(DocumentChunk.id).label("chunk_count"),
            )
            .outerjoin(DocumentChunk, Document.id == DocumentChunk.document_id)
            .where(Document.status == "INDEXED")
            .group_by(Document.id)
            .order_by(Document.created_at.desc())
        )
        res = await session.execute(stmt)
        docs = [
            {
                "id": str(row.id),
                "title": row.title,
                "file_name": row.file_name,
                "document_type": row.document_type,
                "status": row.status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "chunk_count": row.chunk_count,
            }
            for row in res.all()
        ]
        return {"documents": docs}


@router.get("/api/v1/documents/view/{file_name}")
async def view_document(file_name: str, user=Depends(require_user)):
    path = find_document_file(file_name)
    if not path:
        raise HTTPException(status_code=404, detail="Manual not found.")
    if not await corpus_ready():
        raise HTTPException(503, "The manual index is unavailable.")
    if user["role"] != "ADMIN":
        async with AsyncSessionLocal() as session:
            restricted = await session.scalar(
                select(DocumentChunk.id)
                .join(Document)
                .where(
                    Document.file_name == file_name,
                    Document.status == "INDEXED",
                    audience_filter(user["role"]).is_not(True),
                )
                .limit(1)
            )
        if restricted:
            raise HTTPException(
                403,
                "This manual includes material for other audiences. Open a cited excerpt.",
            )
    return FileResponse(
        path,
        filename=path.name,
        content_disposition_type="inline" if path.suffix == ".pdf" else "attachment",
    )


@router.get("/api/v1/documents/preview")
async def get_document_page_preview(
    file_name: str,
    page_number: int | None = Query(None, ge=1),
    item_number: int | None = Query(None, ge=1),
    chunk_id: UUID | None = None,
    user=Depends(require_user),
):
    if file_name not in MANUAL_AUDIENCES or (
        not chunk_id and not find_document_file(file_name)
    ):
        raise HTTPException(status_code=404, detail="Manual not found.")

    reviewed = load_audience_review()
    if reviewed and not await corpus_ready():
        raise HTTPException(503, "The reviewed manual index is unavailable.")

    async with AsyncSessionLocal() as session:
        base = (
            select(DocumentChunk).join(Document).where(Document.file_name == file_name)
        )
        if not chunk_id or (reviewed and user["role"] != "ADMIN"):
            base = base.where(
                Document.version == CORPUS_VERSION, Document.status == "INDEXED"
            )
        if user["role"] != "ADMIN":
            base = base.where(audience_filter(user["role"]))
        if chunk_id:
            selected = (
                await session.scalars(base.where(DocumentChunk.id == chunk_id))
            ).first()
            if not selected:
                raise HTTPException(status_code=404, detail="Manual excerpt not found.")
            page_number = selected.page_number
        else:
            selected = None
        match = base
        if selected is not None:
            match = match.where(DocumentChunk.id == selected.id)
        elif page_number is not None:
            match = match.where(DocumentChunk.page_number == page_number)
        elif item_number is not None:
            match = match.where(
                DocumentChunk.metadata_["item_number"].as_integer() == item_number
            )
        chunks = (
            await session.scalars(match.order_by(DocumentChunk.chunk_index))
        ).all()
        if not chunks:
            raise HTTPException(status_code=404, detail="Manual excerpt not found.")
        total_pages = await session.scalar(
            select(func.max(DocumentChunk.page_number)).where(
                DocumentChunk.document_id == chunks[0].document_id
            )
        )

    return {
        "file_name": file_name,
        "page_number": page_number,
        "total_pages": total_pages,
        "locator": selected.section_title if selected else chunks[0].section_title,
        "highlight_clause": selected.question if selected else chunks[0].question,
        "page_text": "\n\n".join(chunk.content for chunk in chunks),
        "download_url": f"/api/v1/documents/view/{quote(file_name)}",
    }
