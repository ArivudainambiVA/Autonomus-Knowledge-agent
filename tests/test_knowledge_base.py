"""Knowledge retrieval: correct articles are found, unrelated questions score low, and the KB has enough content."""
import json
import unittest
from unittest.mock import mock_open, patch

from tests.support import EXTERNAL_DATA, ROOT_DIR, SupportTestCase, load_articles

from agentic import settings
from agentic.tools.knowledge_base import tokenize


class NotebookArticleLoadingTests(unittest.TestCase):
    def test_preview_includes_additional_articles_without_duplicates_on_rerun(self):
        notebook = json.loads((ROOT_DIR / "02_core_db_setup.ipynb").read_text(encoding="utf-8"))
        cells = ["".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code"]
        definitions = next(cell for cell in cells if "additional_articles = [" in cell)
        load_index = next(i for i, cell in enumerate(cells) if cell.startswith("cultpass_articles = []"))
        preview_index = cells.index("cultpass_articles")
        validation = next(cell for cell in cells if "if len(cultpass_articles) < 14:" in cell)
        self.assertLess(load_index, preview_index)

        data = (EXTERNAL_DATA / "cultpass_articles.jsonl").read_text(encoding="utf-8")
        originals = [json.loads(line) for line in data.splitlines()]
        namespace = {"json": json}
        exec(definitions, namespace)
        expected = originals + namespace["additional_articles"]
        with patch("builtins.open", mock_open(read_data=data)):
            for _ in range(2):
                exec(cells[load_index], namespace)
                self.assertEqual(namespace["cultpass_articles"], expected)
                exec(validation, namespace)
                self.assertEqual(namespace["cultpass_articles"], expected)


class KnowledgeBaseTests(SupportTestCase):
    def search(self, query):
        return self.services.kb.search(query)

    def test_reservation_question_retrieves_reservation_article(self):
        results = self.search("How do I reserve a spot for an event?")
        self.assertEqual(results[0]["title"], "How to Reserve a Spot for an Event")
        self.assertGreaterEqual(results[0]["score"], settings.KB_CONFIDENCE_THRESHOLD)

    def test_login_question_retrieves_login_article(self):
        results = self.search("I can't log in to my CultPass account")
        self.assertEqual(results[0]["title"], "How to Handle Login Issues?")

    def test_cancellation_question_retrieves_cancellation_article(self):
        results = self.search("How do I cancel my subscription?")
        self.assertEqual(results[0]["title"], "How to Cancel or Pause a Subscription")

    def test_unrelated_question_scores_below_threshold(self):
        results = self.search("Do you sell gift cards for trips to Mars?")
        confidence = results[0]["score"] if results else 0.0
        self.assertLess(confidence, settings.KB_CONFIDENCE_THRESHOLD)

    def test_synonyms_and_plurals_map_to_the_same_terms(self):
        self.assertEqual(tokenize("Cancelled reservations"), tokenize("cancel reservation"))
        self.assertEqual(tokenize("booking"), tokenize("reserve"))

    def test_knowledge_base_has_ten_articles_beyond_the_original_four(self):
        articles = load_articles()
        self.assertGreaterEqual(len(articles), 14)
        self.assertGreaterEqual(len(articles) - 4, 10)

    def test_articles_cover_several_support_categories(self):
        articles = load_articles()
        tags = " ".join(a["tags"] for a in articles).lower()
        for topic in ["billing", "technical", "account", "reservation", "subscription", "escalation"]:
            self.assertIn(topic, tags)
