"""Build the app's authoritative manual corpus and evidence graph."""

import asyncio
import hashlib
import io
import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models import (
    Document,
    DocumentChunk,
    DocumentEmbedding,
    GraphEdge,
    GraphNode,
    KnowledgeSource,
)
from app.services.classification.query_understanding import ENTITY_RULES
from app.services.embedding.embedding_service import embedding_service
from app.services.ingestion.audience_review import (
    load_audience_review,
    passage_id,
    source_audience,
    unresolved_audience,
)
from app.services.ingestion.knowledge_ontology import VERSION as ONTOLOGY_VERSION
from app.services.ingestion.knowledge_ontology import synchronize_ontology
from sqlalchemy import func, select, text, update

MANUAL_DIR = Path(__file__).resolve().parents[4] / "manual"
CORPUS_VERSION = "manual-v3"
AUDIENCE_VERSION = "2026-11-27-r2"
BIDDERS = ("Bidder", "Foreign Bidder")
GENERAL = ("GENERAL",)
DEPARTMENT = ("Department User",)

MANUAL_AUDIENCES = {
    "Bid submission with NDA.pdf": BIDDERS,
    "Bid submission_2 Stage Bidding.pdf": BIDDERS,
    "Bidder user manual for QCBS flow.pdf": BIDDERS,
    "Bidder_Enrollment_Manual.pdf": BIDDERS,
    "ChecklistForBidders.pdf": BIDDERS,
    "ChecklistForDepartmentUsers.pdf": DEPARTMENT,
    "eProcSupport-L1-SoP-ver-1.1-2024-July18-accepted.pdf": ("ADMIN",),
    "FAQ.docx": GENERAL,
}


async def retire_previous_corpus(session):
    """Remove superseded manual versions and their disconnected graph snapshots."""
    active = await session.scalars(
        select(Document.id).where(Document.status == "INDEXED")
    )
    snapshot = uuid5(
        NAMESPACE_URL, ONTOLOGY_VERSION + ":" + ",".join(sorted(map(str, active)))
    )
    await session.execute(
        text("""
        DELETE FROM graph_nodes WHERE entity_id IN (
            SELECT id FROM documents WHERE status = 'ARCHIVED'
            UNION ALL
            SELECT c.id FROM document_chunks c JOIN documents d ON d.id = c.document_id
            WHERE d.status = 'ARCHIVED'
        )
    """)
    )
    await session.execute(
        text("""
        DELETE FROM graph_nodes n
        WHERE n.metadata->>'ontology_snapshot' <> :snapshot
           OR (
                n.node_type = 'TOPIC' AND NOT n.metadata ? 'ontology_snapshot'
                AND NOT EXISTS (SELECT 1 FROM graph_edges e WHERE e.source_node_id = n.id)
           )
    """),
        {"snapshot": str(snapshot)},
    )
    await session.execute(text("DELETE FROM documents WHERE status = 'ARCHIVED'"))


TOPICS = {
    "Digital signature and token": ENTITY_RULES["DSC"],
    "Java configuration": ENTITY_RULES["JRE"],
    "Browser configuration": ENTITY_RULES["Browser"],
    "Earnest money and exemptions": [
        "emd",
        "earnest money",
        "exemption",
        "msme",
        "bank guarantee",
    ],
    "Bill of quantities and price bid": [
        "boq",
        "bill of quantities",
        "price bid",
        "financial bid",
    ],
    "Tender notices and amendments": [
        "corrigendum",
        "tender notice",
        "critical dates",
        "closing date",
    ],
    "Bid preparation and submission": [
        "bid submission",
        "submit bid",
        "freeze bid",
        "upload document",
    ],
    "Bid opening and evaluation": [
        "bid opener",
        "bid opening",
        "evaluation",
        "comparative chart",
    ],
    "Bidder enrollment and accounts": [
        "enrollment",
        "enrolment",
        "register",
        "password",
        "login",
        "profile",
    ],
    "Foreign bidder requirements": [
        "foreign bidder",
        "foreign currency",
        "international bidder",
        "outside india",
    ],
    "Non-disclosure agreement": [
        "nda",
        "non disclosure agreement",
        "non-disclosure agreement",
    ],
    "Two-stage bidding": [
        "two stage",
        "two-stage",
        "2 stage",
        "stage 2",
        "second round",
        "first stage",
        "second stage",
    ],
    "Quality and cost based selection": [
        "qcbs",
        "quality and cost based selection",
        "technical score",
    ],
    "Support desk and escalation": [
        "helpdesk",
        "help desk",
        "escalation",
        "support desk",
        "service desk",
    ],
    "Portal time and navigation": [
        "standard time",
        "date and time",
        "time format",
        "site map",
    ],
}
logger = logging.getLogger(__name__)


