"""Knowledge agent: retrieves the knowledge-base articles that match the customer's question and scores confidence."""
import re

from agentic.observability import log_event, safe_node
from agentic.state import SupportState, decision_entry, latest_user_text

EMAIL_IN_TEXT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
IDENTITY_PHRASE = re.compile(r"(?:\bmy\s+)?\be-?mail(?:\s+address)?\s*(?:is|:)?\s*[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.IGNORECASE)


def make_knowledge_node(services):
    @safe_node("knowledge")
    def knowledge_node(state: SupportState) -> dict:
        # "My email is ..." is personal data, not topic words, so it is left out of the search.
        query = IDENTITY_PHRASE.sub(" ", latest_user_text(state["messages"]))
        query = EMAIL_IN_TEXT.sub(" ", query)
        articles = services.kb.search(query)
        confidence = articles[0]["score"] if articles else 0.0
        top_title = articles[0]["title"] if articles else None
        log_event(
            "knowledge_searched",
            thread_id=state["thread_id"],
            matches=len(articles),
            confidence=confidence,
            top_article=top_title,
        )
        return {
            "retrieved_articles": articles,
            "confidence": confidence,
            "completed": [*state.get("completed", []), "knowledge"],
            "decision_log": [
                *state.get("decision_log", []),
                decision_entry("knowledge", "searched", confidence=confidence, top_article=top_title),
            ],
        }

    return knowledge_node
