# ClarifiBids

ClarifiBids answers GePNIC procurement questions using eight local manuals in `manual/`. Bidders, foreign bidders, and department users get answers grounded in the excerpts their accounts can access. The chat shows the retrieval route, numbered sources, and graph paths when graph evidence is available.

## 1. Ingest the manuals

`python setup_db.py` prepares PostgreSQL, checks whether the active corpus matches the files, and builds or refreshes the index. The allowlist names all eight files. PDF extraction reads native text with pypdf and uses RapidOCR on embedded images. DOCX extraction reads paragraphs, FAQ tables, headers, footers, and embedded images. Chunks keep source metadata such as the file, page or FAQ entry, OCR locator, and audience. [Index entry point](backend/setup_db.py#L135) · [Manual allowlist](backend/app/services/ingestion/manual_corpus.py#L43) · [Extraction](backend/app/services/ingestion/manual_corpus.py#L214)

### 1a. Index the eight source files

`synchronize()` checks the allowlist and database before indexing. `generate_audience_manifest()` extracts the files and stores the resulting passages in memory. It sends eligible passages to Groq for audience labels. `ensure_manual_corpus()` then turns those passages into the searchable index. An existing index is reused when its files and metadata still match. [Setup and indexing calls](backend/setup_db.py#L135-L156) · [Extraction and labelling loop](backend/label_audiences.py#L124-L170)

```python
pages = PdfReader(path).pages
for number, page in enumerate(pages, 1):
    native = (page.extract_text() or "").strip()
    images = []
    for embedded in page.images:
        extracted = ocr_image(embedded.image, engine, cache)
```

[PDF native-text and screenshot extraction](backend/app/services/ingestion/manual_corpus.py#L218-L223)

### 1b. Attach audience roles and split into chunks

Groq reads eligible extracted passages before Python splits them and suggests audiences with supporting quotes. Python checks that the quote appears in the passage and that the proposed roles fit the manual's scope. The indexer can apply known source-specific rules or the reviewed fallback scope. Each fragment inherits the passage's roles and keeps its page, FAQ entry, or OCR locator. `GENERAL` is available to all procurement roles. The support SOP is Admin-only. The limit is **360 BGE tokenizer tokens**, with **24 tokens of overlap** between fragments of long passages. [Verify Groq's role suggestions](backend/label_audiences.py#L51) · [Resolve a passage's final audience](backend/app/services/ingestion/manual_corpus.py#L402-L415) · [Token boundaries and overlap](backend/app/services/ingestion/manual_corpus.py#L291-L317)

```python
for fragment in split_text(passage.content, tokenizer, 360):
    chunks.append((passage, fragment, roles))
```

[Chunking call and role attachment](backend/app/services/ingestion/manual_corpus.py#L414-L415)

### 1c. Embed each chunk locally

The indexer sends the chunk text to Sentence Transformers in batches. For an FAQ fragment that does not already start with its question, it prepends the question for embedding context. BGE produces one normalized 384-dimensional vector per chunk. [Build embedding input and run the batch](backend/app/services/ingestion/manual_corpus.py#L418-L429)

```python
def embed_batch(self, texts: List[str]) -> List[List[float]]:
    model = self._get_model()
    embeddings = model.encode(texts, normalize_embeddings=True, batch_size=16)
    return embeddings.tolist()
```

[BGE batch encoding](backend/app/services/embedding/embedding_service.py#L47-L50)

### 1d. Publish the index to PostgreSQL

Python writes the rows that link each file to its chunks and each chunk to its `vector(384)` embedding. The database also creates an HNSW cosine index. The application can use an exact sort when ranking with other signals. The current corpus and base graph are published in one transaction, with superseded data retired in that transaction. [Create document row](backend/app/services/ingestion/manual_corpus.py#L458-L469) · [Write chunk and vector rows](backend/app/services/ingestion/manual_corpus.py#L493-L518) · [Vector column](backend/app/models/__init__.py#L201) · [Commit the index](backend/app/services/ingestion/manual_corpus.py#L559-L565) · [Readiness check](backend/app/services/ingestion/manual_corpus.py#L597)

```python
session.add(chunk)
session.add(
    DocumentEmbedding(
        chunk=chunk,
        embedding=vector,
        embedding_model=embedding_service.model_name,
    )
)
```

[Store an embedding beside its chunk](backend/app/services/ingestion/manual_corpus.py#L510-L517)

## 2. Build the knowledge graph

**Groq proposes semantic nodes and edges. Python creates the graph records and saves them to PostgreSQL.** There are three parts to construction.

1. **Python creates the document structure.** Each manual becomes a `DOCUMENT` node and each stored chunk becomes a `CHUNK` node. Python creates `DOCUMENT → CONTAINS → CHUNK` edges and `NEXT_CHUNK` edges between adjacent chunks. It adds topic links from local term rules. [Create the document and chunk graph](backend/app/services/ingestion/manual_corpus.py#L470-L560)
2. **Python adds reviewed knowledge.** The ontology declares certain concepts and relationships in code. Python publishes them when the expected manual excerpt contains the supporting text. It connects role nodes to authorized concepts with `MAY_ACCESS`. This is where the reviewed **Bid Submission → REQUIRES → Department User Acceptance** relationship comes from. [Reviewed assertions and relationships](backend/app/services/ingestion/knowledge_ontology.py#L279-L306)
3. **Groq extracts additional knowledge from each eligible chunk.** Python sends the chunk's numbered evidence spans. Groq returns JSON with node names, types, aliases and evidence IDs, plus directed edges with source and target IDs. A node can be a `TOPIC`, `ISSUE`, `PROCEDURE`, `CONDITION`, or `RULE`. For an edge, Groq picks a defined relationship such as `REQUIRES` or `PRECEDES` and identifies a span that supports both ends. Python resolves the evidence IDs to source quotes, validates the types and endpoints, caches the accepted extraction, and publishes the records with the source chunk's permissions. The indexer links each generated node to that chunk with `SUPPORTED_BY`. [Exact Groq instructions](backend/app/services/ingestion/llm_graph.py#L32-L45) · [Send numbered spans](backend/app/services/ingestion/llm_graph.py#L167-L190) · [Validate the returned graph](backend/app/services/ingestion/llm_graph.py#L77-L103) · [Publish Groq concepts and edges](backend/app/services/ingestion/knowledge_ontology.py#L307-L344)

In the NDA example, `SUPPORTED_BY` leads from **Department User Acceptance** to **page 14 of the NDA manual**. That last hop is how the graph points back to the citation.

```python
identifiers[concept.id] = identifier
generated_count += 1
edge(identifier, "SUPPORTED_BY", chunk_node.id)
for role in scopes.intersection(role_nodes):
    edge(role_nodes[role], "MAY_ACCESS", identifier)
```

[Link a generated concept to its source and authorized roles](backend/app/services/ingestion/knowledge_ontology.py#L332-L336)

| Stored data | Tables |
| --- | --- |
| Accounts and permissions | `users`, `roles`, `user_roles`, `revoked_tokens` |
| Manual content | `knowledge_sources` → `documents` → `document_chunks` → `document_embeddings` |
| Query taxonomy | `query_categories`, `query_subcategories`, `query_intents` |
| Graph | `graph_nodes` and directed `graph_edges` with source and target node IDs |
| Chat audit | `queries`, `query_classifications`, `retrieval_runs`, `retrieved_evidence`, `evidence_evaluations`, `responses`, `response_evidence` |

[Database models](backend/app/models/__init__.py#L24) · [Schema initialization](backend/setup_db.py#L21)

## 3. Receive, classify, and route a question

The browser sends the question to `POST /api/v1/chat/query`. FastAPI validates the text and loads the account role from the database using the bearer token. The role controls chat, retrieval, manual previews, and graph visibility. The client cannot choose its role through the query payload. [Chat endpoint](backend/app/routes/chat.py#L48) · [Authentication](backend/app/core/auth.py#L102) · [Audience filter](backend/app/services/ingestion/manual_corpus.py#L568) · [Graph visibility](backend/app/routes/graph.py#L12)

```python
rag_result: RAGResult = await rag_pipeline.execute(
    query=req.query_text, user_role=user["role"]
)
```

**Python determines the category and scope. Groq can determine the query depth. Python chooses the retrieval route.**

1. Python embeds the question with BGE, compares it with precomputed category vectors, and uses local terms and similarity checks to decide whether the question is in procurement scope. Out-of-domain requests return the scope message at this point.
2. For an eligible question, Groq returns a depth such as `Direct`, `Context-dependent`, or `Multi-hop`. This lets a paraphrase influence routing by meaning. If Groq fails, Python keeps its initial depth. A reviewed workflow can use its own routing decision when the required pages are found.
3. Python maps a direct lookup to Vector RAG and starts other questions with Hybrid RAG. Procedural, multi-source, and multi-hop questions also trigger graph traversal. The route becomes `GRAPH_RAG` when graph evidence survives the merge, and a reviewed workflow or comparison can take precedence. [Python scope and category checks](backend/app/services/classification/query_understanding.py#L117-L166) · [Groq depth JSON and local fallback](backend/app/services/classification/semantic_routing.py#L37) · [Route branches and graph merge](backend/app/services/retrieval/rag_pipeline.py#L250-L312)

## 4. Retrieve evidence with Vector, Hybrid, or Graph RAG

| Route | What happens |
| --- | --- |
| Vector RAG | Python passes the BGE query vector and account role to PostgreSQL. pgvector computes cosine distance against stored chunk vectors, and SQL applies the audience filter and ranking. |
| Hybrid RAG | The same SQL retrieval adds PostgreSQL full-text ranking, so a chunk can benefit from both semantic similarity and exact procurement terms. |
| Graph RAG | Try graph retrieval for eligible questions. Groq can pick starting nodes and rank paths from supplied candidates. Python follows stored edges within a hop budget, resolves paths to authorized chunks, and combines graph and vector evidence. |
| Reviewed workflow or comparison | Fetch supported sections by manual and page. The NDA and Stage 2 comparison requires evidence from both manuals. |

For Graph RAG, Python loads role-visible nodes, edges, and supporting chunks from PostgreSQL. It scores their supporting text against the query embedding and sends a shortlist of node IDs to Groq. Groq selects starting IDs and Python checks that they exist in the shortlist. Python then traverses directed edges with a queue, avoids cycles on each path, and stops after at most three hops or four for a multi-hop question. Groq can rerank the completed candidate paths. If Groq is unavailable, Python can use similarity-ranked seeds and locally ranked paths. [Vector and keyword ranking](backend/app/services/retrieval/rag_pipeline.py#L105) · [Graph traversal](backend/app/services/retrieval/graph_service.py#L187) · [Graph seeds](backend/app/services/retrieval/graph_seeds.py#L37) · [Path ranking](backend/app/services/retrieval/graph_path_ranking.py#L25)

```python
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
```

[Build the next hop from a stored directed edge](backend/app/services/retrieval/graph_service.py#L433-L443)

## 5. Check evidence and retry when needed

Python's evidence evaluator checks the highest chunk similarity and how many query terms appear in the retrieved text. It compares the resulting scores with configured thresholds. When it returns `REFINE`, Python's rewrite rules expand terms such as `DSC` to `digital signature certificate DSC` and retrieves again. The second pass can select different chunks. The pipeline uses those chunks only when the new evidence is sufficient. [Evidence check](backend/app/services/evaluation/evidence_evaluator.py#L24) · [Query rewriting rules](backend/app/services/retrieval/rag_pipeline.py#L46)

```python
if eval_result["action"] == "REFINE":
    refined = refine_query(query)
    if refined != query or strategy == "VECTOR_RAG":
        strategy += " + CORRECTIVE"
        second = await self.retrieve_chunks(
            refined, user_role=user_role, top_k=settings.TOP_K
        )
```

[Corrective retrieval branch](backend/app/services/retrieval/rag_pipeline.py#L485-L491)

## 6. Render the answer and show its evidence

Python assigns IDs to source spans. Groq selects IDs that answer the question and returns JSON such as `{"selections":["1.2"]}`. Python validates the returned JSON, maps each ID back to the stored text, and attaches numbered citations. Reviewed workflows can select their known spans locally. If Groq is rate-limited or unavailable, the app tries the other configured models and can select matching evidence locally. When it finds no suitable support, the app can abstain. [Build the prompt](backend/app/services/response/prompt_service.py#L50) · [Validate citations](backend/app/services/response/prompt_service.py#L78) · [Local selector](backend/app/services/response/prompt_service.py#L230) · [Groq client](backend/app/llm/groq_provider.py#L39)

```python
cited = {}
lines = []
for key in dict.fromkeys(keys):
    line, chunk = allowed[key]
    citation = cited.setdefault(chunk["chunk_id"], (len(cited) + 1, chunk))
    lines.append(f"{line} [{citation[0]}]")
return lines, [chunk for _, chunk in cited.values()]
```

[Resolve selected span IDs and number their citations](backend/app/services/response/prompt_service.py#L94-L100)

- **Quick Preview** opens the exact cited excerpt. Full-file access requires permission to see the whole manual. [Manual preview](backend/app/routes/documents.py#L106) · [Full-file access](backend/app/routes/documents.py#L75)
- **Knowledge Graph → Query path** shows the latest question's cited paths or the available retrieved paths. **Browse graph** shows the role-filtered graph with node search and relationship navigation. [Graph modal](frontend/src/components/KnowledgeGraphModal.tsx#L222)

## 7. Fall back to public search or abstain

**Public web fallback** can add separately cited results for eligible procurement questions without enough manual support. Python checks the query for procurement scope and private terms before calling Bing RSS. It filters results to approved HTTPS procurement domains and requires the snippet to match query terms. Web results are never added to the manual index. Unrelated questions are refused and private queries are excluded from web search. [Public search guard](backend/app/services/retrieval/public_search.py#L39) · [Search implementation](backend/app/services/retrieval/public_search.py#L93)

## 8. Save and verify the result

**Audit records** store the role, route, evidence checks, response, and selected chunk references. [Audit writer](backend/app/services/retrieval/query_audit.py#L18)

### Run the benchmark and smoke checks

Run these commands from `backend/` after activating its virtual environment.

```sh
python -m pytest -q
python -m app.services.evaluation.manual_evaluation --k 4
```

The benchmark runs 30 labelled question–role cases through vector, keyword-plus-vector, graph-only, and graph-plus-vector retrieval. Precision@K measures the share of retrieved items matching expected locations. Recall@K measures the share of expected locations retrieved. MRR averages the inverse rank of the first match. Faithfulness checks cited text against its source, and correctness checks labelled facts and abstentions. The default answer selector is local. Add `--answers` to test Groq selection. The benchmark is available to Admin via `POST /api/v1/evaluation/run-benchmark?k=4`. [Labelled queries](backend/app/services/evaluation/manual_evaluation.py#L36) · [Retrieval metrics](backend/app/services/evaluation/manual_evaluation.py#L210) · [Answer metrics](backend/app/services/evaluation/manual_evaluation.py#L228) · [Benchmark API](backend/app/routes/evaluation.py#L10)

From `frontend/`, run `npm run lint` and `npm run build`. In the browser, try the date and time format, the department account-mapping spreadsheet, and a multi-hop bid-opener decryption question. Open a citation and the query path, then try an unrelated question to check the scope guard.

If `/api/v1/health` reports `not_ready`, rerun `python setup_db.py` and check that the database and eight manuals are available. To resume graph extraction alone, run `python setup_db.py --extract-graph`. Successful batches are cached. Frequent queries or ingestion batches can trigger Groq HTTP 429 responses. The provider respects model cooldowns and uses eligible fallback models. [Setup CLI](backend/setup_db.py#L172) · [Rate-limit handling](backend/app/llm/groq_provider.py#L144)

## Quick start with Docker Compose

Install Docker with Compose and start Docker. The stack provides PostgreSQL with pgvector, the API, and the frontend. [Docker Compose setup](https://docs.docker.com/compose/install/)

```sh
git clone https://github.com/realnevan67/clarifibids.git
cd clarifibids
cp .env.example .env
```

On PowerShell, use `Copy-Item .env.example .env` for the last command. Fill in `GROQ_API_KEY`, `JWT_SECRET`, and `POSTGRES_PASSWORD` in the root `.env`. Use a unique random value for each of the last two. Run `python -c "import secrets; print(secrets.token_urlsafe(32))"` twice if Python is available, or use a password manager that can generate URL-safe values.

Put the eight authorized source files in `manual/` at the repository root, or set `CLARIFIBIDS_MANUAL_DIR` to an existing folder in `.env`. Use the filenames in the [manual allowlist](backend/app/services/ingestion/manual_corpus.py#L43). Share the source folder separately with people authorized to receive all eight files, including the internal SOP.

If you received `clarifibids-manuals.zip`, extract it at the repository root. The archive already contains the `manual/` directory. The setup script reads those files and writes the chunks, embeddings, and graph to the new local database.

```sh
docker compose up --build -d
```

Open [ClarifiBids](http://127.0.0.1:5173/) and create a Bidder account. Set `CLARIFIBIDS_PORT` if port 5173 is busy. The first start downloads models and builds the local corpus from the source files. Compose waits for indexing before opening the app, then runs Groq graph enrichment separately. The database, label cache, graph cache, and embedding model cache persist across starts. [Service definitions](compose.yaml)

| Task | Command |
| --- | --- |
| Follow indexing and graph progress | `docker compose logs -f index graph` |
| Resume graph enrichment after a rate limit | `docker compose up -d graph` |
| Provision a department account | `docker compose exec api python manage_account.py department_demo "Department User"` |
| Stop the stack and keep data | `docker compose down` |

## Run locally without Docker

Use Python 3.12, Node.js compatible with the checked-in Vite version, and PostgreSQL with the pgvector extension installed. Create a database named `clarifibids_db` or use an existing database dedicated to this app. The app's database account needs permission to create tables and indexes. If it cannot install extensions, have the database owner run `CREATE EXTENSION IF NOT EXISTS vector;` in that database.

Run the following PowerShell commands from the project root.

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On macOS or Linux, activate with `source .venv/bin/activate` and copy with `cp .env.example .env`. Copy the example only when creating a new configuration. In `backend/.env`, set `DATABASE_URL` using `postgresql+asyncpg://`, add your `GROQ_API_KEY`, and set a random `JWT_SECRET` of at least 32 bytes. Generate a secret with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Start both backend commands from `backend/` so the app reads that environment file. [Environment example](backend/.env.example) · [Settings](backend/app/core/config.py#L5)

Before indexing a fresh checkout, create `manual/` at the project root and supply the eight source files with the names listed in the [manual allowlist](backend/app/services/ingestion/manual_corpus.py#L43).

```sh
python setup_db.py
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The first indexing run downloads the BGE and OCR models. It calls Groq for passage labels and graph extraction. Keep `audience_suggestions.json`, `audience_reviews.json`, and `graph_extractions.json` in `backend/` so completed work can be reused. Open another terminal at the project root for the frontend.

```sh
cd frontend
npm ci
npm run dev
```

Open [the app](http://localhost:5173), [the API docs](http://127.0.0.1:8000/docs), or [the corpus health endpoint](http://127.0.0.1:8000/api/v1/health). For a custom local API port, set `CLARIFIBIDS_API_PROXY=http://127.0.0.1:8001` and `VITE_API_ORIGIN=` in `frontend/.env.local`, then restart Vite. The proxy keeps browser requests same-origin. [Frontend API setting](frontend/src/App.tsx#L23) · [Vite proxy](frontend/vite.config.ts)

Create a Bidder account on the sign-in page. To provision another role, run the account command from `backend/`. It prompts for a password. Supported roles are `Bidder`, `Foreign Bidder`, `Department User`, and `ADMIN`. Admin accounts have the manual index and benchmark endpoint. Procurement accounts have chat. [Account CLI](backend/manage_account.py#L14)

```sh
python manage_account.py department_demo "Department User"
```

## Where to look in the project

| Path | What it contains |
| --- | --- |
| `manual/` | Local directory for the eight source files |
| [`backend/setup_db.py`](backend/setup_db.py) | Schema initialization, indexing, and graph maintenance |
| [`backend/app/routes/`](backend/app/routes/) | HTTP endpoints for chat, accounts, manuals, graph, and evaluation |
| [`backend/app/services/`](backend/app/services/) | Ingestion, embeddings, classification, retrieval, response selection, and metrics |
| [`frontend/src/App.tsx`](frontend/src/App.tsx) | Sign-in state, API calls, and the chat screen |
| [`frontend/src/components/`](frontend/src/components/) | Message citations, excerpt preview, manual index, and graph views |

## Tech stack

| Layer | Technology |
| --- | --- |
| Browser | React, TypeScript, Vite |
| API and authorization | FastAPI, Pydantic, bearer tokens, scrypt |
| Data and search | SQLAlchemy, PostgreSQL, pgvector, PostgreSQL full-text search |
| Ingestion | pypdf, python-docx, RapidOCR |
| Models | BGE via Sentence Transformers for embeddings, Groq for labels, graph extraction, routing, and evidence selection |
