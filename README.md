# ClarifiBids

ClarifiBids is a help desk for GePNIC, a government procurement portal. You sign in, ask a question about bidding or using the portal, and get an answer with links to the manual excerpts that support it.

For example, say you ask **“Can I continue bidding after I freeze my NDA?”** An NDA is a non-disclosure agreement. ClarifiBids looks up what must happen next, finds that the department user must accept the NDA, and cites the manual page that says so. It can also show the chain of connections that led to that page.

**Who does the work?** Python runs the app and enforces its rules. PostgreSQL is the database that stores the manuals' text and the connections between facts. BGE is a local model that helps the app find text with a similar meaning. Groq runs the language model that helps interpret questions, label passages, and select evidence.

[Read the walkthrough](#1-turn-the-manuals-into-a-searchable-library) · [Set up your own copy](#quick-start-with-docker-compose)

## 1. Turn the manuals into a searchable library

### 1a. Read the eight files

When you run `python setup_db.py`, Python checks for the eight source files in `manual/` and checks whether the database already has a current copy of the index. An **index** here is the stored text, its location in the manuals, and the information the app uses to find it quickly. Python rebuilds the index when it needs to.

For PDF pages, Python reads selectable text with pypdf. It uses RapidOCR for text inside embedded screenshots. **OCR** means reading text from an image. For the Word FAQ, Python reads paragraphs, tables, headers, footers, and embedded images. The extracted text stays tied to its original page, FAQ entry, or screenshot. [Setup function](backend/setup_db.py#L135-L156) · [File list](backend/app/services/ingestion/manual_corpus.py#L43) · [Full extraction function](backend/app/services/ingestion/manual_corpus.py#L214)

```python
pages = PdfReader(path).pages
for number, page in enumerate(pages, 1):
    native = (page.extract_text() or "").strip()
    images = []
    for embedded in page.images:
        extracted = ocr_image(embedded.image, engine, cache)
```

[PDF native-text and screenshot extraction](backend/app/services/ingestion/manual_corpus.py#L218-L223)

### 1b. Decide who can see the text, then split it

Groq reads eligible passages and suggests which users they are for. It returns a quote to support each suggestion. Python checks that quote against the passage and checks the suggested roles against the manual's allowed audience. For known cases Python uses rules tied to the original text. If a suggestion is missing, Python uses a reviewed rule for that passage or its manual. The internal support manual is reserved for admins.

Python then breaks long passages into smaller pieces called **chunks**. A chunk can be shared by multiple roles. A chunk marked `GENERAL` is available to domestic bidders, foreign bidders, and department users. Each chunk is limited to **360 tokens**. A token is a piece of text the model reads, such as a word, part of a word, or punctuation. Long passages overlap by **24 tokens** between chunks to help keep nearby details together. [Check Groq's role suggestions](backend/label_audiences.py#L51) · [Apply the final roles](backend/app/services/ingestion/manual_corpus.py#L402-L415) · [Split a passage](backend/app/services/ingestion/manual_corpus.py#L291-L317)

```python
for fragment in split_text(passage.content, tokenizer, 360):
    chunks.append((passage, fragment, roles))
```

[Chunking call and role attachment](backend/app/services/ingestion/manual_corpus.py#L414-L415)

### 1c. Turn each chunk into numbers that capture its meaning

Python sends the chunks to BGE through Sentence Transformers, a library that runs the model locally. BGE turns each chunk into a list of **384 numbers**, called an **embedding** or **vector**. Text about similar ideas tends to produce similar vectors. That helps a question about “continuing my bid” find text about “proceeding with bid submission,” even if the wording differs. For an FAQ fragment that does not already start with its question, Python adds the question before sending the text to BGE. [Prepare chunks for the model](backend/app/services/ingestion/manual_corpus.py#L418-L429)

```python
def embed_batch(self, texts: List[str]) -> List[List[float]]:
    model = self._get_model()
    embeddings = model.encode(texts, normalize_embeddings=True, batch_size=16)
    return embeddings.tolist()
```

[BGE batch encoding](backend/app/services/embedding/embedding_service.py#L47-L50)

### 1d. Save the text and vectors in the database

Python saves each document, its chunks, and their vectors in PostgreSQL. A **table** is a collection of records. Each chunk record points to its document, and each vector record points to its chunk. PostgreSQL uses the pgvector extension to store and compare the vectors. Python commits the index and the basic graph together so the app can use a consistent set of data. [Write document, chunk, and vector records](backend/app/services/ingestion/manual_corpus.py#L458-L518) · [Vector storage](backend/app/models/__init__.py#L201) · [Publish the index](backend/app/services/ingestion/manual_corpus.py#L559-L565) · [Check that the index is ready](backend/app/services/ingestion/manual_corpus.py#L597)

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

A **knowledge graph** connects pieces of information. Each **node** represents something, such as a document, a chunk, a task, or a requirement. Each **edge** is a named arrow that tells you how two nodes are related.

1. **Python creates the basic structure.** It makes a node for each document and chunk. It connects documents to their chunks with `CONTAINS` and connects neighboring chunks with `NEXT_CHUNK`. It also adds topic links using rules in the code. [Create the basic graph](backend/app/services/ingestion/manual_corpus.py#L470-L560)
2. **Python adds reviewed connections.** Some facts and links are written into the code with a reference to the exact manual text. Python adds those links when it finds that text. For instance, **Bid Submission → Requires → Department User Acceptance** is a reviewed link. The acceptance node points to page 14 of the NDA manual. [Build the reviewed links](backend/app/services/ingestion/knowledge_ontology.py#L279-L306)
3. **Groq suggests more nodes and edges.** Python numbers the pieces of text in an eligible chunk and sends them to Groq. Groq suggests topics, problems, procedures, conditions, or rules. It also suggests how they connect and supplies the ID of the text that supports each suggestion. For example, a rule and a task can be linked with `REQUIRES`, which means the task depends on the rule being met. [Read the instructions given to Groq](backend/app/services/ingestion/llm_graph.py#L32-L45) · [Send the numbered text](backend/app/services/ingestion/llm_graph.py#L167-L190)
4. **Python checks and saves the suggestions.** It checks the returned types, that an edge joins existing nodes in the extraction, and that evidence IDs point back to text from the chunk. Valid concepts inherit the chunk's permissions. Python uses `SUPPORTED_BY` to connect a concept to its source and `MAY_ACCESS` to connect authorized roles to it. PostgreSQL saves the nodes and arrows. [Check the suggestions](backend/app/services/ingestion/llm_graph.py#L77-L103) · [Save the generated graph](backend/app/services/ingestion/knowledge_ontology.py#L307-L344)

```python
identifiers[concept.id] = identifier
generated_count += 1
edge(identifier, "SUPPORTED_BY", chunk_node.id)
for role in scopes.intersection(role_nodes):
    edge(role_nodes[role], "MAY_ACCESS", identifier)
```

[Link a generated concept to its source and authorized roles](backend/app/services/ingestion/knowledge_ontology.py#L332-L336)

## 3. Receive the question and choose how to search

When you sign in, the backend checks your account and issues a sign-in token. When you ask a question, it uses that token to look up your assigned role in the database. That role decides which chunks, previews, and graph connections you can see. [Auth check](backend/app/core/auth.py#L102) · [Chat request](backend/app/routes/chat.py#L48) · [Filter chunks by role](backend/app/services/ingestion/manual_corpus.py#L568) · [Filter the graph by role](backend/app/routes/graph.py#L12)

1. Python turns your question into a BGE vector. It uses similarity and local rules to identify the general topic and check whether the question belongs in a GePNIC help desk.
2. For eligible questions, Groq can tell Python what **kind of lookup** the question needs. It might be a direct fact, a procedure, or a question that connects several facts. If Groq is unavailable, Python uses its own initial decision.
3. Python picks the search route. A direct fact usually starts with Vector RAG. Other questions start with Hybrid RAG, and procedural, multi-source, and multi-hop questions can also search the graph. A known workflow can go straight to the pages it needs. [Python's topic and scope check](backend/app/services/classification/query_understanding.py#L117-L166) · [Groq's classification call](backend/app/services/classification/semantic_routing.py#L37) · [Routing decisions](backend/app/services/retrieval/rag_pipeline.py#L250-L312)

## 4. Find evidence in the manuals

**RAG** stands for *retrieval-augmented generation*. It means the app looks up supporting text first, then builds an answer using what it found.

| Search route | How it finds evidence |
| --- | --- |
| **Vector RAG** | PostgreSQL compares the question's numbers with the chunk vectors. Chunks with similar meaning rank higher. The search considers only chunks your role can access. |
| **Hybrid RAG** | PostgreSQL combines similarity in meaning with matches on the actual words. This helps with exact terms such as form names. |
| **Graph RAG** | Python follows connections between facts and combines what it finds with the other search results. The app shows this route when graph evidence makes it into the results. |
| **Reviewed workflow or comparison** | For known cases, Python fetches selected sections directly. The NDA versus Stage 2 comparison requires evidence from both manuals. |

[Vector and Hybrid search code](backend/app/services/retrieval/rag_pipeline.py#L105) · [Graph search code](backend/app/services/retrieval/graph_service.py#L187)

### How Graph RAG picks and follows the arrows

1. Python reads the allowed graph records from PostgreSQL. It compares the question with the text that supports each node and makes a shortlist.
2. Groq can pick which nearby concepts are good starting points. Python checks that every selection is on the shortlist. If Groq is unavailable, Python can use the similarity scores.
3. Python follows arrows already stored in the graph. Each move along an arrow is a **hop**. It explores several routes, avoids revisiting a node on the same route, and limits the search to three hops or four for a multi-hop question. Groq can help put the completed paths in a better order.
4. A path can end at evidence in a manual. In the NDA example the path is **Bid Submission → Requires → Department User Acceptance → Supported by → NDA manual, page 14**. If you ask a different question, it can choose a different starting point and follow a different path through the same stored graph.

[Choose starting nodes](backend/app/services/retrieval/graph_seeds.py#L37) · [Order the completed paths](backend/app/services/retrieval/graph_path_ranking.py#L25)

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

## 5. Check the evidence and try again if needed

Python checks how closely the retrieved chunks match the question and how many important question terms appear in the text. If the first search is too weak, **Corrective RAG** can run a second search. Python uses its own rewrite rules to spell out terms such as DSC as “digital signature certificate DSC.” The second search can retrieve different chunks. Python uses those new chunks if they pass the evidence check. [Score the evidence](backend/app/services/evaluation/evidence_evaluator.py#L24) · [Rewrite rules](backend/app/services/retrieval/rag_pipeline.py#L46)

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

## 6. Turn the evidence into an answer with citations

Python gives each useful piece of source text an ID and shows the question and text to Groq. Groq can reply with IDs such as `{"selections":["1.2"]}`. Python checks each ID, copies the corresponding manual text into the answer, and adds a citation such as **[1]**. A **citation** tells you where a claim came from. Reviewed flows use selected text directly. If Groq is rate-limited or unavailable, Python can try another model or select matching excerpts locally. [Send the evidence to Groq](backend/app/services/response/prompt_service.py#L50) · [Check the returned IDs](backend/app/services/response/prompt_service.py#L78) · [Choose excerpts locally](backend/app/services/response/prompt_service.py#L230)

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

- Click **Quick Preview** to read the cited excerpt. Access to a full manual depends on whether your role can see all of it. [Excerpt view](backend/app/routes/documents.py#L106) · [Full manual access](backend/app/routes/documents.py#L75)
- Open **Knowledge Graph → Query path** to view the path for the latest question. Open **Browse graph** to search the role-visible nodes and follow their connections. [Graph panel](frontend/src/components/KnowledgeGraphModal.tsx#L222)

## 7. Use public search when the manuals fall short

If an eligible procurement question lacks enough manual evidence, Python can search the public web. It checks the question for private terms before using Bing, and keeps relevant results from approved procurement websites. The browser shows those sources as web links. They stay separate from the indexed manuals. If the app still lacks evidence, it says so. If you ask about an unrelated topic, it tells you it can only help with procurement. [When web search is allowed](backend/app/services/retrieval/public_search.py#L39) · [Filter public results](backend/app/services/retrieval/public_search.py#L51) · [Run the search](backend/app/services/retrieval/public_search.py#L93)

## 8. Record what happened and test it

Python records the question, role, search route, evidence check, answer, and cited chunks in PostgreSQL. These records help you see how an answer was produced. [Write the chat audit](backend/app/services/retrieval/query_audit.py#L18)

| What the database stores | Where to look |
| --- | --- |
| Accounts, roles, and signed-out sessions | [Account tables](backend/app/models/__init__.py#L24) |
| Source files, chunks, and vectors | [Manual tables](backend/app/models/__init__.py#L120) |
| Graph nodes and edges | [Graph tables](backend/app/models/__init__.py#L209) |
| Questions, retrieval results, and citations | [Chat audit tables](backend/app/models/__init__.py#L242) |

A **benchmark** runs the same set of test questions so you can compare search methods. This project has **30 labelled question-and-role cases**. The labels name the expected source locations and facts, or say that the app should decline to answer. [Test questions](backend/app/services/evaluation/manual_evaluation.py#L36)

| Score | What it tells you |
| --- | --- |
| Precision@K | Of the first K results, how many match the expected source locations? |
| Recall@K | Of the expected source locations, how many did the first K results find? |
| MRR | How close to the top was the first correct source? |
| Faithfulness | Does the cited source contain the text shown in the answer? |
| Correctness | Did the answer contain the expected facts, or decline as expected? |

From `backend/`, with your virtual environment active, run:

```sh
python -m pytest -q
python -m app.services.evaluation.manual_evaluation --k 4
```

The benchmark uses local answer selection by default. Add `--answers` to test selection with Groq. [Retrieval scoring](backend/app/services/evaluation/manual_evaluation.py#L210) · [Answer scoring](backend/app/services/evaluation/manual_evaluation.py#L228) · [Admin benchmark endpoint](backend/app/routes/evaluation.py#L10)

For a quick browser test, ask about the default date format and open its citation. Then ask what happens after freezing an NDA and open its graph path. Finally, ask an unrelated question and check that the app declines. From `frontend/`, run `npm run lint` and `npm run build` to check the frontend code.

## Quick start with Docker Compose

Install Docker with Compose, then start Docker. Compose runs the database, the Python backend, and the browser app together. [Docker Compose setup](https://docs.docker.com/compose/install/)

```sh
git clone https://github.com/realnevan67/clarifibids.git
cd clarifibids
cp .env.example .env
```

On PowerShell, use `Copy-Item .env.example .env` for the last command. Open the new `.env` file in the project's main folder and fill in these three settings.

| Setting | What to enter |
| --- | --- |
| `GROQ_API_KEY` | Your Groq API key, which lets the backend call the language model. |
| `JWT_SECRET` | A new random secret that the backend uses to sign login tokens. |
| `POSTGRES_PASSWORD` | A different random password for your local database. Use letters, numbers, underscores, and hyphens so it works in the database address. |

If Python is available, run `python -c "import secrets; print(secrets.token_urlsafe(32))"` twice to get two different values. A password manager can also generate them.

Put the eight authorized source files in `manual/` at the repository root, or set `CLARIFIBIDS_MANUAL_DIR` to an existing folder in `.env`. Use the filenames in the [manual allowlist](backend/app/services/ingestion/manual_corpus.py#L43). Share the source folder separately with people authorized to receive all eight files, including the internal SOP.

If you received `clarifibids-manuals.zip`, extract it at the repository root. The archive already contains the `manual/` directory. The setup script reads those files and writes the chunks, embeddings, and graph to the new local database.

```sh
docker compose up --build -d
```

Open [ClarifiBids](http://127.0.0.1:5173/) and create a Bidder account. Set `CLARIFIBIDS_PORT` if port 5173 is busy. The first start downloads models and reads the eight manuals into your database. The app becomes available after that first indexing step. Groq continues adding extra graph connections in the background. Docker keeps your database and completed indexing work for the next start. [Service definitions](compose.yaml)

| Task | Command |
| --- | --- |
| Follow indexing and graph progress | `docker compose logs -f index graph` |
| Resume adding graph connections if Groq limits requests | `docker compose up -d graph` |
| Create a department user account | `docker compose exec api python manage_account.py department_demo "Department User"` |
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
| [`backend/setup_db.py`](backend/setup_db.py) | Set up the database, index the manuals, and update the graph |
| [`backend/app/routes/`](backend/app/routes/) | Backend entry points for chat, sign-in, manuals, graph, and tests |
| [`backend/app/services/`](backend/app/services/) | Read the manuals, search them, prepare answers, and score test results |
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