@dataclass
class Passage:
    content: str
    section: str
    page: int | None = None
    item: int | None = None
    question: str | None = None
    kind: str = "text"


def mentions(value, terms):
    return any(
        re.search(r"\b" + re.escape(term) + r"\b", value, re.IGNORECASE)
        for term in terms
    )


def make_ocr_engine():
    from rapidocr import RapidOCR

    return RapidOCR(
        params={
            "EngineConfig.onnxruntime.intra_op_num_threads": 2,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        }
    )


def ocr_image(image, engine, cache):
    import numpy as np

    image = image.convert("RGB")
    if min(image.size) < 28 or max(image.size) < 125:
        return ""
    key = (image.size, hashlib.sha256(image.tobytes()).digest())
    if key not in cache:
        image.thumbnail((1900, 1900))
        result = engine(np.asarray(image)[:, :, ::-1].copy(), use_cls=False)
        cache[key] = "\n".join(result.txts or ())
    return cache[key]


def extract_manual(path, engine, cache):
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        pages = PdfReader(path).pages
        for number, page in enumerate(pages, 1):
            native = (page.extract_text() or "").strip()
            images = []
            for embedded in page.images:
                extracted = ocr_image(embedded.image, engine, cache)
                if extracted and extracted not in images:
                    images.append(extracted)
            if not native and not images:
                raise ValueError(f"No text recovered from {path.name}, page {number}")
            if native:
                yield Passage(native, f"Page {number}", page=number)
            for index, recovered in enumerate(images, 1):
                yield Passage(
                    recovered,
                    f"Page {number}, screenshot {index}",
                    page=number,
                    kind="ocr",
                )
        return

    from docx import Document as WordDocument
    from docx.table import Table
    from PIL import Image

    document = WordDocument(path)
    heading = "Introduction"
    table_number = 0
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            table_number += 1
            paragraphs = [
                "".join(p.xpath(".//w:t/text()")).strip()
                for p in block._element.xpath(".//w:p")
            ]
            paragraphs = [value for value in paragraphs if value]
            if paragraphs:
                yield Passage(
                    "\n".join(paragraphs),
                    heading,
                    item=table_number,
                    question=paragraphs[0],
                )
        elif block.text.strip():
            value = block.text.strip()
            if block.style and (
                "heading" in block.style.name.lower() or block.style.name == "Title"
            ):
                heading = value
            yield Passage(value, heading)
    seen = set()
    for section in document.sections:
        for part in (
            section.header,
            section.first_page_header,
            section.even_page_header,
            section.footer,
            section.first_page_footer,
            section.even_page_footer,
        ):
            value = "\n".join(p.text for p in part.paragraphs if p.text.strip())
            if value and value not in seen:
                seen.add(value)
                yield Passage(value, "Header or footer")
    for rel in document.part.rels.values():
        if rel.reltype.endswith("/image") and not rel.is_external:
            value = ocr_image(
                Image.open(io.BytesIO(rel.target_part.blob)), engine, cache
            )
            if value:
                yield Passage(value, "Embedded image", kind="ocr")


