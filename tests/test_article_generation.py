from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.article_generation import ArticleGenerationService


def make_body(words_per_paragraph: int = 110, paragraphs: int = 5) -> list[str]:
    return [" ".join(["science"] * words_per_paragraph) for _ in range(paragraphs)]


class FakeArticleLLM:
    is_configured = True
    model = "fake-model"
    base_url = "https://example.test/v1"

    def __init__(self, first_body: list[str] | None = None) -> None:
        self.first_body = first_body
        self.generation_calls = 0
        self.review_calls = 0
        self.generation_prompts = []

    def chat_json(self, messages, *, temperature=0.35, max_tokens=700):
        prompt = json.loads(messages[-1]["content"])
        if prompt["task"].startswith("Review"):
            self.review_calls += 1
            word_count = prompt["computedWordCount"]
            approved = 500 <= word_count <= 800 and prompt["targetReadingLevel"] == "R1"
            return {
                "approved": approved,
                "estimatedLevel": "R1",
                "wordCount": word_count,
                "paragraphCount": prompt["computedParagraphCount"],
                "difficultyReasons": ["fake review"],
                "lengthPass": approved,
                "levelPass": True,
                "topicPass": True,
                "revisionInstructions": "" if approved else "Rewrite to reach the R1 word range.",
            }

        self.generation_calls += 1
        self.generation_prompts.append(prompt)
        body = self.first_body if self.generation_calls == 1 and self.first_body else make_body()
        return {
            "title": "How a School Garden Changes a Class",
            "readingLevel": "R1",
            "matchedVocabularyLevel": "L1",
            "usGradeReference": "Grade 4-5",
            "learnerReference": "B1",
            "topics": ["science", "school"],
            "summary": "A class learns from a small garden project.",
            "wordCount": sum(len(paragraph.split()) for paragraph in body),
            "readingMinutes": 6,
            "difficultyAnalysis": {"estimatedLevel": "R1"},
            "body": body,
        }


class FakeSegmentedArticleLLM:
    is_configured = True
    model = "fake-model"
    base_url = "https://example.test/v1"

    def __init__(self) -> None:
        self.blueprint_calls = 0
        self.section_calls = 0
        self.review_calls = 0
        self.section_prompts = []

    def chat_json(self, messages, *, temperature=0.35, max_tokens=700):
        prompt = json.loads(messages[-1]["content"])
        task = prompt["task"]
        if task.startswith("Review"):
            self.review_calls += 1
            word_count = prompt["computedWordCount"]
            paragraph_count = prompt["computedParagraphCount"]
            approved = 6500 <= word_count <= 9000 and 28 <= paragraph_count <= 45
            return {
                "approved": approved,
                "estimatedLevel": "R8",
                "wordCount": word_count,
                "paragraphCount": paragraph_count,
                "difficultyReasons": ["fake R8 review"],
                "lengthPass": approved,
                "levelPass": True,
                "topicPass": True,
                "revisionInstructions": "" if approved else "Adjust length.",
            }

        if task.startswith("Plan"):
            self.blueprint_calls += 1
            section_count = prompt["targetSpec"]["sectionCount"]
            return {
                "title": "The Quiet Power of Algorithmic Judgment",
                "readingLevel": "R8",
                "matchedVocabularyLevel": "L8",
                "usGradeReference": "Educated Native",
                "learnerReference": "Native+",
                "topics": ["technology", "culture"],
                "summary": "A long essay about technology and judgment.",
                "difficultyAnalysis": {"estimatedLevel": "R8"},
                "sections": [
                    {
                        "heading": f"Section {index + 1}",
                        "purpose": "Advance the central argument.",
                        "keyPoints": ["judgment", "institutions"],
                        "difficultyNotes": "Maintain R8 conceptual density.",
                        "transition": "Move to the next layer.",
                    }
                    for index in range(section_count)
                ],
            }

        raise AssertionError(f"Unexpected JSON task: {task}")

    def chat(self, messages, *, temperature=0.35, max_tokens=700):
        prompt = json.loads(messages[-1]["content"])
        self.section_calls += 1
        self.section_prompts.append(prompt)
        target_words = prompt["targetWordCountForThisSection"]
        target_paragraphs = prompt["targetParagraphCountForThisSection"]
        words_per_paragraph = max(1, (target_words + target_paragraphs - 1) // target_paragraphs)
        return "\n\n".join(
            [
                " ".join(["technology"] * words_per_paragraph)
                for _ in range(target_paragraphs)
            ]
        )


class ArticleGenerationServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.difficulty_path = Path(self.tempdir.name) / "difficulty.md"
        self.difficulty_path.write_text("# fake difficulty spec", encoding="utf-8")

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_generate_reviews_article_before_returning_it(self) -> None:
        llm = FakeArticleLLM()
        service = ArticleGenerationService(llm_client=llm, difficulty_path=self.difficulty_path)

        article = service.generate(level="R1", topic="science")

        self.assertEqual(article.level, "R1")
        self.assertTrue(article.review["approved"])
        self.assertEqual(article.word_count, 550)
        self.assertEqual(llm.generation_calls, 1)
        self.assertEqual(llm.review_calls, 1)
        prompt = llm.generation_prompts[0]
        self.assertEqual(prompt["targetSpec"]["targetWordCount"], 665)
        self.assertEqual(prompt["targetSpec"]["safeMinimumWordCount"], 620)
        self.assertIn("not the lower boundary", " ".join(prompt["hardRules"]))

    def test_rewrites_when_review_rejects_difficulty(self) -> None:
        llm = FakeArticleLLM(first_body=make_body(words_per_paragraph=20, paragraphs=5))
        service = ArticleGenerationService(llm_client=llm, difficulty_path=self.difficulty_path, max_attempts=2)

        article = service.generate(level="R1", topic="school")

        self.assertTrue(article.review["approved"])
        self.assertEqual(article.word_count, 550)
        self.assertEqual(llm.generation_calls, 2)
        self.assertEqual(llm.review_calls, 2)
        self.assertIn("下一版请瞄准约", llm.generation_prompts[1]["rewriteInstruction"])
        self.assertIn("不要为了补字数而降低词汇", llm.generation_prompts[1]["rewriteInstruction"])

    def test_high_difficulty_articles_are_generated_in_segments(self) -> None:
        llm = FakeSegmentedArticleLLM()
        service = ArticleGenerationService(llm_client=llm, difficulty_path=self.difficulty_path)
        progress_events = []

        article = service.generate(level="R8", topic="technology", progress_callback=progress_events.append)

        self.assertEqual(article.level, "R8")
        self.assertTrue(article.review["approved"])
        self.assertGreaterEqual(article.word_count, 6500)
        self.assertLessEqual(article.word_count, 9000)
        self.assertGreaterEqual(len(article.body), 28)
        self.assertLessEqual(len(article.body), 45)
        self.assertEqual(llm.blueprint_calls, 1)
        self.assertEqual(llm.section_calls, 6)
        self.assertEqual(llm.review_calls, 1)
        self.assertTrue(all(prompt["task"].startswith("Generate one section") for prompt in llm.section_prompts))
        stages = [event["stage"] for event in progress_events]
        self.assertIn("planning", stages)
        self.assertIn("section", stages)
        self.assertIn("assembling", stages)
        self.assertIn("reviewing", stages)
        self.assertIn("completed", stages)


if __name__ == "__main__":
    unittest.main()
