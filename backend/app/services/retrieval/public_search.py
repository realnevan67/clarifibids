"""Search public procurement pages without adding them to the manual corpus."""

import logging
import re
from html import unescape
from urllib.parse import urlsplit
from xml.etree import ElementTree

import httpx

logger = logging.getLogger(__name__)

PUBLIC_PORTALS = frozenset(
    {
        "eprocure.gov.in",
        "etenders.gov.in",
        "tntenders.gov.in",
        "hptenders.gov.in",
        "mahatenders.gov.in",
        "gem.gov.in",
    }
)
PROCUREMENT_SCOPE = re.compile(
    r"\b(?:gepnic|cppp|central public procurement portal|e[ -]?procurement|bidder|bid submission|bid opening|"
    r"tenders?|corrigend(?:um|a)|boq|bill of quantities|earnest money|emd)\b",
    re.I,
)
PRIVATE_SCOPE = re.compile(
    r"\b(?:internal|confidential|private|l1|password\s*(?:is|[:=])|api key)\b"
    r"|[\w.+-]+@[\w.-]+\.[a-z]{2,}",
    re.I,
)
SEARCH_STOP = set(
    "the and where what how when which can does for from are about gepnic cppp "
    "eprocurement portal tender tenders bidder public procurement government".split()
)


def permits_public_search(query):
    return bool(PROCUREMENT_SCOPE.search(query)) and not PRIVATE_SCOPE.search(query)


def search_terms(text):
    return set(re.findall(r"\b[a-z0-9]{3,}\b", text.casefold())) - SEARCH_STOP


def clean_snippet(text):
    return " ".join(re.sub(r"<[^>]*>", " ", unescape(text or "")).split())


def relevant_results(feed, query):
    terms = search_terms(query)
    if not terms:
        return []
    results = {}
    for item in ElementTree.fromstring(feed).findall("./channel/item"):
        url = (item.findtext("link") or "").strip()
        try:
            parsed = urlsplit(url)
            allowed = (
                parsed.scheme == "https"
                and parsed.hostname in PUBLIC_PORTALS
                and not parsed.username
                and not parsed.password
                and parsed.port in (None, 443)
            )
        except ValueError:
            continue
        if not allowed:
            continue
        title = clean_snippet(item.findtext("title"))
        excerpt = clean_snippet(item.findtext("description"))
        match = search_terms(f"{title} {excerpt}") & terms
        if len(excerpt) < 35 or not match or len(match) < min(2, len(terms)):
            continue
        results.setdefault(
            url,
            (
                len(match),
                {
                    "source": title or parsed.hostname,
                    "url": url,
                    "source_type": "web",
                    "content_snippet": excerpt[:600],
                },
            ),
        )
    return [
        source for _, source in sorted(results.values(), key=lambda pair: -pair[0])[:3]
    ]


async def search_public_procurement(query):
    if not permits_public_search(query):
        return []
    async with httpx.AsyncClient(timeout=4.0) as client:
        for search in (
            f"{query} GePNIC eprocure.gov.in",
            "CPPP eprocure.gov.in eProcurement System Government of India",
        ):
            try:
                response = await client.get(
                    "https://www.bing.com/search", params={"format": "rss", "q": search}
                )
                response.raise_for_status()
                if len(response.content) <= 500_000:
                    matches = relevant_results(response.content, query)
                    if matches:
                        return matches
            except (httpx.HTTPError, ElementTree.ParseError):
                logger.debug("Public procurement search request unavailable")
    return []