def split_text(value, tokenizer, limit):
    if len(tokenizer.encode(value, add_special_tokens=False)) <= limit:
        return [value]
    offsets = tokenizer(value, add_special_tokens=False, return_offsets_mapping=True)[
        "offset_mapping"
    ]
    result = []
    start = 0
    while start < len(offsets):
        end = min(start + limit, len(offsets))
        if end == len(offsets):
            result.append(value[offsets[start][0] :].strip())
            break
        start_char, end_char = offsets[start][0], offsets[end][0]
        boundary = max(
            value.rfind("\n", offsets[start + limit // 2][0], end_char),
            value.rfind(". ", offsets[start + limit // 2][0], end_char),
        )
        if boundary > start_char:
            end = next(
                (i for i in range(start + limit // 2, end) if offsets[i][0] > boundary),
                end,
            )
            end_char = offsets[end][0]
        result.append(value[start_char:end_char].strip())
        start = max(start + 1, end - 24)
    return result


async def indexed_manifest(session, audience_version=AUDIENCE_VERSION):
    records = (
        await session.execute(
            select(
                Document.file_name,
                Document.checksum,
                Document.version,
                func.count(func.distinct(DocumentChunk.id)),
                func.count(func.distinct(DocumentEmbedding.id)),
                func.count(GraphNode.id),
                func.count(func.distinct(DocumentEmbedding.id)).filter(
                    DocumentEmbedding.embedding_model == embedding_service.model_name
                ),
                func.count(func.distinct(DocumentChunk.id)).filter(
                    DocumentChunk.metadata_["audience_version"].as_string()
                    == audience_version
                ),
            )
            .join(DocumentChunk, DocumentChunk.document_id == Document.id, isouter=True)
            .join(
                DocumentEmbedding,
                DocumentEmbedding.chunk_id == DocumentChunk.id,
                isouter=True,
            )
            .join(
                GraphNode,
                (GraphNode.entity_id == DocumentChunk.id)
                & (GraphNode.node_type == "CHUNK"),
                isouter=True,
            )
            .where(Document.status == "INDEXED")
            .group_by(Document.id)
        )
    ).all()
    return {
        name: checksum
        for name, checksum, version, chunks, vectors, nodes, model, audience_version in records
        if version == CORPUS_VERSION
        and chunks > 0
        and chunks == vectors == nodes == model == audience_version
    }, len(records)


async def ensure_manual_corpus(passages=None, expected_checksums=None):
    review = load_audience_review()
    if review is None:
        raise RuntimeError("Generate Groq audience labels through python setup_db.py.")
    audience_version = review.version
    paths = {
        path.name: path
        for path in MANUAL_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in {".pdf", ".docx"}
    }
    if paths.keys() != MANUAL_AUDIENCES.keys():
        raise RuntimeError(
            f"Manual inventory mismatch: {sorted(paths.keys() ^ MANUAL_AUDIENCES.keys())}"
        )
    checksums = {
        name: hashlib.sha256(path.read_bytes()).hexdigest()
        for name, path in paths.items()
    }

    if expected_checksums is not None and expected_checksums != checksums:
        raise RuntimeError("Manual files changed during audience labeling.")

    async with AsyncSessionLocal() as session:
        await session.execute(text("SELECT pg_advisory_xact_lock(78294132)"))
        manifest, count = await indexed_manifest(session, audience_version)
        if manifest == checksums and count == len(paths):
            return

        engine = make_ocr_engine() if passages is None else None
        tokenizer = embedding_service._get_model().tokenizer
        cache = {}
        prepared = []
        for name, path in sorted(paths.items()):
            chunks = []
            extracted = (
                extract_manual(path, engine, cache)
                if passages is None
                else passages[name]
            )
            for passage in extracted:
                roles = source_audience(
                    name, passage.page or passage.item, passage.content, passage.kind
                ) or review.roles_for(passage_id(name, passage), MANUAL_AUDIENCES[name])
                if not roles:
                    roles = unresolved_audience(
                        name,
                        passage.page or passage.item,
                        passage.kind,
                        passage.section,
                        MANUAL_AUDIENCES[name],
                    )
                for fragment in split_text(passage.content, tokenizer, 360):
                    chunks.append((passage, fragment, roles))
            if not chunks:
                raise ValueError(f"No passages recovered from {name}")
            documents = [
                value
                if not p.question or value.startswith(p.question)
                else f"{p.question}\n{value}"
                for p, value, _ in chunks
            ]
            vectors = embedding_service.embed_batch(documents)
            if len(vectors) != len(chunks) or any(
                len(vector) != settings.EMBEDDING_DIMENSION for vector in vectors
            ):
                raise RuntimeError(f"Embedding coverage check failed for {name}")
            prepared.append((name, chunks, vectors))
            logger.info(
                "%s: %s chunks, %s text-bearing image chunks",
                name,
                len(chunks),
                sum(p.kind == "ocr" for p, _, _ in chunks),
            )

        if load_audience_review() != review:
            raise RuntimeError("The audience review changed during indexing.")
        if await asyncio.to_thread(source_checksums) != checksums:
            raise RuntimeError("Manual files changed during indexing.")
        await session.execute(
            update(Document)
            .where(Document.status == "INDEXED")
            .values(status="ARCHIVED")
        )
        existing_sources = {
            source.source_name: source
            for source in (await session.scalars(select(KnowledgeSource))).all()
        }
        topics = {}
        edges = []
        for name, chunks, vectors in prepared:
            source = existing_sources.get(name)
            if source is None:
                source = KnowledgeSource(
                    source_name=name, source_type="MANUAL", location=f"manual/{name}"
                )
                session.add(source)
            document = Document(
                id=uuid4(),
                source=source,
                title=Path(name).stem,
                file_name=name,
                document_type=Path(name).suffix[1:].upper(),
                checksum=checksums[name],
                version=CORPUS_VERSION,
                status="INDEXED",
            )
            session.add(document)
            document_node = GraphNode(
                id=uuid4(),
                name=document.title,
                node_type="DOCUMENT",
                entity_id=document.id,
                metadata_={"file_name": name},
            )
            session.add(document_node)
            previous = None
            for index, ((passage, fragment, roles), vector) in enumerate(
                zip(chunks, vectors), 1
            ):
                role_label = (
                    (roles[0] if len(roles) == 1 else "Shared")
                    if roles
                    else "Unreviewed"
                )
                meta = {
                    "file_name": name,
                    "audience_roles": list(roles),
                    "user_role": role_label,
                    "item_number": passage.item or index,
                    "locator": passage.section,
                    "extraction": passage.kind,
                    "audience_version": audience_version,
                    "audience_passage_id": passage_id(name, passage),
                }
                chunk = DocumentChunk(
                    id=uuid4(),
                    document=document,
                    chunk_index=index,
                    content=fragment,
                    question=passage.question,
                    page_number=passage.page,
                    section_title=passage.section[:255],
                    token_count=len(
                        tokenizer.encode(fragment, add_special_tokens=False)
                    ),
                    metadata_=meta,
                )
                session.add(chunk)
                session.add(
                    DocumentEmbedding(
                        chunk=chunk,
                        embedding=vector,
                        embedding_model=embedding_service.model_name,
                    )
                )
                chunk_node = GraphNode(
                    id=uuid4(),
                    name=f"{document.title[:175]} · {passage.section[:50]} · {index}",
                    node_type="CHUNK",
                    entity_id=chunk.id,
                    metadata_=meta,
                )
                session.add(chunk_node)
                edges.append(
                    GraphEdge(
                        source_node_id=document_node.id,
                        target_node_id=chunk_node.id,
                        relationship_type="CONTAINS",
                    )
                )
                if previous:
                    edges.append(
                        GraphEdge(
                            source_node_id=previous,
                            target_node_id=chunk_node.id,
                            relationship_type="NEXT_CHUNK",
                        )
                    )
                previous = chunk_node.id
                for topic, terms in TOPICS.items():
                    if not mentions(fragment, terms):
                        continue
                    if topic not in topics:
                        topics[topic] = GraphNode(
                            id=uuid4(),
                            name=topic,
                            node_type="TOPIC",
                            metadata_={"aliases": terms},
                        )
                        session.add(topics[topic])
                    edges.append(
                        GraphEdge(
                            source_node_id=topics[topic].id,
                            target_node_id=chunk_node.id,
                            relationship_type="SUPPORTED_BY",
                        )
                    )
        await session.flush()
        session.add_all(edges)
        await session.flush()
        await synchronize_ontology(session)
        await retire_previous_corpus(session)
        await session.commit()


def audience_filter(role):
    labels = DocumentChunk.metadata_["audience_roles"]
    return labels.contains(["GENERAL"]) | labels.contains([role])


def source_checksums():
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in MANUAL_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".pdf", ".docx"}
    }


@lru_cache(maxsize=64)
def stat_digest(path, size, modified, changed):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def readiness_checksums():
    checksums = {}
    for path in MANUAL_DIR.iterdir():
        if path.is_file() and path.suffix.lower() in {".pdf", ".docx"}:
            info = path.stat()
            checksums[path.name] = stat_digest(
                path, info.st_size, info.st_mtime_ns, info.st_ctime_ns
            )
    return checksums


async def corpus_ready():
    try:
        checksums = await asyncio.to_thread(readiness_checksums)
        review = load_audience_review()
        audience_version = review.version if review else AUDIENCE_VERSION
        async with AsyncSessionLocal() as session:
            indexed, count = await indexed_manifest(session, audience_version)
            docs = select(Document.id).where(Document.status == "INDEXED")
            visible = select(DocumentChunk.id).where(
                DocumentChunk.document_id.in_(docs)
            )
            contained = (
                select(GraphNode.entity_id)
                .join(GraphEdge, GraphEdge.target_node_id == GraphNode.id)
                .where(
                    GraphNode.node_type == "CHUNK",
                    GraphEdge.relationship_type == "CONTAINS",
                )
            )
            missing = await session.scalar(
                select(func.count())
                .select_from(DocumentChunk)
                .where(DocumentChunk.id.in_(visible), ~DocumentChunk.id.in_(contained))
            )
            if missing:
                return False
        return (
            checksums.keys() == MANUAL_AUDIENCES.keys()
            and indexed == checksums
            and count == len(checksums)
        )
    except Exception:
        logger.exception("Could not verify corpus readiness")
        return False


async def refresh_source_audiences():
    """Apply source-verified audience corrections to the existing index."""
    review = load_audience_review()
    if review is None:
        raise RuntimeError("The Groq audience manifest is missing.")
    checksums = source_checksums()
    async with AsyncSessionLocal() as session:
        await session.execute(text("SELECT pg_advisory_xact_lock(78294132)"))
        indexed = dict(
            (
                await session.execute(
                    select(Document.file_name, Document.checksum).where(
                        Document.status == "INDEXED"
                    )
                )
            ).all()
        )
        if checksums != indexed or checksums.keys() != MANUAL_AUDIENCES.keys():
            raise RuntimeError(
                "Manual files changed. Run setup_db.py to rebuild the index."
            )

        rows = (
            await session.execute(
                select(Document.file_name, DocumentChunk, GraphNode)
                .join(DocumentChunk)
                .join(
                    GraphNode,
                    (GraphNode.entity_id == DocumentChunk.id)
                    & (GraphNode.node_type == "CHUNK"),
                )
                .where(Document.status == "INDEXED")
                .order_by(DocumentChunk.chunk_index)
            )
        ).all()
        groups = defaultdict(list)
        for filename, chunk, node in rows:
            groups[filename, chunk.metadata_["audience_passage_id"]].append(
                (chunk, node)
            )
        changed = 0
        for (filename, identifier), group in groups.items():
            first = group[0][0]
            meta = first.metadata_
            content = " ".join(chunk.content for chunk, _ in group)
            roles = source_audience(
                filename,
                first.page_number or meta.get("item_number"),
                content,
                meta.get("extraction"),
            ) or review.roles_for(identifier, MANUAL_AUDIENCES[filename])
            if not roles:
                roles = unresolved_audience(
                    filename,
                    first.page_number or meta.get("item_number"),
                    meta.get("extraction"),
                    meta.get("locator"),
                    MANUAL_AUDIENCES[filename],
                )
            for chunk, node in group:
                previous = chunk.metadata_
                changed += previous.get("audience_roles") != list(roles)
                chunk.metadata_ = {
                    **previous,
                    "audience_roles": list(roles),
                    "user_role": (roles[0] if len(roles) == 1 else "Shared")
                    if roles
                    else "Unreviewed",
                    "audience_version": review.version,
                }
                node.metadata_ = chunk.metadata_
        await session.flush()
        await synchronize_ontology(session)
        await session.commit()
        return changed
