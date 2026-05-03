import json
import unittest

from app.placement import ABILITY_LEVEL_SCORES, MAX_PLACEMENT_QUESTIONS, PlacementTestService, load_placement_questions


class FakeLLMClient:
    is_configured = True
    model = "fake-model"
    base_url = "https://example.test/v1"

    def __init__(self) -> None:
        self.calls = 0

    def chat_json(self, messages, *, temperature=0.35, max_tokens=700):
        self.calls += 1
        prompt = json.loads(messages[-1]["content"])
        if prompt["task"] == "生成某个等级的英语阅读词汇测评题库":
            level = prompt["targetAbilityLevel"]
            return {
                "questions": [
                    {
                        "word": f"{level.lower()}-word-{index + 1}",
                        "abilityLevel": level,
                        "difficultyScore": ABILITY_LEVEL_SCORES[level],
                        "difficultyLabel": f"{level}难度",
                        "difficultyReason": "fake difficulty analysis",
                        "answer": f"{level}答案",
                        "options": [f"{level}答案", f"{level}干扰1", f"{level}干扰2", f"{level}干扰3", f"{level}干扰4"],
                    }
                    for index in range(prompt["questionsPerAbilityLevel"])
                ]
            }

        if prompt["task"] == "生成完整的英语阅读词汇测评题库":
            questions = []
            for level_config in prompt["abilityScale"]:
                level = level_config["level"]
                for index in range(prompt["questionsPerAbilityLevel"]):
                    questions.append(
                        {
                            "word": f"{level.lower()}-word-{index + 1}",
                            "abilityLevel": level,
                            "difficultyScore": ABILITY_LEVEL_SCORES[level],
                            "difficultyLabel": f"{level}难度",
                            "difficultyReason": "fake difficulty analysis",
                            "answer": f"{level}答案",
                            "options": [f"{level}答案", f"{level}干扰1", f"{level}干扰2", f"{level}干扰3", f"{level}干扰4"],
                        }
                    )
            return {"questions": questions}

        level = prompt["targetAbilityLevel"]
        return {
            "word": f"{level.lower()}-word-{self.calls}",
            "abilityLevel": level,
            "difficultyScore": ABILITY_LEVEL_SCORES[level],
            "difficultyLabel": f"{level}难度",
            "difficultyReason": "fake difficulty analysis",
            "answer": f"{level}答案",
            "options": [f"{level}答案", f"{level}干扰1", f"{level}干扰2", f"{level}干扰3", f"{level}干扰4"],
        }


class PlacementTestServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.questions = load_placement_questions()
        cls.service = PlacementTestService(cls.questions)

    def test_question_count_does_not_exceed_limit(self) -> None:
        self.assertLessEqual(len(self.questions), MAX_PLACEMENT_QUESTIONS)

    def test_public_questions_do_not_expose_answers(self) -> None:
        payload = self.service.questions()
        self.assertNotIn("answer", payload["items"][0])

    def test_public_options_do_not_keep_every_answer_first(self) -> None:
        payload = self.service.questions()
        positions = [
            public_question["options"].index(question.answer)
            for question, public_question in zip(self.questions, payload["items"])
        ]
        self.assertGreater(len(set(positions)), 1)
        self.assertFalse(all(position == 0 for position in positions))

    def test_all_correct_recommends_c2(self) -> None:
        answers = [{"id": question.id, "selectedOption": question.answer} for question in self.questions]
        result = self.service.score(answers)
        self.assertEqual(result["recommendedLevel"], "C2")
        self.assertEqual(result["correct"], len(self.questions))

    def test_basic_correct_answers_recommend_a1(self) -> None:
        answers = [{"id": question.id, "selectedOption": question.answer} for question in self.questions[:2]]
        result = self.service.score(answers)
        self.assertEqual(result["recommendedLevel"], "A1")

    def test_adaptive_session_starts_at_beginner_and_moves_harder_after_correct_answer(self) -> None:
        service = PlacementTestService(self.questions, llm_client=FakeLLMClient(), max_adaptive_questions=4)
        payload = service.start_session()

        self.assertEqual(payload["question"]["word"], "l1-word-1")
        self.assertEqual(payload["bankQuestionCount"], 120)
        next_payload = service.answer(
            session_id=payload["sessionId"],
            question_id=payload["question"]["id"],
            selected_option="L1答案",
        )

        self.assertFalse(next_payload["done"])
        self.assertEqual(next_payload["question"]["word"], "l2-word-1")

    def test_adaptive_all_correct_reaches_college_reading_level(self) -> None:
        service = PlacementTestService(self.questions, llm_client=FakeLLMClient(), max_adaptive_questions=12)
        payload = service.start_session()

        result = None
        for _ in range(12):
            word = payload["question"]["word"]
            level = word.split("-", 1)[0].upper()
            payload = service.answer(
                session_id=payload["sessionId"],
                question_id=payload["question"]["id"],
                selected_option=f"{level}答案",
            )
            if payload["done"]:
                result = payload["result"]
                break

        self.assertIsNotNone(result)
        self.assertEqual(result["recommendedLevel"], "C2")
        self.assertEqual(result["abilityLevel"], "L12")
        self.assertEqual(result["abilityLevelLabel"], "L12 · 美国大学成熟阅读")

    def test_adaptive_missed_challenge_recommends_confirmed_level(self) -> None:
        service = PlacementTestService(self.questions, llm_client=FakeLLMClient(), max_adaptive_questions=4)
        payload = service.start_session()

        for selected_option in ["L1答案", "L2答案", "L3答案", "错误"]:
            payload = service.answer(
                session_id=payload["sessionId"],
                question_id=payload["question"]["id"],
                selected_option=selected_option,
            )

        self.assertTrue(payload["done"])
        self.assertEqual(payload["result"]["recommendedLevel"], "B1")
        self.assertEqual(payload["result"]["abilityLevel"], "L3")


if __name__ == "__main__":
    unittest.main()
