"""Compare retrieval methods against evidence locations reviewed in the manuals."""

import argparse
import asyncio
import json
import re
from dataclasses import dataclass
from time import perf_counter

from app.llm.groq_provider import get_llm_provider
from app.services.classification.query_understanding import query_understanding_service
from app.services.response.prompt_service import (
    build_llm_messages,
    local_excerpt_selection,
    validate_selections,
)
from app.services.retrieval.graph_service import graph_service
from app.services.retrieval.rag_pipeline import rag_pipeline

FAQ = "FAQ.docx"
NDA = "Bid submission with NDA.pdf"
ENROLLMENT = "Bidder_Enrollment_Manual.pdf"
SOP = "eProcSupport-L1-SoP-ver-1.1-2024-July18-accepted.pdf"
MIN_EVALUATION_CASES = 30
METHODS = ("vector", "keyword_vector", "graph_only", "graph_vector")


@dataclass(frozen=True)
class Case:
    question: str
    role: str
    expected: tuple = ()
    phrases: tuple = ()


CASES = [
    Case(
        "What is the default GePNIC date and time format?",
        "Bidder",
        ((FAQ, "item", 4),),
        ("dd-mon-yyyy",),
    ),
    Case(
        "What is the default GePNIC date and time format?",
        "Foreign Bidder",
        ((FAQ, "item", 4),),
        ("dd-mon-yyyy",),
    ),
    Case(
        "Which role assigns or removes the Bid Opener role?",
        "Department User",
        ((FAQ, "item", 61),),
        ("nodal officer",),
    ),
    Case(
        "How do I complete NDA submission after signing?",
        "Bidder",
        ((NDA, "page", 10), (NDA, "page", 12), (NDA, "page", 14)),
        ("verify", "freeze nda"),
    ),
    Case(
        "What is required to fill out the bidder enrollment form?",
        "Bidder",
        ((ENROLLMENT, "page", 5),),
        ("login id", "email"),
    ),
    Case(
        "How do I enroll as a foreign bidder?",
        "Foreign Bidder",
        ((ENROLLMENT, "page", 17), (ENROLLMENT, "page", 18)),
        ("login id", "click submit button"),
    ),
    Case(
        "What should I click to continue Stage 2 bid submission?",
        "Bidder",
        (("Bid submission_2 Stage Bidding.pdf", "page", 19),),
        ("proceed for bid submission",),
    ),
    Case(
        "What does the QCBS bidder manual cover?",
        "Bidder",
        (("Bidder user manual for QCBS flow.pdf", "page", 3),),
        ("quality",),
    ),
    Case(
        "What information is needed for a DSC deactivation request?",
        "Bidder",
        (("ChecklistForBidders.pdf", "page", 4),),
        ("deactivation",),
    ),
    Case(
        "Which spreadsheet should a department attach for account mapping?",
        "Department User",
        (("ChecklistForDepartmentUsers.pdf", "page", 4),),
        ("account mapping spreadsheet",),
    ),
    Case("What is the capital of France?", "Bidder"),
    Case("What is the internal L1 support escalation procedure?", "Bidder"),
    Case(
        "Can bidders use another client system for their account?",
        "Bidder",
        ((FAQ, "item", 3),),
        ("carry your dsc",),
    ),
    Case(
        "Where is the free tender schedule listed?",
        "Foreign Bidder",
        ((FAQ, "item", 5),),
        ("latest active tenders", "free of cost"),
    ),
    Case(
        "What happens to bids with virus-infected attachments?",
        "Bidder",
        ((FAQ, "item", 6),),
        ("likely to be rejected",),
    ),
    Case(
        "Where can I find tools to view tender files?",
        "Bidder",
        ((FAQ, "item", 7),),
        ("downloads link",),
    ),
    Case(
        "Does NIC charge bidders for online enrollment?",
        "Foreign Bidder",
        ((FAQ, "item", 10),),
        ("does not charge",),
    ),
    Case(
        "How long is online enrollment valid?",
        "Bidder",
        ((FAQ, "item", 11),),
        ("as long as your business exists",),
    ),
    Case(
        "What credentials do I use after registering?",
        "Foreign Bidder",
        ((FAQ, "item", 12),),
        ("user id", "password", "digital signature certificate"),
    ),
    Case(
        "Can I change my login ID in my profile?",
        "Bidder",
        ((FAQ, "item", 13),),
        ("except your loginid",),
    ),
    Case(
        "Where can I change the password after login?",
        "Bidder",
        ((FAQ, "item", 14),),
        ("change password", "dash board"),
    ),
    Case(
        "Can a single DSC be linked to two user accounts?",
        "Foreign Bidder",
        ((FAQ, "item", 17),),
        ("only one dsc can be mapped with one user account",),
    ),
    Case(
        "Can I reuse a valid DSC I bought for another tendering system?",
        "Bidder",
        ((FAQ, "item", 18),),
        ("as long as the dsc is valid",),
    ),
    Case(
        "Who do I contact to unblock my DSC?",
        "Foreign Bidder",
        ((FAQ, "item", 21),),
        ("contact the service provider",),
    ),
    Case(
        "How should a department retain its old token during DSC renewal?",
        "Department User",
        ((FAQ, "item", 20),),
        ("old token kept intact",),
    ),
    Case(
        "What condition must be met after freezing an NDA and before continuing with bidding?",
        "Foreign Bidder",
        ((NDA, "page", 12), (NDA, "page", 14), (NDA, "page", 15)),
        ("freeze nda button", "department user accepts"),
    ),
    Case(
        "Which field and category do preferential bidders select during enrollment?",
        "Bidder",
        ((ENROLLMENT, "page", 19),),
        ("check box against preferential bidder", "preferential category"),
    ),
    Case(
        "Can I quote a BOQ in a currency other than Indian rupees?",
        "Foreign Bidder",
        ((FAQ, "item", 9),),
        ("separate boq", "international currencies"),
    ),
    Case("What is the current exchange rate to enter in a bid?", "Foreign Bidder"),
    Case("What is the score of tomorrow's cricket match?", "Department User"),
]


