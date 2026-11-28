import pytest
from app.routes.accounts import auth_attempts, limit_auth_requests
from app.routes.chat import ChatQueryRequest
from app.services.evaluation.evidence_evaluator import evidence_evaluator
from app.services.response.prompt_service import (
    local_excerpt_selection,
    validate_selections,
)
from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request


def test_citation_output_can_only_render_source_text():
    chunks = [
        {
            "chunk_id": "source",
            "content": "The default format uses IST.",
            "metadata": {},
        }
    ]
    assert validate_selections('{"selections":["1.1"]}', chunks)[0] == [
        "The default format uses IST. [1]"
    ]
    assert validate_selections('{"selections":["1.2"]}', chunks) == (None, [])
    assert validate_selections('{"claims":[{"text":"GMT-10"}]}', chunks) == (None, [])


def test_evaluator_uses_candidates_beyond_first():
    result = evidence_evaluator.evaluate(
        "What is QCBS?",
        "General Inquiry",
        [
            {"content": "General help", "similarity_score": 0.64},
            {
                "content": "QCBS stands for Quality and Cost Based Selection.",
                "similarity_score": 0.72,
            },
        ],
    )
    assert result["action"] == "PROCEED"


def test_whitespace_only_query_rejected():
    with pytest.raises(ValidationError):
        ChatQueryRequest(query_text="    ")


def test_login_rate_limit_is_bounded_per_client():
    request = Request({"type": "http", "client": ("127.0.0.42", 1)})
    try:
        for _ in range(8):
            limit_auth_requests(request, "login")
        with pytest.raises(HTTPException) as error:
            limit_auth_requests(request, "login")
        assert error.value.status_code == 429
        assert "Retry-After" in error.value.headers
    finally:
        auth_attempts.pop(("login", "127.0.0.42"), None)


def test_provider_fallback_selects_literal_matching_text():
    chunks = [
        {
            "chunk_id": "source",
            "file_name": "FAQ.docx",
            "page_number": None,
            "content": "The bidder can freeze the NDA after verification.",
            "metadata": {},
        }
    ]
    selected = local_excerpt_selection("How do I freeze the NDA?", chunks)
    assert selected == ["1.1"]
    assert validate_selections('{"selections":["1.1"]}', chunks)[0] == [
        "The bidder can freeze the NDA after verification. [1]"
    ]


def test_foreign_bidder_nda_fallback_keeps_freeze_approval_and_continuation():
    name = "Bid submission with NDA.pdf"
    pages = {
        7: "Click Proceed for NDA Submission button to go to the next step.",
        9: "Click the Upload & Sign button to upload the document and digitally sign the document.",
        12: "Once the verification is completed the status has been changed to Verified. Click the Freeze NDA button to go to the next step.",
        13: "",
        14: "The NDA documents are pending for Approval. Only when the department user accepts the document, the bid submission can be done.",
        15: "Click Continue Bidding. An alert will be shown saying Your NDA documents are Accepted.",
        17: "Click the Proceed for Bid Submission button to go to the next step.",
    }
    chunks = [
        {
            "chunk_id": str(page),
            "file_name": name,
            "page_number": page,
            "content": f"NIC-GePNIC- Bid Submission with NDA Tender document Page {page} of 17\n{text}",
            "metadata": {
                "extraction": "text",
                "audience_roles": ["Foreign Bidder", "Bidder"],
            },
        }
        for page, text in pages.items()
    ]
    import json

    selectors = local_excerpt_selection(
        "How do I submit a bid with an NDA on GePNIC?", chunks, workflow=True
    )
    lines, cited = validate_selections(json.dumps({"selections": selectors}), chunks)
    assert [chunk["page_number"] for chunk in cited] == [7, 9, 12, 14, 15, 17]
    assert any("Freeze NDA button" in line for line in lines)
    assert any("department user accepts" in line for line in lines)
    assert not any(line.startswith("NIC-GePNIC") for line in lines)


def test_depth_router_distinguishes_multi_hop_from_comparison():
    from app.services.classification.query_understanding import (
        query_understanding_service as router,
    )

    assert (
        router.determine_depth_level("What is the portal time format?", []) == "Direct"
    )
    assert (
        router.determine_depth_level("Which policies apply to a foreign bidder?", [])
        == "Context-dependent"
    )
    assert router.determine_depth_level("How do I submit a bid?", []) == "Procedural"
    assert (
        router.determine_depth_level("What depends on NDA approval?", []) == "Multi-hop"
    )
    assert (
        router.determine_depth_level("Compare the two workflows.", []) == "Multi-source"
    )


