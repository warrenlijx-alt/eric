import unittest

from app.recommendation import RecommendationService, load_articles


class RecommendationServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.service = RecommendationService(load_articles())

    def test_topic_and_level_match_rank_first(self) -> None:
        recommendations = self.service.recommend(level="A2", topic="travel", limit=3)
        self.assertEqual(recommendations[0]["id"], "train-trip")

    def test_one_level_above_can_still_surface_for_topic_fit(self) -> None:
        recommendations = self.service.recommend(level="A2", topic="technology", limit=3)
        ids = [item["id"] for item in recommendations]
        self.assertIn("study-note-app", ids)

    def test_get_article_by_id(self) -> None:
        article = self.service.get_article("tea-time")
        self.assertIsNotNone(article)
        self.assertEqual(article.title, "Why People Keep a Tea Time")

    def test_c2_recommendation_uses_c2_article(self) -> None:
        recommendations = self.service.recommend(level="C2", topic="technology", limit=1)
        self.assertEqual(recommendations[0]["id"], "attention-economy")


if __name__ == "__main__":
    unittest.main()
