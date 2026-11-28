"""Reviewed passage labels, independent from model suggestions."""

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(
    os.environ.get("CLARIFIBIDS_DATA_DIR") or Path(__file__).resolve().parents[3]
)
REVIEW_FILE = DATA_DIR / "audience_reviews.json"
BUSINESS_AUDIENCES = frozenset({"Bidder", "Foreign Bidder", "Department User"})
VALID_LABELS = BUSINESS_AUDIENCES | {"GENERAL", "ADMIN"}

BIDDERS = ("Bidder", "Foreign Bidder")
DEPARTMENT = ("Department User",)
# Reviewed coverage for FAQ entries which Groq left unassigned.
FAQ_AUDIENCES = {
    15: ("GENERAL",),
    16: BIDDERS,
    19: DEPARTMENT,
    33: DEPARTMENT,
    34: DEPARTMENT,
    35: BIDDERS,
    36: DEPARTMENT,
    37: BIDDERS,
    48: DEPARTMENT,
    49: DEPARTMENT,
    51: DEPARTMENT,
}
SOURCE_AUDIENCES = {
    ("Bidder_Enrollment_Manual.pdf", 5): (
        "login id, correspondence email address",
        ("Bidder",),
    ),
    ("Bidder_Enrollment_Manual.pdf", 17): (
        "select the “foreign” radio button",
        ("Foreign Bidder",),
    ),
    ("Bidder_Enrollment_Manual.pdf", 18): ("click submit button", ("Foreign Bidder",)),
    ("Bidder_Enrollment_Manual.pdf", 19): ("select preferential category", ("Bidder",)),
    ("ChecklistForDepartmentUsers.pdf", 4): (
        "account mapping spreadsheet to be attached",
        ("Department User",),
    ),
    ("Bid submission with NDA.pdf", 12): ("freeze nda button", BIDDERS),
    ("Bid submission with NDA.pdf", 14): (
        "only when the department user accepts",
        BIDDERS,
    ),
    ("Bid submission with NDA.pdf", 15): ("your nda documents are accepted", BIDDERS),
    ("FAQ.docx", 9): (
        "separate boq for facilitating boq with international currencies",
        BIDDERS,
    ),
    ("FAQ.docx", 10): ("nic does not charge the bidders for enrollment", BIDDERS),
    ("FAQ.docx", 11): (
        "your enrollment is valid as long as your business exists",
        BIDDERS,
    ),
    ("FAQ.docx", 12): (
        "using the user id, password and the digital signature certificate",
        BIDDERS,
    ),
    ("FAQ.docx", 13): ("except your loginid can be changed", BIDDERS),
    ("FAQ.docx", 17): ("only one dsc can be mapped with one user account", BIDDERS),
    ("FAQ.docx", 18): (
        "as long as the dsc is valid and as per the requirements",
        BIDDERS,
    ),
    ("FAQ.docx", 20): ("if department user has to renew dsc", ("Department User",)),
    ("FAQ.docx", 21): (
        "to unblock your dsc please contact the service provider",
        BIDDERS,
    ),
    ("FAQ.docx", 55): (
        "without both encryption certificates, the bids cannot be decrypted",
        ("GENERAL",),
    ),
}


def source_audience(filename, location, content, kind):
    if kind != "text":
        return None
    rule = SOURCE_AUDIENCES.get((filename, location))
    if rule and rule[0] in " ".join(content.casefold().split()):
        return rule[1]
    return None


def unresolved_audience(filename, location, kind, section, baseline):
    """Apply the reviewed manual scope to passages without a model label."""
    if filename == "FAQ.docx":
        return FAQ_AUDIENCES.get(location, ("ADMIN",))
    if filename == "Bidder_Enrollment_Manual.pdf":
        if kind == "ocr" and section in {
            "Page 9, screenshot 2",
            "Page 10, screenshot 1",
            "Page 17, screenshot 1",
            "Page 19, screenshot 1",
        }:
            return ("ADMIN",)
        if location in {17, 18}:
            return ("Foreign Bidder",)
        if location in {9, 10, 11, 14, 15, 19, 20}:
            return ("Bidder",)
    if (
        filename == "Bidder user manual for QCBS flow.pdf"
        and kind == "ocr"
        and (section in {"Page 27, screenshot 2", "Page 28, screenshot 2"})
    ):
        return ("ADMIN",)
    return baseline


def passage_id(filename, passage):
    record = [
        filename,
        passage.section,
        passage.page,
        passage.item,
        passage.kind,
        passage.question,
        passage.content,
    ]
    return hashlib.sha256(json.dumps(record, ensure_ascii=False).encode()).hexdigest()


def validate_labels(labels):
    if (
        not isinstance(labels, list)
        or not labels
        or any(
            not isinstance(label, str) or label not in VALID_LABELS for label in labels
        )
    ):
        raise ValueError("Use one or more recognized audience labels.")
    if len(labels) != len(set(labels)) or (
        len(labels) > 1 and ({"GENERAL", "ADMIN"} & set(labels))
    ):
        raise ValueError("GENERAL and ADMIN must stand alone. Roles must be unique.")
    return tuple(sorted(labels))


@dataclass(frozen=True)
class AudienceReview:
    approved: dict[str, tuple[str, ...]]
    version: str

    def roles_for(self, identifier, baseline):
        if baseline == ("ADMIN",):
            return baseline
        roles = self.approved.get(identifier, ())
        allowed = BUSINESS_AUDIENCES if baseline == ("GENERAL",) else set(baseline)
        requested = BUSINESS_AUDIENCES if roles == ("GENERAL",) else set(roles)
        if not requested <= allowed:
            raise ValueError(
                f"Reviewed roles exceed the manual scope for {identifier}."
            )
        return roles


def load_audience_review(path=None):
    path = REVIEW_FILE if path is None else path
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if (
        not isinstance(data, dict)
        or set(data) != {"approved"}
        or not isinstance(data["approved"], dict)
    ):
        raise ValueError("Audience review must contain only an approved mapping.")
    approved = {}
    for identifier, labels in data["approved"].items():
        if len(identifier) != 64 or any(
            c not in "0123456789abcdef" for c in identifier
        ):
            raise ValueError("Invalid reviewed passage ID.")
        approved[identifier] = validate_labels(labels)
    digest = hashlib.sha256(
        json.dumps(
            [approved, sorted(SOURCE_AUDIENCES.items()), "unresolved-scope-v1"],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return AudienceReview(approved, f"reviewed-{digest}")
