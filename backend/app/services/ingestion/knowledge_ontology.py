"""Reviewed knowledge assertions with exact, role-scoped manual provenance."""

from uuid import NAMESPACE_URL, uuid5

from app.models import Document, DocumentChunk, GraphEdge, GraphNode
from app.services.ingestion.llm_graph import (
    RELATIONSHIPS as GENERATED_RELATIONSHIPS,
)
from app.services.ingestion.llm_graph import (
    chunk_key,
    load_extractions,
    validate_extraction,
)
from sqlalchemy import delete, select

NDA = "Bid submission with NDA.pdf"
ENROLLMENT = "Bidder_Enrollment_Manual.pdf"
FAQ = "FAQ.docx"
BIDDER_SUPPORT = "ChecklistForBidders.pdf"
DEPARTMENT_SUPPORT = "ChecklistForDepartmentUsers.pdf"
ROLES = ("Bidder", "Foreign Bidder", "Department User")
VERSION = "reviewed-ontology-v1"

# kind, label, aliases, source file, PDF page / FAQ entry, required text
ASSERTIONS = {
    "nda_pending": (
        "ISSUE",
        "NDA pending approval",
        ["nda pending", "pending for approval"],
        NDA,
        14,
        "pending for Approval",
    ),
    "nda_upload": (
        "PROCEDURE",
        "Upload and digitally sign the NDA",
        ["upload nda", "digitally signed nda"],
        NDA,
        9,
        "Upload & Sign",
    ),
    "nda_verify": (
        "PROCEDURE",
        "Verify the uploaded NDA",
        ["verify nda", "verify the nda"],
        NDA,
        10,
        "verify the uploaded nda",
    ),
    "nda_verified": (
        "CONDITION",
        "NDA status is Verified",
        ["verified nda", "nda verification"],
        NDA,
        12,
        "status has been changed to Verified",
    ),
    "nda_freeze": (
        "PROCEDURE",
        "Freeze the verified NDA",
        ["freeze nda", "freezing the nda"],
        NDA,
        12,
        "Freeze NDA button",
    ),
    "nda_approval": (
        "RULE",
        "NDA approval is required before bidding",
        ["nda approval", "approved nda", "nda"],
        NDA,
        14,
        "department user accepts",
    ),
    "nda_continue": (
        "PROCEDURE",
        "Continue bidding after NDA acceptance",
        ["continue bidding", "accepted nda"],
        NDA,
        15,
        "nda documents are Accepted",
    ),
    "foreign_form": (
        "PROCEDURE",
        "Complete the foreign bidder enrollment form",
        ["foreign bidder", "overseas supplier", "foreign enrollment"],
        ENROLLMENT,
        17,
        "fill out the Enrollment Form",
    ),
    "foreign_login": (
        "CONDITION",
        "Foreign bidder login ID uses email format",
        ["foreign bidder login", "login id format"],
        ENROLLMENT,
        17,
        "Login ID should be in the format of an email address",
    ),
    "foreign_submit": (
        "PROCEDURE",
        "Submit the foreign bidder enrollment form",
        ["submit enrollment", "foreign enrollment submission"],
        ENROLLMENT,
        18,
        "Click Submit button",
    ),
    "dsc_issue": (
        "ISSUE",
        "DSC deactivation request",
        ["dsc deactivation", "deactivate dsc", "deactivate my digital signature"],
        BIDDER_SUPPORT,
        4,
        "dsc deactivation request",
    ),
    "dsc_details": (
        "PROCEDURE",
        "Provide the DSC deactivation checklist details",
        ["dsc deactivation form", "dsc deactivation details"],
        BIDDER_SUPPORT,
        4,
        "reasons for deactivation request",
    ),
    "dsc_form": (
        "CONDITION",
        "DSC deactivation form must be attached",
        ["deactivation form"],
        BIDDER_SUPPORT,
        4,
        "dsc deactivation form",
    ),
    "dept_issue": (
        "ISSUE",
        "Department account mapping request",
        ["account mapping", "map a department account"],
        DEPARTMENT_SUPPORT,
        4,
        "account mapping request",
    ),
    "dept_mapping": (
        "PROCEDURE",
        "Provide department account mapping details",
        ["account mapping details"],
        DEPARTMENT_SUPPORT,
        4,
        "successful Account Mapping",
    ),
    "dept_sheet": (
        "CONDITION",
        "Account mapping spreadsheet must be attached",
        ["account mapping spreadsheet"],
        DEPARTMENT_SUPPORT,
        4,
        "account mapping spreadsheet",
    ),
    "dept_rule": (
        "RULE",
        "Nodal Officer assigns or removes opener roles",
        ["nodal officer", "bid opener", "assign opener role"],
        FAQ,
        61,
        "nodal officer role can assign",
    ),
    "decryption_failure": (
        "ISSUE",
        "Bid opener decryption failure",
        [
            "bid opener decryption failure",
            "dsc cannot be used for decryption",
            "lost bid opener dsc",
        ],
        FAQ,
        55,
        "dsc cannot be used for decryption",
    ),
    "multiparty_decryption": (
        "PROCEDURE",
        "Multi-party bid decryption procedure",
        ["multi-party bid decryption", "bid opener quorum", "bid decryption"],
        FAQ,
        55,
        "without both encryption certificates, the bids cannot be decrypted",
    ),
    "two_of_two": (
        "CONDITION",
        "Two-of-two requires both encryption certificates",
        ["2 of 2 bid openers", "two-of-two", "both encryption certificates"],
        FAQ,
        55,
        "without both encryption certificates, the bids cannot be decrypted",
    ),
    "two_of_four": (
        "RULE",
        "Two-of-four is the recommended setup",
        ["2 of 4 bid openers", "two-of-four"],
        FAQ,
        55,
        "it is always suggested to have 2 of 4 bid openers option selected",
    ),
    "time": (
        "RULE",
        "Portal date and time use IST",
        ["portal time", "time format", "timestamps"],
        FAQ,
        4,
        "dd-mon-yyyy",
    ),
}
RELATIONSHIPS = (
    ("nda_upload", "PRECEDES", "nda_verify"),
    ("nda_verify", "PRECEDES", "nda_freeze"),
    ("nda_freeze", "REQUIRES", "nda_verified"),
    ("nda_freeze", "MAY_RESULT_IN", "nda_pending"),
    ("nda_pending", "GOVERNED_BY", "nda_approval"),
    ("nda_continue", "REQUIRES", "nda_approval"),
    ("nda_approval", "ENABLES", "nda_continue"),
    ("foreign_form", "REQUIRES", "foreign_login"),
    ("foreign_form", "PRECEDES", "foreign_submit"),
    ("dsc_issue", "ADDRESSED_BY", "dsc_details"),
    ("dsc_details", "REQUIRES", "dsc_form"),
    ("dept_issue", "ADDRESSED_BY", "dept_mapping"),
    ("dept_mapping", "REQUIRES", "dept_sheet"),
    ("decryption_failure", "OCCURS_DURING", "multiparty_decryption"),
    ("multiparty_decryption", "REQUIRES", "two_of_two"),
    ("two_of_two", "HAS_RECOMMENDATION", "two_of_four"),
)
HOP_RELATIONS = (
    {kind for _, kind, _ in RELATIONSHIPS}
    | set(GENERATED_RELATIONSHIPS)
    | {"SUPPORTED_BY", "NEXT_CHUNK"}
)


