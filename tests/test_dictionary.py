import unittest

from app.dictionary import DictionaryLookupService


class DictionaryLookupServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = DictionaryLookupService(base_url="https://example.test")

    def test_normalize_payload_keeps_learning_fields(self) -> None:
        payload = {
            "word": "apple",
            "entries": [
                {
                    "partOfSpeech": "noun",
                    "pronunciations": [{"type": "ipa", "text": "/ˈæp.əl/", "tags": ["UK"]}],
                    "senses": [
                        {
                            "definition": "A common, round fruit.",
                            "examples": ["She ate an apple."],
                            "synonyms": ["fruit"],
                            "antonyms": [],
                            "translations": [
                                {"language": {"code": "zh", "name": "Chinese"}, "word": "苹果"},
                                {"language": {"code": "fr", "name": "French"}, "word": "pomme"},
                            ],
                        }
                    ],
                    "synonyms": ["fruit"],
                    "antonyms": [],
                }
            ],
            "source": {
                "url": "https://en.wiktionary.org/wiki/apple",
                "license": {"name": "CC BY-SA 4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/"},
            },
        }

        result = self.service.normalize_payload(payload)

        self.assertTrue(result["found"])
        self.assertEqual(result["word"], "apple")
        self.assertEqual(result["phonetic"], "/ˈæp.əl/")
        self.assertEqual(result["translations"], ["苹果"])
        self.assertEqual(result["meanings"][0]["partOfSpeech"], "noun")
        self.assertEqual(result["meanings"][0]["definitions"][0]["examples"], ["She ate an apple."])
        self.assertEqual(result["source"]["name"], "FreeDictionaryAPI.com")

    def test_normalize_payload_returns_not_found_without_entries(self) -> None:
        result = self.service.normalize_payload({"word": "missing", "entries": []})

        self.assertFalse(result["found"])
        self.assertEqual(result["word"], "missing")


if __name__ == "__main__":
    unittest.main()