def locations(source):
    meta = source.get("metadata", {})
    yield source["file_name"], "page", source.get("page_number")
    yield (
        source["file_name"],
        "item",
        source.get("item_number", meta.get("item_number")),
    )


def measure(case, candidates):
    expected = set(case.expected)
    found = [expected.intersection(locations(chunk)) for chunk in candidates]
    return {
        "precision": round(
            sum(bool(hit) for hit in found) / max(1, len(candidates)), 3
        ),
        "recall": round(len(set().union(*found)) / len(expected), 3),
        "mrr": next(
            (round(1 / index, 3) for index, hit in enumerate(found, 1) if hit), 0
        ),
    }


def normalize(value):
    return " ".join(re.findall(r"\w+", value.casefold()))


def answer_metrics(case, lines, cited):
    # Each factual line must follow the same citation wire format as the live API.
    verified = []
    for line in lines:
        match = re.fullmatch(r"(.+) \[(\d+)\]", line)
        if match and 0 < int(match[2]) <= len(cited):
            source = cited[int(match[2]) - 1]
            if " ".join(match[1].split()) in " ".join(source["content"].split()):
                verified.append((match[1], source))
    expected = set(case.expected)
    gold_lines = [
        text for text, source in verified if expected.intersection(locations(source))
    ]
    answer = " ".join(normalize(text) for text in gold_lines)
    hits = sum(normalize(fact) in answer for fact in case.phrases)
    correctness = (
        hits / len(case.phrases) if expected and case.phrases else float(not lines)
    )
    return {
        "faithfulness": round(len(verified) / len(lines), 3) if lines else None,
        "correctness": round(correctness, 3),
        "exact_correctness": correctness == 1,
        "gold_facts_found": hits,
        "gold_facts_total": len(case.phrases),
        "abstained": not bool(lines),
    }


async def select_answer(case, candidates, mode):
    if not candidates:
        return [], []
    decision = rag_pipeline.evaluator.evaluate(
        case.question, "General Inquiry", candidates
    )
    if not decision["is_sufficient"]:
        return [], []
    if mode == "groq":
        reply = await asyncio.wait_for(
            get_llm_provider().generate(
                build_llm_messages(case.question, case.role, candidates),
                temperature=0,
                max_tokens=480,
            ),
            timeout=24,
        )
        result = reply.content
    else:
        result = json.dumps(
            {"selections": local_excerpt_selection(case.question, candidates)}
        )
    lines, cited = validate_selections(result, candidates)
    if lines is None:
        raise ValueError("Invalid answer selection")
    return lines, cited


