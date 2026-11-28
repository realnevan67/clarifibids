import re
from typing import Any, Dict, List

import numpy as np
from app.services.embedding.embedding_service import embedding_service
from app.services.retrieval.public_search import PROCUREMENT_SCOPE

# Canonical category definitions & anchor descriptions from dissertation
CATEGORY_DESCRIPTIONS = {
    "Technical Assistance": (
        "Issues related to Digital Signature Certificate DSC token detection, drivers, "
        "Java Runtime Environment JRE configuration, browser settings, operating system, and hardware requirements."
    ),
    "Tender & Bid Information": (
        "Information regarding active tenders, tender notices, bid submission, EMD fee payment, "
        "Bill of Quantities BOQ, corrigendum, covers, packets, and exemption policies."
    ),
    "Portal Usage & User Management": (
        "Bidder enrollment, user registration, account login, password reset, profile management, "
        "and portal navigation."
    ),
    "Security Information": (
        "Encryption standards, digital signature validity, certifying authorities CA, "
        "bid tampering prevention, and data privacy."
    ),
    "Foreign Bidder Information": (
        "Guidelines for international bidders, foreign currency submission, foreign DSC certification, "
        "and country specific procurement policies."
    ),
    "Portal Guidelines & Procurement Terms": (
        "Standard GePNIC procurement terms, portal rules, Indian Standard Time IST reference, "
        "general user features, and procurement lifecycle overviews."
    ),
}

UNRELATED_TERMS = re.compile(
    r"\b(?:minecraft|video games?|cricket|football|recipes?|baking|poems?|"
    r"song lyrics|cryptocurrency|stocks?|movie recommendations?)\b",
    re.I,
)

UNRELATED_TOPICS = (
    "Video games, Minecraft, gaming mods, game servers, and gaming hardware.",
    "Sports, cricket, football, celebrity news, movies, and entertainment.",
    "Cooking, food recipes, baking, restaurant menus, and nutrition.",
    "General Java or Python programming lessons, language syntax and application development.",
    "General knowledge and trivia, world capitals, history, and geography.",
    "Creative writing, poems, stories, jokes, and song lyrics.",
    "Financial market prices, cryptocurrency, stocks, and foreign exchange rates.",
)

ENTITY_RULES = {
    "DSC": [
        "dsc",
        "digital signature",
        "token",
        "usb token",
        "crypto",
        "e-token",
        "dongle",
    ],
    "JRE": ["jre", "java", "runtime environment", "applet", "java security"],
    "Browser": ["firefox", "chrome", "internet explorer", "edge", "browser"],
    "EMD": ["emd", "earnest money", "bank guarantee", "bg", "exemption", "msme"],
    "BOQ": ["boq", "bill of quantities", "financial bid", "price bid", "rate"],
    "Tender": ["tender", "corrigendum", "closing date", "schedule", "packet", "cover"],
}


class QueryUnderstandingService:
    def __init__(self):
        self._centroids: Dict[str, np.ndarray] = {}
        self._unrelated_vectors: list = []

    def _init_centroids(self):
        if not self._centroids:
            self._unrelated_vectors = embedding_service.embed_batch(
                list(UNRELATED_TOPICS)
            )
            self._centroids = {
                category: np.array(vector, dtype=np.float32)
                for category, vector in zip(
                    CATEGORY_DESCRIPTIONS,
                    embedding_service.embed_batch(list(CATEGORY_DESCRIPTIONS.values())),
                    strict=True,
                )
            }

    def extract_entities(self, query: str) -> List[str]:
        q_lower = query.lower()
        extracted = []
        for entity, keywords in ENTITY_RULES.items():
            for kw in keywords:
                if re.search(r"\b" + re.escape(kw) + r"\b", q_lower):
                    extracted.append(entity)
                    break
        return extracted

    def determine_depth_level(self, query: str, entities: List[str]) -> str:
        q_lower = query.lower()
        if re.search(r"\b(compare|versus|difference between|both)\b", q_lower):
            return "Multi-source"
        if re.search(
            r"\b(prerequisites?|depend(?:s|encies|ent)?|sequence|multi-hop|after|before|until|then)\b",
            q_lower,
        ):
            return "Multi-hop"
        if re.search(
            r"\b(how (?:do|does|can|should|to)|steps|procedure|install|enrol\w*|not detected)\b",
            q_lower,
        ):
            return "Procedural"
        if re.search(r"\b(foreign|exemption|msme|if i am|department)\b", q_lower):
            return "Context-dependent"
        return "Direct"

    def classify_query(
        self, query: str, user_role: str = "Bidder", query_vector=None
    ) -> Dict[str, Any]:
        self._init_centroids()
        q_vec = np.array(
            embedding_service.embed_text(query)
            if query_vector is None
            else query_vector,
            dtype=np.float32,
        )

        # Compute cosine similarity with each centroid
        best_cat = "Portal Guidelines & Procurement Terms"
        best_score = -1.0

        for cat, centroid in self._centroids.items():
            # Normalized vectors, dot product = cosine similarity
            sim = float(np.dot(q_vec, centroid))
            if sim > best_score:
                best_score = sim
                best_cat = cat

        entities = self.extract_entities(query)
        depth_level = self.determine_depth_level(query, entities)

        # Generic tokens such as "Java", "rate" and "browser" alone do not establish scope.
        unrelated_score = max(
            float(np.dot(q_vec, vector)) for vector in self._unrelated_vectors
        )
        if not PROCUREMENT_SCOPE.search(query) and (
            best_score < 0.52
            or UNRELATED_TERMS.search(query)
            or unrelated_score > best_score + 0.025
        ):
            return {
                "category": "Out-of-Domain / Irrelevant Inquiry",
                "subcategory": "Non-Procurement Subject",
                "intent": "Unrelated Inquiry",
                "depth_level": "None",
                "confidence_score": round(best_score, 4),
                "entities": [],
                "is_out_of_domain": True,
                "required_context": {
                    "user_role": user_role,
                    "domain": "External",
                    "extracted_entities": [],
                },
            }

        # Subcategory & Intent mapping
        subcategory = "General"
        intent = "General Inquiry"
        if "DSC" in entities:
            subcategory = "Digital Signature"
            intent = "DSC Verification & Detection"
        elif "EMD" in entities:
            subcategory = "Tender Fee & EMD"
            intent = "EMD Requirement & Exemption"
        elif "JRE" in entities or "Browser" in entities:
            subcategory = "Client System Prerequisites"
            intent = "Environment Configuration"

        return {
            "category": best_cat,
            "subcategory": subcategory,
            "intent": intent,
            "depth_level": depth_level,
            "confidence_score": round(best_score, 4),
            "entities": entities,
            "is_out_of_domain": False,
            "required_context": {
                "user_role": user_role,
                "domain": "GePNIC",
                "extracted_entities": entities,
            },
        }


query_understanding_service = QueryUnderstandingService()
