"""Decide whether retrieved evidence supports an answer or needs a second pass."""

import re
from typing import Any, Dict, List

from app.core.config import settings


class EvidenceEvaluator:
    """
    Evaluates retrieval quality dynamically to guard against hallucination.
    Decides whether the retrieved documents provide enough factual backing
    before feeding them into the Large Language Model.
    """

    def __init__(
        self,
        relevance_threshold: float = settings.RELEVANCE_THRESHOLD,
        sufficiency_threshold: float = settings.SUFFICIENCY_THRESHOLD,
    ):
        self.relevance_threshold = relevance_threshold
        self.sufficiency_threshold = sufficiency_threshold

    def evaluate(
        self,
        query: str,
        intent: str,
        retrieved_chunks: List[Dict[str, Any]],
        attempt_number: int = 1,
        is_out_of_domain: bool = False,
    ) -> Dict[str, Any]:
        if is_out_of_domain:
            return {
                "is_relevant": False,
                "is_sufficient": False,
                "coverage_score": 0.0,
                "action": "OUT_OF_DOMAIN",
                "reason": "Query is outside the procedural domain of the GePNIC eProcurement portal.",
            }

        if not retrieved_chunks:
            return {
                "is_relevant": False,
                "is_sufficient": False,
                "coverage_score": 0.0,
                "action": "IRRELEVANT_QUERY"
                if attempt_number >= settings.MAX_RETRIEVAL_ATTEMPTS
                else "REFINE",
                "reason": f"No candidate chunks satisfied the minimum relevance threshold ({self.relevance_threshold}).",
            }

        top_score = max(
            chunk.get("similarity_score", 0.0) for chunk in retrieved_chunks
        )
        is_relevant = top_score >= self.relevance_threshold
        stop = {
            "what",
            "where",
            "which",
            "when",
            "does",
            "after",
            "before",
            "used",
            "with",
            "from",
            "the",
            "how",
            "can",
            "for",
            "and",
            "you",
            "gepnic",
        }
        question_terms = set(re.findall(r"\b[a-z0-9]{3,}\b", query.lower())) - stop
        evidence_terms = set(
            re.findall(
                r"\b[a-z0-9]{3,}\b",
                " ".join(
                    chunk.get("content", "").lower() for chunk in retrieved_chunks
                ),
            )
        )
        lexical_coverage = len(question_terms & evidence_terms) / max(
            1, len(question_terms)
        )
        coverage_score = round(
            max(top_score, 0.65 * top_score + 0.35 * lexical_coverage), 4
        )

        is_sufficient = is_relevant and (coverage_score >= self.sufficiency_threshold)

        if is_sufficient:
            action = "PROCEED"
            reason = f"Evidence meets relevance ({top_score:.2f} >= {self.relevance_threshold}) and sufficiency criteria."
        elif attempt_number < settings.MAX_RETRIEVAL_ATTEMPTS:
            action = "REFINE"
            reason = f"Evidence coverage ({coverage_score:.2f}) below threshold ({self.sufficiency_threshold}). Triggering corrective pass."
        else:
            action = "EXHAUSTED"
            reason = "Maximum retrieval attempts reached without reaching sufficiency threshold."

        return {
            "is_relevant": is_relevant,
            "is_sufficient": is_sufficient,
            "coverage_score": coverage_score,
            "action": action,
            "reason": reason,
        }


evidence_evaluator = EvidenceEvaluator()