def test_answer_metrics_separate_faithfulness_from_correctness():
    from app.services.evaluation.manual_evaluation import (
        CASES,
        MIN_EVALUATION_CASES,
        answer_metrics,
    )

    assert (
        len({(case.role, case.question) for case in CASES})
        >= MIN_EVALUATION_CASES
        == 30
    )
    case = CASES[0]
    good = {
        "file_name": "FAQ.docx",
        "item_number": 4,
        "content": "The format is DD-Mon-YYYY.",
    }
    off_topic = {
        "file_name": "FAQ.docx",
        "item_number": 4,
        "content": "The portal uses IST.",
    }
    metrics = answer_metrics(case, ["The portal uses IST. [1]"], [off_topic])
    assert metrics["faithfulness"] == 1 and metrics["correctness"] == 0
    assert answer_metrics(case, ["The format is DD-Mon-YYYY. [1]"], [good])[
        "exact_correctness"
    ]
    assert (
        answer_metrics(case, ["The format is DD-Mon-YYYY. [1]"], [off_topic])[
            "faithfulness"
        ]
        == 0
    )


def test_fallback_omits_faq_question_and_preserves_date_format():
    chunks = [
        {
            "chunk_id": "date",
            "file_name": "FAQ.docx",
            "content": (
                "What is the default date and time format? "
                "The default date time format is Indian Standard Time (IST). "
                "The format used is DD-Mon-YYYY HH:Mi AM/PM. "
                "What is another question? This answer is from an unrelated entry."
            ),
            "metadata": {},
        }
    ]
    selected = local_excerpt_selection(
        "What is the default date and time format?", chunks
    )
    assert selected == ["1.2", "1.3"]


def test_fallback_omits_generic_connectivity_for_dsc_detection():
    chunks = [
        {
            "chunk_id": "connectivity",
            "file_name": "FAQ.docx",
            "content": "A dedicated connection is recommended for smooth operation of the system.",
            "similarity_score": 0.99,
            "metadata": {},
        }
    ]
    assert not local_excerpt_selection(
        "My DSC is not detected. How do I troubleshoot it?", chunks
    )


def test_public_search_rejects_offsite_links_and_private_queries():
    from app.services.retrieval.public_search import (
        permits_public_search,
        relevant_results,
    )

    feed = """
    <rss><channel>
      <item><title>Official helpdesk</title>
      <link>https://eprocure.gov.in/eprocure/app</link>
      <description>GePNIC helpdesk contact details for technical assistance.</description></item>
      <item><title>Imitation</title>
      <link>https://eprocure.gov.in.example.com/</link>
      <description>GePNIC helpdesk contact details for technical assistance.</description></item>
      <item><title>Official but unrelated</title>
      <link>https://eprocure.gov.in/cppp/</link>
      <description>Government procurement notices and contract awards.</description></item>
    </channel></rss>
    """
    query = "GePNIC helpdesk contact"
    assert [result["url"] for result in relevant_results(feed, query)] == [
        "https://eprocure.gov.in/eprocure/app"
    ]
    assert permits_public_search(query)
    assert not permits_public_search("GePNIC internal L1 helpdesk contact")
    assert not permits_public_search("What is the capital of France?")


def test_reviewed_audiences_fail_closed_and_invalidate_on_text_change(tmp_path):
    import json

    from app.services.ingestion.audience_review import load_audience_review, passage_id
    from app.services.ingestion.manual_corpus import Passage

    name = "FAQ.docx"
    passage = Passage("A supplier based abroad may enroll.", "Enrollment", item=8)
    identifier = passage_id(name, passage)
    file = tmp_path / "audience_reviews.json"
    file.write_text(json.dumps({"approved": {identifier: ["Foreign Bidder"]}}))
    review = load_audience_review(file)
    assert review.roles_for(identifier, ("GENERAL",)) == ("Foreign Bidder",)
    changed = Passage(passage.content + " Additional text.", passage.section, item=8)
    assert review.roles_for(passage_id(name, changed), ("GENERAL",)) == ()
    assert review.roles_for(identifier, ("ADMIN",)) == ("ADMIN",)
    with pytest.raises(ValueError, match="exceed the manual scope"):
        review.roles_for(identifier, ("Department User",))


