"""Knowledge-base search with a lexical confidence score.

Each article is indexed once, with IDF weights for its terms. A query's confidence is the share of its
weight that the best-matching article covers. Unrelated questions score near 0, so the supervisor
escalates instead of guessing. Articles whose title or tags match the question rank above articles
that only mention it, so the best article wins even when a generic term (such as the brand name)
appears in several articles.
"""
import math
import re
from collections import Counter
from dataclasses import dataclass

from agentic.tools.ticket_store import TicketStore

UNSEEN_TERM_WEIGHT = 1.0

STOPWORDS = frozenset(
    "a an the is are am was be do does did i me my mine we our you your it its t m s can could would "
    "should will to of in on at for from by as and or not no yes have has had how what when where which "
    "who why this that there these those please want need any so if get just with about into".split()
)

# Maps variants to one canonical term so "cancelled", "cancelation" and "cancel" all match.
SYNONYMS = {
    "log": "login", "logging": "login", "signin": "login", "sign": "login",
    "cancel": "cancellation", "cancelled": "cancellation", "canceled": "cancellation",
    "cancelation": "cancellation", "cancelling": "cancellation", "unsubscribe": "cancellation",
    "reserve": "reservation", "reserved": "reservation", "reserving": "reservation",
    "booking": "reservation", "book": "reservation", "booked": "reservation",
    "charged": "charge", "charging": "charge", "payment": "charge", "billing": "charge",
    "refunded": "refund", "refunds": "refund",
    "paused": "pause", "pausing": "pause",
}


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokenize(text: str) -> frozenset[str]:
    terms = set()
    for raw in re.findall(r"[a-z0-9]+", text.lower()):
        if raw in STOPWORDS:
            continue
        term = _stem(raw)
        terms.add(SYNONYMS.get(term, term))
    return frozenset(terms)


@dataclass(frozen=True)
class IndexedArticle:
    article_id: str
    title: str
    content: str
    tags: str
    terms: frozenset[str]
    heading_terms: frozenset[str]  # title and tags: a match here says the article is about the topic


class KnowledgeBase:
    def __init__(self, store: TicketStore, account_id: str):
        self.store = store
        self.account_id = account_id
        self._articles: list[IndexedArticle] | None = None
        self._idf: dict[str, float] = {}

    def refresh(self) -> None:
        """Drops the cached index so the next search reads the articles table again."""
        self._articles = None

    def _build_index(self) -> None:
        self._articles = [
            IndexedArticle(
                article_id=row["article_id"],
                title=row["title"],
                content=row["content"],
                tags=row["tags"],
                terms=tokenize(f"{row['title']} {row['tags']} {row['content']}"),
                heading_terms=tokenize(f"{row['title']} {row['tags']}"),
            )
            for row in self.store.list_articles(self.account_id)
        ]
        doc_freq = Counter(term for article in self._articles for term in article.terms)
        n_docs = len(self._articles)
        self._idf = {term: math.log((n_docs + 1) / (df + 1)) + 1 for term, df in doc_freq.items()}

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        if self._articles is None:
            self._build_index()
        terms = tokenize(query)
        if not terms or not self._articles:
            return []
        # Terms not in any article get a neutral weight: they lower confidence, but do not drown out known terms.
        weights = {term: self._idf.get(term, UNSEEN_TERM_WEIGHT) for term in terms}
        total_weight = sum(weights.values())
        scored = []
        for article in self._articles:
            matched = [term for term in weights if term in article.terms]
            if not matched:
                continue
            coverage = sum(weights[term] for term in matched) / total_weight
            # Ranking favours articles whose title or tags match the question, over articles that only mention it.
            ranking = sum(weights[term] * (2 if term in article.heading_terms else 1) for term in matched)
            scored.append((ranking, coverage, article))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            {
                "article_id": article.article_id,
                "title": article.title,
                "content": article.content,
                "tags": article.tags,
                "score": round(coverage, 3),
            }
            for _, coverage, article in scored[:top_k]
        ]
