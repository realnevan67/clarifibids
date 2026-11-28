import logging

from app.core.database import AsyncSessionLocal, Base, async_engine
from app.models import QueryCategory, Role
from app.services.ingestion.audience_review import REVIEW_FILE, load_audience_review
from app.services.ingestion.knowledge_ontology import synchronize_ontology
from app.services.ingestion.manual_corpus import (
    MANUAL_AUDIENCES,
    MANUAL_DIR,
    corpus_ready,
    ensure_manual_corpus,
    refresh_source_audiences,
    retire_previous_corpus,
    source_checksums,
)
from sqlalchemy import func, select, text

logger = logging.getLogger(__name__)


async def ensure_database_initialized():
    """Create the schema and seed roles without indexing any files."""
    logger.info("Verifying database schema, roles, and indexed chunks...")

    # 1. Ensure all schema tables exist
    async with async_engine.begin() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(78294132)"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
        column_type = await conn.scalar(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'document_embeddings'::regclass AND attname = 'embedding'"
            )
        )
        if column_type == "double precision[]":
            from app.core.config import settings

            dimension = int(settings.EMBEDDING_DIMENSION)
            await conn.execute(
                text(
                    f"ALTER TABLE document_embeddings ALTER COLUMN embedding "
                    f"TYPE vector({dimension}) USING embedding::vector({dimension})"
                )
            )
        for ddl in (
            "CREATE INDEX IF NOT EXISTS ix_graph_edges_source_type ON graph_edges (source_node_id, relationship_type)",
            "CREATE INDEX IF NOT EXISTS ix_graph_edges_target_type ON graph_edges (target_node_id, relationship_type)",
            "CREATE INDEX IF NOT EXISTS ix_graph_nodes_entity ON graph_nodes (entity_id, node_type)",
            "CREATE INDEX IF NOT EXISTS ix_document_chunks_document ON document_chunks (document_id)",
            "CREATE INDEX IF NOT EXISTS ix_document_embeddings_cosine ON document_embeddings USING hnsw (embedding vector_cosine_ops)",
        ):
            await conn.execute(text(ddl))

    # 2. Seed roles & categories & admin user if missing
    async with AsyncSessionLocal() as session:
        role_res = await session.execute(select(func.count(Role.id)))
        role_count = role_res.scalar() or 0
        if role_count == 0:
            logger.info("Seeding initial roles and query categories...")
            roles = [
                Role(
                    name="Bidder",
                    is_business_role=True,
                    description="Standard Indian Domestic Bidder",
                ),
                Role(
                    name="Foreign Bidder",
                    is_business_role=True,
                    description="International Bidder Regulations",
                ),
                Role(
                    name="Department User",
                    is_business_role=True,
                    description="Procuring Entity Official",
                ),
                Role(
                    name="ADMIN",
                    is_business_role=False,
                    description="System Administration",
                ),
            ]
            session.add_all(roles)

            categories = [
                QueryCategory(
                    name="Portal Guidelines & Procurement Terms",
                    description="General terms, standard IST time, basic features",
                ),
                QueryCategory(
                    name="Portal Usage & User Management",
                    description="Bidder enrollment, login, registration, password recovery",
                ),
                QueryCategory(
                    name="Technical Assistance",
                    description="DSC detection, JRE setup, browser, OS, driver configuration",
                ),
                QueryCategory(
                    name="Tender & Bid Information",
                    description="Tender search, bid submission, BOQ, EMD fee, corrigenda, covers",
                ),
                QueryCategory(
                    name="Security Information",
                    description="Digital signatures, encryption, CA validity, tamper prevention",
                ),
                QueryCategory(
                    name="Foreign Bidder Information",
                    description="International vendor guidelines, foreign currency, foreign DSC",
                ),
            ]
            session.add_all(categories)
            await session.commit()
            logger.info("Roles and categories seeded successfully.")


async def refresh_ontology():
    async with AsyncSessionLocal() as session:
        await session.execute(text("SELECT pg_advisory_xact_lock(78294132)"))
        count = await synchronize_ontology(session)
        await retire_previous_corpus(session)
        await session.commit()
        return count


async def extract_and_refresh_graph(limit=None, filename=None):
    from app.services.ingestion.llm_graph import extract_chunk_graphs

    try:
        count = await extract_chunk_graphs(limit, filename)
        logger.info("Validated Groq graph extraction for %s excerpts.", count)
    finally:
        await refresh_ontology()


async def synchronize(*, build_graph=True):
    missing = sorted(
        name for name in MANUAL_AUDIENCES if not (MANUAL_DIR / name).is_file()
    )
    if missing:
        raise RuntimeError(
            f"Missing source files in {MANUAL_DIR}: {', '.join(missing)}"
        )
    await ensure_database_initialized()
    if load_audience_review() and await corpus_ready():
        if build_graph:
            await extract_and_refresh_graph()
        return

    from label_audiences import generate_audience_manifest

    previous = REVIEW_FILE.read_bytes() if REVIEW_FILE.exists() else None
    checksums = source_checksums()
    passages = {}
    labelled, unlabelled = await generate_audience_manifest(passages=passages)
    try:
        await ensure_manual_corpus(passages, checksums)
    except Exception:
        if previous is None:
            REVIEW_FILE.unlink(missing_ok=True)
        else:
            restore = REVIEW_FILE.with_suffix(".restore.tmp")
            restore.write_bytes(previous)
            restore.replace(REVIEW_FILE)
        raise
    logger.info(
        "Published %s Groq labels. %s passages have no audience.", labelled, unlabelled
    )
    if build_graph:
        await extract_and_refresh_graph()


if __name__ == "__main__":
    import asyncio

    logging.basicConfig(level=logging.INFO)
    import argparse

    parser = argparse.ArgumentParser(
        description="Synchronize the eight-manual knowledge base."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--ontology-only",
        action="store_true",
        help="Generate reviewed graph relationships from the current index.",
    )
    mode.add_argument(
        "--extract-graph",
        action="store_true",
        help="Extract graph facts from the current index.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Maximum number of uncached excerpts for --extract-graph.",
    )
    parser.add_argument("--file", help="One indexed manual for --extract-graph.")
    mode.add_argument(
        "--refresh-audiences",
        action="store_true",
        help="Apply source-verified audience corrections to the active index.",
    )
    mode.add_argument(
        "--index-only",
        action="store_true",
        help="Publish the manual index and base graph before running enrichment separately.",
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive.")
    if not args.extract_graph and (args.limit is not None or args.file):
        parser.error("--limit and --file require --extract-graph.")
    if args.refresh_audiences:
        print(
            f"Updated audience labels on {asyncio.run(refresh_source_audiences())} chunks."
        )
    elif args.extract_graph:
        asyncio.run(extract_and_refresh_graph(args.limit, args.file))
    elif args.ontology_only:
        print(
            f"Published {asyncio.run(refresh_ontology())} reviewed knowledge entities."
        )
    else:
        asyncio.run(synchronize(build_graph=not args.index_only))