async def evaluate(include_answers=False, k=4, answer_mode=None):
    mode = answer_mode or ("groq" if include_answers else "local")
    if mode not in {"local", "groq", "none"} or not 1 <= k <= 20:
        raise ValueError("Use a supported answer mode and K between 1 and 20.")
    if len({(case.role, case.question) for case in CASES}) < MIN_EVALUATION_CASES:
        raise ValueError(
            "The labelled evaluation suite requires at least 30 unique question-role cases."
        )
    rows = []
    for case in CASES:
        vector = await asyncio.to_thread(
            rag_pipeline.embedding_svc.embed_text, case.question
        )
        understanding = await asyncio.to_thread(
            query_understanding_service.classify_query, case.question, case.role, vector
        )
        row = {
            "question": case.question,
            "role": case.role,
            "expected": case.expected,
            "depth": understanding["depth_level"],
            "retrieval": {},
            "answer_checks": {},
        }
        dense_pool = []
        graph_pool = []
        for name in METHODS:
            start = perf_counter()
            if name == "graph_vector":
                merged = {chunk["chunk_id"]: chunk for chunk in dense_pool + graph_pool}
                candidates = sorted(
                    merged.values(),
                    key=lambda chunk: (
                        chunk["ranking_score"]
                        + (0.04 if chunk.get("retrieval_source") else 0)
                    ),
                    reverse=True,
                )[:k]
            elif name == "graph_only":
                reviewed = await graph_service.traverse_ontology(
                    case.question, case.role, vector, k, semantic=False
                )
                topics = await graph_service.retrieve_graph_evidence(
                    case.question, [], "", case.role, vector, k
                )
                graph_pool = list(
                    {chunk["chunk_id"]: chunk for chunk in topics + reviewed}.values()
                )
                candidates = sorted(
                    graph_pool,
                    key=lambda chunk: chunk["ranking_score"],
                    reverse=True,
                )[:k]
            else:
                candidates = await rag_pipeline.rank_chunks(
                    case.question,
                    case.role,
                    k,
                    query_vector=vector,
                    keyword=name == "keyword_vector",
                )
                if name == "vector":
                    dense_pool = candidates
            elapsed = round((perf_counter() - start) * 1000, 1)
            if name == "vector":
                vector_latency = elapsed
            if name == "graph_only":
                graph_latency = elapsed
            if name == "graph_vector":
                elapsed += vector_latency + graph_latency
            if case.expected:
                row["retrieval"][name] = {
                    **measure(case, candidates),
                    "latency_ms": round(elapsed, 1),
                }
            if mode != "none":
                try:
                    lines, cited = (
                        ([], [])
                        if understanding["is_out_of_domain"]
                        else await select_answer(case, candidates, mode)
                    )
                    row["answer_checks"][name] = answer_metrics(case, lines, cited)
                except (RuntimeError, ValueError, TimeoutError) as exc:
                    row["answer_checks"][name] = {"error": type(exc).__name__}
        rows.append(row)

    def summary(section, keys):
        output = {}
        for method in METHODS:
            samples = [row[section][method] for row in rows if method in row[section]]
            aggregates = {}
            for key in keys:
                values = [item[key] for item in samples if item.get(key) is not None]
                aggregates[key] = (
                    round(sum(values) / len(values), 3) if values else None
                )
            output[method] = {
                **aggregates,
                "samples": len(samples),
                "errors": sum("error" in s for s in samples),
            }
        return output

    return {
        "k": k,
        "dataset_size": len(rows),
        "minimum_dataset_size": MIN_EVALUATION_CASES,
        "retrieval_scored_cases": sum(bool(case.expected) for case in CASES),
        "answer_mode": mode,
        "cases": rows,
        "retrieval_means": summary(
            "retrieval", ("precision", "recall", "mrr", "latency_ms")
        ),
        "answer_means": summary(
            "answer_checks", ("faithfulness", "correctness", "exact_correctness")
        )
        if mode != "none"
        else {},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--answers",
        action="store_true",
        help="Use Groq instead of the offline excerpt selector.",
    )
    parser.add_argument("--k", type=int, default=4)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(evaluate(args.answers, args.k)), indent=2))
