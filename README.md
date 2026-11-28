# ClarifiBids

ClarifiBids answers GePNIC procurement questions using eight local manuals in `manual/`. Bidders, foreign bidders, and department users get answers grounded in the excerpts their accounts can access. The chat shows the retrieval route, numbered sources, and graph paths when graph evidence is available.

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

## 1. Ingest the manuals

`python setup_db.py` prepares PostgreSQL, checks whether the active corpus matches the files, and builds or refreshes the index. The allowlist names all eight files. PDF extraction reads native text with pypdf and uses RapidOCR on embedded images. DOCX extraction reads paragraphs, FAQ tables, headers, footers, and embedded images. Chunks keep source metadata such as the file, page or FAQ entry, OCR locator, and audience. [Index entry point](backend/setup_db.py#L135) · [Manual allowlist](backend/app/services/ingestion/manual_corpus.py#L43) · [Extraction](backend/app/services/ingestion/manual_corpus.py#L214)

**Label, split, embed, and store**

1. **Label.** Groq proposes roles for extracted passages and returns supporting quotes. Python validates the quote and checks the permitted audience for the manual. Source-specific rules cover known cases, and unresolved passages receive a reviewed scope. A role can be shared by several audiences, and `GENERAL` is visible to all procurement roles. The internal support SOP is Admin-only.
2. **Split.** The indexer passes each passage to `split_text(..., tokenizer, 360)`. This limits each chunk to 360 BGE tokenizer tokens. Successive fragments of long passages overlap by 24 tokens. The splitter looks for a sentence or line boundary before falling back to the token limit.
3. **Embed.** Sentence Transformers runs BGE locally and produces normalized 384-dimensional vectors. Each vector is stored with its chunk in PostgreSQL using `vector(384)`. The schema creates an HNSW cosine index. Role-filtered ranked queries can use an exact sort when combining cosine similarity with other ranking signals.
4. **Publish.** The indexer publishes documents, chunks, embeddings, and base graph records in one transaction. Prior corpus rows are retired after the new index is ready. Health checks validate the active index against the current source files.

```python
for fragment in split_text(passage.content, tokenizer, 360):
    chunks.append((passage, fragment, roles))
```

[Groq labelling](backend/label_audiences.py#L175) · [Audience rules](backend/app/services/ingestion/audience_review.py#L93) · [Chunking](backend/app/services/ingestion/manual_corpus.py#L291) · [Embeddings](backend/app/services/embedding/embedding_service.py#L47) · [Vector column](backend/app/models/__init__.py#L201) · [Publish transaction](backend/app/services/ingestion/manual_corpus.py#L363) · [Readiness check](backend/app/services/ingestion/manual_corpus.py#L597)

## 2. Build the knowledge graph

Python creates the document and excerpt nodes during ingestion, with `CONTAINS` and `NEXT_CHUNK` edges. The graph builder adds role nodes, topic links, and reviewed rules tied to specific source text. Groq also reads eligible native and OCR chunks and proposes topic, issue, procedure, condition, and rule nodes, plus directed edges between them. Python validates each quote, node type, and edge endpoint before publishing. Generated concepts inherit the chunk's audience.

For example, **Bid Submission → REQUIRES → Department User Acceptance → SUPPORTED_BY → NDA manual, page 14**. The last edge ties the prerequisite back to the source excerpt. [Base graph](backend/app/services/ingestion/manual_corpus.py#L470) · [Groq graph extraction](backend/app/services/ingestion/llm_graph.py#L203) · [Evidence validation](backend/app/services/ingestion/llm_graph.py#L77) · [Publish nodes and edges](backend/app/services/ingestion/knowledge_ontology.py#L232)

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

Python embeds the question, checks procurement scope, and determines its category and initial depth. Groq can classify the depth by meaning, including paraphrases. Local classification is the fallback. Verified manual workflows can route directly to their source pages. [Initial classification](backend/app/services/classification/query_understanding.py#L117) · [Groq depth classifier](backend/app/services/classification/semantic_routing.py#L37) · [Strategy selection](backend/app/services/retrieval/rag_pipeline.py#L195)

| Route | What happens |
| --- | --- |
| Vector RAG | Embed the query and rank authorized chunks by cosine distance, with a small penalty for short fragments such as bare page headings. |
| Hybrid RAG | Combine vector similarity with PostgreSQL full-text ranking. |
| Graph RAG | Try graph retrieval for eligible questions. Groq can pick starting nodes and rank paths from supplied candidates. Python follows stored edges within a hop budget, resolves paths to authorized chunks, and combines graph and vector evidence. |
| Reviewed workflow or comparison | Fetch supported sections by manual and page. The NDA and Stage 2 comparison requires evidence from both manuals. |
| Corrective RAG | If the first pass needs refinement, expand terms such as `DSC` to `digital signature certificate DSC` and retrieve again. The second pass can change the retrieved chunks. It replaces the first pass only if the evidence check passes. |

[Vector and keyword ranking](backend/app/services/retrieval/rag_pipeline.py#L105) · [Graph traversal](backend/app/services/retrieval/graph_service.py#L187) · [Graph seeds](backend/app/services/retrieval/graph_seeds.py#L37) · [Path ranking](backend/app/services/retrieval/graph_path_ranking.py#L25) · [Corrective rewrite](backend/app/services/retrieval/rag_pipeline.py#L46) · [Evidence check](backend/app/services/evaluation/evidence_evaluator.py#L24)

## 4. Render the answer and show its evidence

Python assigns IDs to source spans. Groq selects IDs that answer the question. Python validates the returned JSON, maps each ID back to the stored text, and attaches numbered citations. Reviewed workflows can select their known spans locally. If Groq is rate-limited or unavailable, the app tries the other configured models and can select matching evidence locally. When it finds no suitable support, the app can abstain. [Build the prompt](backend/app/services/response/prompt_service.py#L50) · [Validate citations](backend/app/services/response/prompt_service.py#L78) · [Local selector](backend/app/services/response/prompt_service.py#L230) · [Groq client](backend/app/llm/groq_provider.py#L39)

- **Quick Preview** opens the exact cited excerpt. Full-file access requires permission to see the whole manual. [Manual preview](backend/app/routes/documents.py#L106) · [Full-file access](backend/app/routes/documents.py#L75)
- **Knowledge Graph → Query path** shows the latest question's cited paths or the available retrieved paths. **Browse graph** shows the role-filtered graph with node search and relationship navigation. [Graph modal](frontend/src/components/KnowledgeGraphModal.tsx#L222)
- **Public web fallback** can add separately cited results for eligible procurement questions without enough manual support. Only results on approved government procurement domains are accepted. Web results are never added to the manual index. Unrelated questions are refused and private queries are excluded from web search. [Public search guard](backend/app/services/retrieval/public_search.py#L39) · [Search implementation](backend/app/services/retrieval/public_search.py#L93)
- **Audit records** store the role, route, evidence checks, response, and selected chunk references. [Audit writer](backend/app/services/retrieval/query_audit.py#L18)

## 5. Verify and maintain the app

Run these commands from `backend/` after activating its virtual environment.

```sh
python -m pytest -q
python -m app.services.evaluation.manual_evaluation --k 4
```

The benchmark runs 30 labelled question–role cases through vector, keyword-plus-vector, graph-only, and graph-plus-vector retrieval. Precision@K measures the share of retrieved items matching expected locations. Recall@K measures the share of expected locations retrieved. MRR averages the inverse rank of the first match. Faithfulness checks cited text against its source, and correctness checks labelled facts and abstentions. The default answer selector is local. Add `--answers` to test Groq selection. The benchmark is available to Admin via `POST /api/v1/evaluation/run-benchmark?k=4`. [Labelled queries](backend/app/services/evaluation/manual_evaluation.py#L36) · [Retrieval metrics](backend/app/services/evaluation/manual_evaluation.py#L210) · [Answer metrics](backend/app/services/evaluation/manual_evaluation.py#L228) · [Benchmark API](backend/app/routes/evaluation.py#L10)

From `frontend/`, run `npm run lint` and `npm run build`. In the browser, try the date and time format, the department account-mapping spreadsheet, and a multi-hop bid-opener decryption question. Open a citation and the query path, then try an unrelated question to check the scope guard.

If `/api/v1/health` reports `not_ready`, rerun `python setup_db.py` and check that the database and eight manuals are available. To resume graph extraction alone, run `python setup_db.py --extract-graph`. Successful batches are cached. Frequent queries or ingestion batches can trigger Groq HTTP 429 responses. The provider respects model cooldowns and uses eligible fallback models. [Setup CLI](backend/setup_db.py#L172) · [Rate-limit handling](backend/app/llm/groq_provider.py#L144)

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