async def synchronize_ontology(session):
    rows = (
        await session.execute(
            select(Document, DocumentChunk, GraphNode)
            .join(DocumentChunk, DocumentChunk.document_id == Document.id)
            .join(
                GraphNode,
                (GraphNode.entity_id == DocumentChunk.id)
                & (GraphNode.node_type == "CHUNK"),
            )
            .where(Document.status == "INDEXED")
        )
    ).all()
    if not rows:
        return 0
    snapshot = uuid5(
        NAMESPACE_URL, VERSION + ":" + ",".join(sorted({str(d.id) for d, _, _ in rows}))
    )
    role_nodes = {}
    existing = {
        n.id: n
        for n in (
            await session.scalars(
                select(GraphNode).where(
                    GraphNode.metadata_["ontology_snapshot"].as_string()
                    == str(snapshot)
                )
            )
        ).all()
    }
    nodes, links = {}, {}

    def node(key, kind, title, **meta):
        identifier = uuid5(snapshot, key)
        metadata = {"ontology_snapshot": str(snapshot), **meta}
        if identifier not in existing:
            session.add(
                GraphNode(id=identifier, name=title, node_type=kind, metadata_=metadata)
            )
        else:
            existing[identifier].metadata_ = metadata
        return identifier

    def edge(src, kind, dst, **metadata):
        links[src, kind, dst] = metadata

    for role in ROLES:
        role_nodes[role] = node(role, "ROLE", role, audience_roles=[role])
    for key, (kind, title, aliases, filename, location, anchor) in ASSERTIONS.items():
        matching = [
            (chunk, graph)
            for doc, chunk, graph in rows
            if doc.file_name == filename
            and (chunk.page_number or chunk.metadata_.get("item_number")) == location
            and " ".join(anchor.casefold().split())
            in " ".join(chunk.content.casefold().split())
            and chunk.metadata_.get("extraction") == "text"
        ]
        if not matching:
            continue  # A changed manual must still attest to the assertion.
        scopes = set()
        for chunk, _ in matching:
            roles = set(chunk.metadata_.get("audience_roles", []))
            scopes.update(ROLES if "GENERAL" in roles else roles)
        identifier = node(
            key, kind, title, aliases=aliases, audience_roles=sorted(scopes)
        )
        nodes[key] = identifier, scopes
        for _, graph in matching:
            edge(identifier, "SUPPORTED_BY", graph.id)
        for role in scopes.intersection(role_nodes):
            edge(role_nodes[role], "MAY_ACCESS", identifier)
    for source, kind, target in RELATIONSHIPS:
        if source in nodes and target in nodes and nodes[source][1] & nodes[target][1]:
            edge(nodes[source][0], kind, nodes[target][0])
    generated = load_extractions()
    generated_count = 0
    for doc, chunk, chunk_node in rows:
        roles = set(chunk.metadata_.get("audience_roles", []))
        scopes = (
            set(ROLES) if "GENERAL" in roles else roles.intersection((*ROLES, "ADMIN"))
        )
        key = chunk_key(doc.file_name, chunk.content)
        if not scopes or key not in generated:
            continue
        try:
            extraction = validate_extraction(generated[key], chunk.content)
        except ValueError:
            continue
        identifiers = {}
        for concept in extraction.nodes:
            identifier = node(
                f"groq:{chunk.id}:{concept.id}",
                concept.kind,
                concept.name.strip(),
                aliases=list(dict.fromkeys([concept.name.strip(), *concept.aliases])),
                audience_roles=sorted(scopes),
                generated_by="groq",
                evidence_quote=concept.evidence,
            )
            identifiers[concept.id] = identifier
            generated_count += 1
            edge(identifier, "SUPPORTED_BY", chunk_node.id)
            for role in scopes.intersection(role_nodes):
                edge(role_nodes[role], "MAY_ACCESS", identifier)
        for relation in extraction.edges:
            edge(
                identifiers[relation.source],
                relation.relationship,
                identifiers[relation.target],
                generated_by="groq",
                source_chunk_id=str(chunk.id),
                evidence_quote=relation.evidence,
            )
    await session.flush()
    edge_ids = {
        uuid5(snapshot, f"{a}:{kind}:{b}"): (a, kind, b, metadata)
        for (a, kind, b), metadata in links.items()
    }
    already = {
        item.id: item
        for item in (
            await session.scalars(
                select(GraphEdge).where(GraphEdge.source_node_id.in_(existing))
            )
        ).all()
    }
    obsolete = already.keys() - edge_ids.keys()
    if obsolete:
        await session.execute(delete(GraphEdge).where(GraphEdge.id.in_(obsolete)))
    for key, (a, kind, b, metadata) in edge_ids.items():
        if key in already:
            if already[key].metadata_ != metadata:
                already[key].metadata_ = metadata
        else:
            session.add(
                GraphEdge(
                    id=key,
                    source_node_id=a,
                    target_node_id=b,
                    relationship_type=kind,
                    metadata_=metadata,
                )
            )
    return len(nodes) + generated_count