def test_model_suggestions_require_exact_quotes_and_are_not_approval_files(tmp_path):
    import json

    from app.services.ingestion.audience_review import load_audience_review
    from app.services.ingestion.manual_corpus import Passage
    from label_audiences import review_input, save_suggestions, validated_suggestions

    content = "Suppliers based abroad use a different enrollment process."
    record = review_input("FAQ.docx", Passage(content, "Enrollment"))
    response = {
        "suggestions": [
            {
                "id": record["id"],
                "roles": ["Foreign Bidder"],
                "evidence": "Suppliers based abroad",
            }
        ]
    }
    suggestions = validated_suggestions([record], json.dumps(response), "test-model")
    assert suggestions[record["id"]]["suggested_roles"] == ["Foreign Bidder"]
    file = tmp_path / "suggestions.json"
    save_suggestions(file, suggestions)
    with pytest.raises(ValueError, match="approved mapping"):
        load_audience_review(file)
    response["suggestions"][0]["evidence"] = "invented quote"
    invalid = validated_suggestions([record], json.dumps(response), "test-model")
    assert invalid[record["id"]]["suggested_roles"] == []
    assert invalid[record["id"]]["review_note"]
    missing = validated_suggestions([record], '{"suggestions":[]}', "test-model")
    assert missing[record["id"]]["suggested_roles"] == []
    assert missing[record["id"]]["review_note"]


@pytest.mark.asyncio
async def test_suggestions_skip_admin_material_and_resume(tmp_path, monkeypatch):
    import label_audiences as job
    from app.services.ingestion.manual_corpus import Passage

    approved_source = "FAQ.docx"
    admin_source = "internal.pdf"
    monkeypatch.setattr(
        job,
        "MANUAL_AUDIENCES",
        {
            admin_source: ("ADMIN",),
            approved_source: ("GENERAL",),
        },
    )
    monkeypatch.setattr(job, "make_ocr_engine", lambda: None)
    monkeypatch.setattr(job, "get_llm_provider", lambda: None)

    def extract(path, *_):
        assert path.name == approved_source
        return [Passage("Suppliers based abroad may enroll.", "Enrollment", item=1)]

    async def suggest(_, records):
        assert all(record["file"] == approved_source for record in records)
        return {
            record["id"]: {"suggested_roles": ["Foreign Bidder"]} for record in records
        }

    monkeypatch.setattr(job, "extract_manual", extract)
    monkeypatch.setattr(job, "suggest", suggest)
    report = tmp_path / "suggestions.json"
    assert await job.generate_suggestions(report) == 1
    assert await job.generate_suggestions(report) == 0


@pytest.mark.asyncio
async def test_valid_model_labels_are_published_automatically(tmp_path, monkeypatch):
    import json

    import label_audiences as job

    report = tmp_path / "audience_suggestions.json"
    output = tmp_path / "audience_reviews.json"
    report.write_text(
        json.dumps(
            {
                "suggestions": {
                    "a" * 64: {"suggested_roles": ["Foreign Bidder"]},
                    "b" * 64: {"suggested_roles": []},
                }
            }
        )
    )

    async def finished_scan(path, passages=None):
        assert path == report and not output.exists()
        return 2

    monkeypatch.setattr(job, "generate_suggestions", finished_scan)
    assert await job.generate_audience_manifest(report, output) == (1, 1)
    assert json.loads(output.read_text()) == {
        "approved": {"a" * 64: ["Foreign Bidder"]}
    }


