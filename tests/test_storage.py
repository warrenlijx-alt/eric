import tempfile
import unittest
from pathlib import Path

from app.storage import LearningStorage


class LearningStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.storage = LearningStorage(Path(self.tempdir.name) / "test.sqlite3")

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_save_lookup_updates_vocabulary(self) -> None:
        self.storage.save_lookup(
            {
                "found": True,
                "word": "apple",
                "phonetic": "/apple/",
                "translations": ["苹果"],
                "meanings": [
                    {
                        "partOfSpeech": "noun",
                        "definitions": [{"definition": "A round fruit.", "examples": []}],
                    }
                ],
            }
        )
        self.storage.save_lookup(
            {
                "found": True,
                "word": "apple",
                "phonetic": "/apple/",
                "translations": ["苹果"],
                "meanings": [
                    {
                        "partOfSpeech": "noun",
                        "definitions": [{"definition": "A round fruit.", "examples": []}],
                    }
                ],
            }
        )

        vocabulary = self.storage.list_vocabulary()

        self.assertEqual(len(vocabulary), 1)
        self.assertEqual(vocabulary[0]["word"], "apple")
        self.assertEqual(vocabulary[0]["queryCount"], 2)
        self.assertEqual(vocabulary[0]["translations"], ["苹果"])

    def test_save_reading_history_updates_read_count(self) -> None:
        article = {
            "id": "train-trip",
            "title": "A Weekend Trip by Train",
            "level": "A2",
            "levelLabel": "A2 · 基础",
            "topicLabels": ["旅行出行"],
            "readingMinutes": 3,
        }

        self.storage.save_reading_history(article)
        self.storage.save_reading_history(article)
        history = self.storage.list_reading_history()

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["articleId"], "train-trip")
        self.assertEqual(history[0]["readCount"], 2)

    def test_reading_overview_groups_history_favorites_and_read_later(self) -> None:
        favorite_article = {
            "id": "tea-time",
            "title": "Why People Keep a Tea Time",
            "level": "B1",
            "levelLabel": "B1 · 进阶",
            "topicLabels": ["文化观察"],
            "readingMinutes": 4,
        }
        read_later_article = {
            "id": "watch-data",
            "title": "When Smart Watches Give Too Much Data",
            "level": "B2",
            "levelLabel": "B2 · 独立阅读",
            "topicLabels": ["科技工具"],
            "readingMinutes": 5,
        }

        self.storage.save_reading_status(favorite_article, favorite=True)
        self.storage.save_reading_status(read_later_article, read_later=True)
        self.storage.save_reading_history(favorite_article)
        overview = self.storage.reading_overview()

        self.assertEqual(overview["history"][0]["articleId"], "tea-time")
        self.assertEqual(overview["favorites"][0]["articleId"], "tea-time")
        self.assertEqual(overview["readLater"][0]["articleId"], "watch-data")

    def test_analysis_and_exercise_are_generated_from_vocabulary(self) -> None:
        self.storage.save_lookup(
            {
                "found": True,
                "word": "improve",
                "phonetic": "",
                "translations": ["改善"],
                "meanings": [
                    {
                        "partOfSpeech": "verb",
                        "definitions": [{"definition": "To make something better.", "examples": []}],
                    }
                ],
            }
        )

        analysis = self.storage.vocabulary_analysis()
        exercise = self.storage.vocabulary_exercise()

        self.assertEqual(analysis[0]["word"], "improve")
        self.assertEqual(analysis[0]["wordType"], "verb")
        self.assertEqual(exercise[0]["word"], "improve")
        self.assertIn("To make something better.", exercise[0]["options"])


if __name__ == "__main__":
    unittest.main()