@pytest.mark.asyncio
async def test_groq_changes_depth_without_changing_local_role(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.services.classification import semantic_routing

    provider = SimpleNamespace(
        generate=AsyncMock(
            return_value=SimpleNamespace(
                content='{"depth_level":"Multi-hop","reason":"Bid progression depends on NDA approval."}'
            )
        )
    )
    monkeypatch.setattr(semantic_routing, "get_llm_provider", lambda: provider)
    local = {"depth_level": "Direct", "required_context": {"user_role": "Bidder"}}
    result = await semantic_routing.choose_query_depth(
        "Can my bid move forward while the NDA is awaiting approval?", local
    )
    assert result["depth_level"] == "Multi-hop"
    assert result["routing_method"] == "groq"
    assert result["required_context"]["user_role"] == "Bidder"


@pytest.mark.asyncio
async def test_semantic_router_falls_back_and_skips_out_of_scope(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.services.classification import semantic_routing

    provider = SimpleNamespace(
        generate=AsyncMock(
            side_effect=[
                SimpleNamespace(
                    content='{"depth_level":"Multi-hop","reason":"test","user_role":"ADMIN"}'
                ),
                RuntimeError("provider unavailable"),
            ]
        )
    )
    monkeypatch.setattr(semantic_routing, "get_llm_provider", lambda: provider)
    local = {"depth_level": "Direct"}
    for _ in range(2):
        result = await semantic_routing.choose_query_depth(
            "What is the date format?", local
        )
        assert result == {**local, "routing_method": "local_rules"}

    outside = {"is_out_of_domain": True, "depth_level": "None"}
    assert (
        await semantic_routing.choose_query_depth(
            "What is the capital of France?", outside
        )
        == outside
    )
    assert provider.generate.await_count == 2


def test_groq_graph_requires_real_evidence_and_same_excerpt_endpoints():
    from app.services.ingestion.llm_graph import validate_extraction

    text = "Verify the NDA before freezing it."
    supplied = {
        "nodes": [
            {
                "id": "verify",
                "kind": "PROCEDURE",
                "name": "Verify NDA",
                "aliases": ["nda verification"],
                "evidence": "Verify the NDA",
            },
            {
                "id": "freeze",
                "kind": "PROCEDURE",
                "name": "Freeze NDA",
                "aliases": [],
                "evidence": "freezing it",
            },
        ],
        "edges": [
            {
                "source": "verify",
                "target": "freeze",
                "relationship": "PRECEDES",
                "evidence": text,
            }
        ],
    }
    assert validate_extraction(supplied, text).edges[0].relationship == "PRECEDES"
    supplied["edges"][0]["target"] = "missing"
    with pytest.raises(ValueError):
        validate_extraction(supplied, text)
    supplied["edges"][0]["target"] = "freeze"
    supplied["edges"][0]["evidence"] = "This quote is invented."
    with pytest.raises(ValueError):
        validate_extraction(supplied, text)


@pytest.mark.asyncio
async def test_graph_seed_picker_accepts_paraphrases_and_rejects_unknown_ids(
    monkeypatch,
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from app.services.retrieval import graph_seeds

    node = graph_seeds.SeedCandidate(uuid4(), "Approve NDA", "PROCEDURE", 0.68)
    provider = SimpleNamespace(
        generate=AsyncMock(
            side_effect=[
                SimpleNamespace(content='{"seed_ids":[1]}'),
                SimpleNamespace(content='{"seed_ids":[99]}'),
                SimpleNamespace(content='{"seed_ids":[]}'),
            ]
        )
    )
    monkeypatch.setattr(graph_seeds, "get_llm_provider", lambda: provider)
    question = "Who clears the confidentiality paperwork?"
    assert await graph_seeds.choose_graph_seeds(question, [node]) == [node.node_id]
    assert await graph_seeds.choose_graph_seeds(question, [node]) == [node.node_id]
    assert await graph_seeds.choose_graph_seeds(question, [node]) == []


@pytest.mark.asyncio
async def test_graph_path_reranking_uses_only_existing_paths(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.services.retrieval import graph_path_ranking

    first = {
        "chunk_id": "faq",
        "graph_path": [{"from": "Sign NDA"}],
        "content": "Sign the NDA.",
    }
    second = {
        "chunk_id": "faq",
        "graph_path": [{"from": "Approve NDA"}],
        "content": "Approval enables access.",
    }
    candidates = [first, second]
    provider = SimpleNamespace(
        generate=AsyncMock(
            side_effect=[
                SimpleNamespace(content='{"path_ids":["2"]}'),
                SimpleNamespace(content='{"path_ids":[99]}'),
                RuntimeError("provider unavailable"),
            ]
        )
    )
    monkeypatch.setattr(graph_path_ranking, "get_llm_provider", lambda: provider)
    query = "When can I see tender documents?"
    result = await graph_path_ranking.rerank_graph_paths(query, candidates)
    assert result == [{**second, "path_rerank": 1}, first]
    assert "path_rerank" not in second
    for _ in range(2):
        assert (
            await graph_path_ranking.rerank_graph_paths(query, candidates) == candidates
        )


def test_graph_extraction_resolves_numbered_spans_to_verbatim_quotes():
    from app.services.ingestion.llm_graph import evidence_spans, resolve_evidence

    content = "The bidder signs the NDA.\nOfficer approval enables access to tender documents."
    spans = evidence_spans(content)
    payload = {
        "nodes": [
            {
                "id": "approve",
                "kind": "PROCEDURE",
                "name": "Approve NDA",
                "aliases": [],
                "evidence": 2,
            },
            {
                "id": "access",
                "kind": "PROCEDURE",
                "name": "Access documents",
                "aliases": [],
                "evidence": 2,
            },
        ],
        "edges": [
            {
                "source": "approve",
                "target": "access",
                "relationship": "ENABLES",
                "evidence": 2,
            }
        ],
    }
    result = resolve_evidence(payload, spans, content)
    assert (
        result.edges[0].evidence
        == "Officer approval enables access to tender documents."
    )
    payload["edges"][0]["evidence"] = 99
    with pytest.raises(KeyError):
        resolve_evidence(payload, spans, content)


def test_source_audience_override_requires_exact_location_and_evidence():
    from app.services.ingestion.audience_review import source_audience

    text = "Account Mapping Spreadsheet\nTo be attached."
    assert source_audience("ChecklistForDepartmentUsers.pdf", 4, text, "text") == (
        "Department User",
    )
    assert source_audience("ChecklistForDepartmentUsers.pdf", 5, text, "text") is None
    assert source_audience("ChecklistForDepartmentUsers.pdf", 4, text, "ocr") is None
    assert source_audience("internal.pdf", 4, text, "text") is None


def test_reviewed_faq_distinguishes_reuse_from_using_another_company_certificate():
    from app.services.response.prompt_service import (
        reviewed_faq_item,
        reviewed_faq_selection,
    )

    assert (
        reviewed_faq_item(
            "Can I reuse a valid DSC I bought for another tendering system?"
        )
        == 18
    )
    assert reviewed_faq_item("Can I use another company's DSC to submit a bid?") is None
    chunk = {
        "chunk_id": "faq",
        "file_name": "FAQ.docx",
        "content": "Yes. As long as the DSC is valid and as per the requirements of the portal, it can be enrolled.",
        "metadata": {},
    }
    assert reviewed_faq_selection(18, [chunk]) == ["1.1", "1.2"]
    assert reviewed_faq_selection(55, [chunk]) == []


def test_reviewed_nda_approval_requires_freeze_and_both_approval_pages():
    from app.services.response.prompt_service import (
        NDA_MANUAL,
        asks_about_nda_approval_after_freezing,
        reviewed_nda_approval_selection,
    )

    question = "What condition must be met after freezing an NDA and before continuing with bidding?"
    assert asks_about_nda_approval_after_freezing(question)
    assert not asks_about_nda_approval_after_freezing(
        "Compare freezing an NDA and stage 2 approval"
    )
    chunks = [
        {"file_name": NDA_MANUAL, "page_number": page, "content": content}
        for page, content in (
            (
                14,
                "Only when the department user accepts the document can bidding continue.",
            ),
            (12, "Click the Freeze NDA button to go to the next step."),
            (15, "Your NDA documents are Accepted."),
        )
    ]
    assert reviewed_nda_approval_selection(chunks) == ["2.1", "1.1", "3.1"]
    assert reviewed_nda_approval_selection(chunks[:-1]) == []


@pytest.mark.asyncio
async def test_groq_cooldown_skips_rate_limited_models_until_retry_after(monkeypatch):
    from unittest.mock import AsyncMock

    import httpx
    from app.llm import groq_provider

    now = [100.0]
    monkeypatch.setattr(groq_provider, "monotonic", lambda: now[0])
    success = httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
    client = AsyncMock()
    client.post.side_effect = [
        httpx.Response(429, headers={"Retry-After": "25"}),
        success,
        success,
        success,
    ]
    context = AsyncMock()
    context.__aenter__.return_value = client
    monkeypatch.setattr(groq_provider.httpx, "AsyncClient", lambda **_: context)
    provider = groq_provider.GroqProvider("test-key", "primary")
    messages = [{"role": "user", "content": "test"}]
    await provider.generate(messages)
    await provider.generate(messages)
    await provider.generate([{"role": "user", "content": "another request"}])
    now[0] += 26
    await provider.generate([{"role": "user", "content": "after cooldown"}])
    assert [call.kwargs["json"]["model"] for call in client.post.await_args_list] == [
        "primary",
        "openai/gpt-oss-20b",
        "openai/gpt-oss-20b",
        "primary",
    ]


@pytest.mark.parametrize(
    ("question", "manual", "pages"),
    [
        (
            "How do I enroll as a foreign bidder?",
            "Bidder_Enrollment_Manual.pdf",
            {
                17: "Provide Login ID, Correspondence Email Address, and Contact Number.",
                18: "Click Submit button.",
            },
        ),
        (
            "What is required to fill out the bidder enrollment form?",
            "Bidder_Enrollment_Manual.pdf",
            {
                5: "You will need to provide Login ID, Correspondence Email Address, and Contact Number."
            },
        ),
        (
            "What does the QCBS bidder manual cover?",
            "Bidder user manual for QCBS flow.pdf",
            {
                3: "The manual explains bid submission for the Quality and Cost Based Selection method.",
            },
        ),
    ],
)
def test_reviewed_workflow_preserves_required_answer_spans(question, manual, pages):
    from app.services.response.prompt_service import reviewed_workflow_selection

    chunks = [
        {"file_name": manual, "page_number": page, "content": text, "metadata": {}}
        for page, text in pages.items()
    ]
    assert reviewed_workflow_selection(question, chunks) == [
        f"{i}.1" for i in range(1, len(chunks) + 1)
    ]
    assert reviewed_workflow_selection(question, chunks[:-1]) == []


@pytest.mark.parametrize(
    "question,pages",
    [
        ("Explain the confidentiality paperwork needed before bidding.", (3,)),
        ("Can my bid move forward while the NDA is awaiting approval?", (3, 14)),
        (
            "Can the tender files be opened while the confidentiality paperwork is pending with the officer?",
            (3, 14),
        ),
        ("Compare freezing an NDA and the Stage 2 process.", ()),
    ],
)
def test_nda_guidance_requires_specific_source_pages(question, pages):
    from app.services.response.prompt_service import nda_guidance_requirements

    assert tuple(page for page, _ in nda_guidance_requirements(question)) == pages


def test_groq_retry_after_accepts_seconds_and_http_dates(monkeypatch):
    from datetime import datetime, timezone

    from app.llm import groq_provider

    class Clock:
        @staticmethod
        def now(tz):
            return datetime(2026, 11, 28, tzinfo=timezone.utc)

    monkeypatch.setattr(groq_provider, "datetime", Clock)
    assert groq_provider.retry_delay("12.5") == 12.5
    assert groq_provider.retry_delay("Sat, 28 Nov 2026 00:00:30 GMT") == 30
    assert groq_provider.retry_delay("invalid") == 10


def test_nda_acceptance_is_a_prerequisite_of_bid_submission():
    from app.services.ingestion.llm_graph import validate_extraction

    notice = "Your NDA documents are Accepted."
    requirement = (
        "Only when the department user accepts the document this alert will be "
        "shown and the further bid submission can be done."
    )
    payload = {
        "nodes": [
            {
                "id": "bid",
                "kind": "PROCEDURE",
                "name": "Bid Submission",
                "aliases": [],
                "evidence": "bid submission",
            },
            {
                "id": "nda",
                "kind": "CONDITION",
                "name": "NDA documents accepted",
                "aliases": [],
                "evidence": notice,
            },
        ],
        "edges": [
            {
                "source": "nda",
                "target": "bid",
                "relationship": "REQUIRES",
                "evidence": notice,
            }
        ],
    }
    edge = validate_extraction(payload, notice + " " + requirement).edges[0]
    assert (edge.source, edge.relationship, edge.target) == ("bid", "REQUIRES", "nda")
    assert edge.evidence == requirement
