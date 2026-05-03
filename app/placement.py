from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any
import uuid

try:
    from .llm import ClawkeyClient, LLMClientError
    from .recommendation import LEVEL_LABELS, LEVELS, READING_LEVEL_LABELS
except ImportError:
    from llm import ClawkeyClient, LLMClientError
    from recommendation import LEVEL_LABELS, LEVELS, READING_LEVEL_LABELS


MAX_PLACEMENT_QUESTIONS = 20
MAX_ADAPTIVE_PLACEMENT_QUESTIONS = 12
PREGENERATED_QUESTIONS_PER_LEVEL = 10
DEFAULT_PLACEMENT_BANK_WORKERS = 4
DEFAULT_PLACEMENT_LEVEL_BANK_MAX_TOKENS = 2400
PLACEMENT_SESSION_TTL_SECONDS = 30 * 60
LEVEL_POINTS = {level: index + 1 for index, level in enumerate(LEVELS)}
LEVEL_INDEX = {level: index for index, level in enumerate(LEVELS)}

ABILITY_LEVELS = ["L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8", "L9", "L10", "L11", "L12"]
ABILITY_LEVEL_LABELS = {
    "L1": "L1 · 美国小学4年级阅读",
    "L2": "L2 · 美国小学5年级阅读",
    "L3": "L3 · 美国6年级阅读",
    "L4": "L4 · 美国7年级阅读",
    "L5": "L5 · 美国8年级阅读",
    "L6": "L6 · 美国9年级阅读",
    "L7": "L7 · 美国10年级阅读",
    "L8": "L8 · 美国11年级阅读",
    "L9": "L9 · 美国12年级阅读",
    "L10": "L10 · 美国大学入门阅读",
    "L11": "L11 · 美国大学通识阅读",
    "L12": "L12 · 美国大学成熟阅读",
}
ABILITY_LEVEL_DESCRIPTIONS = {
    "L1": "美国小学4年级常见叙事和科普文本词汇，避免 apple/water 级别零基础词。",
    "L2": "美国小学5年级阅读词汇，包含更稳定的学科词和抽象动词。",
    "L3": "美国6年级阅读词汇，进入初中信息文本、校园小说和基础论述。",
    "L4": "美国7年级阅读词汇，常见说明文、历史/科学短文和更复杂词根词。",
    "L5": "美国8年级阅读词汇，能处理中学非虚构文本和较多抽象名词。",
    "L6": "美国9年级阅读词汇，适合高中入门文学、新闻和议论文。",
    "L7": "美国10年级阅读词汇，包含正式论述、文学分析和跨学科学术词。",
    "L8": "美国11年级阅读词汇，接近 SAT/ACT 阅读常见高阶学术表达。",
    "L9": "美国12年级阅读词汇，能处理高中高级课程、社论和经典文本。",
    "L10": "美国大学入门通识阅读词汇，适合 freshman composition 和普通教材。",
    "L11": "美国大学通识课程阅读词汇，覆盖社会科学、人文和自然科学论述。",
    "L12": "美国大学成熟阅读词汇，正常本科生可在高质量长文、论文和评论中遇到；避免研究生专业术语和冷僻古词。",
}
ABILITY_LEVEL_SCORES = {
    "L1": 8,
    "L2": 16,
    "L3": 24,
    "L4": 32,
    "L5": 40,
    "L6": 48,
    "L7": 56,
    "L8": 64,
    "L9": 72,
    "L10": 80,
    "L11": 88,
    "L12": 96,
}
ABILITY_SCORE_BOUNDS = [
    (12, "L1"),
    (20, "L2"),
    (28, "L3"),
    (36, "L4"),
    (44, "L5"),
    (52, "L6"),
    (60, "L7"),
    (68, "L8"),
    (76, "L9"),
    (84, "L10"),
    (92, "L11"),
    (100, "L12"),
]
ABILITY_TO_READING_LEVEL = {
    "L1": "A2",
    "L2": "B1",
    "L3": "B1",
    "L4": "B2",
    "L5": "B2",
    "L6": "C1",
    "L7": "C1",
    "L8": "C2",
    "L9": "C2",
    "L10": "C2",
    "L11": "C2",
    "L12": "C2",
}
ABILITY_TO_GENERATED_READING_LEVEL = {
    "L1": "R1",
    "L2": "R1",
    "L3": "R2",
    "L4": "R2",
    "L5": "R3",
    "L6": "R3",
    "L7": "R4",
    "L8": "R4",
    "L9": "R5",
    "L10": "R6",
    "L11": "R7",
    "L12": "R8",
}
CEFR_TO_GENERATED_READING_LEVEL = {
    "A1": "R1",
    "A2": "R1",
    "B1": "R2",
    "B2": "R3",
    "C1": "R4",
    "C2": "R6",
}
READING_TO_ABILITY_LEVEL = {
    "A1": "L1",
    "A2": "L1",
    "B1": "L3",
    "B2": "L5",
    "C1": "L7",
    "C2": "L10",
}
ABILITY_LEVEL_INDEX = {level: index for index, level in enumerate(ABILITY_LEVELS)}


def _stable_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _stable_index(value: str, size: int) -> int:
    digest = hashlib.sha256(value.encode("utf-8")).digest()
    return digest[0] % size


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class PlacementQuestion:
    id: str
    word: str
    level: str
    answer: str
    options: list[str]
    difficulty_score: int | None = None
    difficulty_label: str = ""
    difficulty_reason: str = ""

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "word": self.word,
            "options": self._display_options(),
        }

    def _display_options(self) -> list[str]:
        if self.answer not in self.options:
            return list(self.options)

        answer_position = _stable_index(self.id, len(self.options))
        distractors = [option for option in self.options if option != self.answer]
        distractors.sort(key=lambda option: _stable_digest(f"{self.id}:{option}"))

        display_options = list(distractors)
        display_options.insert(answer_position, self.answer)
        return display_options


@dataclass(frozen=True)
class PlacementAnswerRecord:
    id: str
    word: str
    level: str
    answer: str
    selected_option: str
    correct: bool
    difficulty_score: int
    difficulty_label: str
    difficulty_reason: str


@dataclass
class PlacementSession:
    id: str
    current_question: PlacementQuestion
    question_bank: dict[str, list[PlacementQuestion]]
    history: list[PlacementAnswerRecord]
    target_level_index: int
    created_at: float
    updated_at: float


def _default_questions_path() -> Path:
    return Path(__file__).resolve().parent / "data" / "placement_words.json"


def load_placement_questions(path: Path | None = None) -> list[PlacementQuestion]:
    raw_questions = json.loads((path or _default_questions_path()).read_text(encoding="utf-8"))
    questions = [PlacementQuestion(**raw_question) for raw_question in raw_questions]
    if len(questions) > MAX_PLACEMENT_QUESTIONS:
        raise ValueError("Placement test cannot contain more than 20 questions.")
    return questions


class PlacementTestService:
    def __init__(
        self,
        questions: list[PlacementQuestion],
        llm_client: ClawkeyClient | None = None,
        max_adaptive_questions: int = MAX_ADAPTIVE_PLACEMENT_QUESTIONS,
    ) -> None:
        self._questions = questions
        self._question_by_id = {question.id: question for question in questions}
        self._sessions: dict[str, PlacementSession] = {}
        placement_timeout = float(os.environ.get("PLACEMENT_TEST_TIMEOUT", "90"))
        self._llm_client = llm_client or ClawkeyClient(timeout=placement_timeout)
        self._max_adaptive_questions = max(4, min(max_adaptive_questions, MAX_PLACEMENT_QUESTIONS))

    def provider_metadata(self) -> dict[str, Any]:
        api_key_ready = self._llm_client.is_configured
        return {
            "mode": "clawkey-llm" if api_key_ready else "local-adaptive",
            "apiKeyReady": api_key_ready,
            "model": self._llm_client.model,
            "baseUrl": self._llm_client.base_url,
            "message": (
                f"Clawkey API key 已配置，开始测试时会由 {self._llm_client.model} 一次性准备全部等级词库。"
                if api_key_ready
                else "未配置 Clawkey API key，当前使用本地题库提前准备自适应测试词库。"
            ),
        }

    def questions(self) -> dict[str, Any]:
        return {
            "total": len(self._questions),
            "adaptiveTotal": self._max_adaptive_questions,
            "adaptive": True,
            "questionsPerLevel": PREGENERATED_QUESTIONS_PER_LEVEL,
            "abilityLevels": [
                {
                    "value": level,
                    "label": ABILITY_LEVEL_LABELS[level],
                    "description": ABILITY_LEVEL_DESCRIPTIONS[level],
                }
                for level in ABILITY_LEVELS
            ],
            "items": [question.to_public() for question in self._questions],
        }

    def start_session(self) -> dict[str, Any]:
        self._cleanup_sessions()

        session_id = uuid.uuid4().hex
        now = time.time()
        question_bank = self._prepare_question_bank(session_id=session_id)
        question = self._select_question_from_bank(
            session_id=session_id,
            question_bank=question_bank,
            history=[],
            target_level_index=0,
            position=1,
        )
        session = PlacementSession(
            id=session_id,
            current_question=question,
            question_bank=question_bank,
            history=[],
            target_level_index=0,
            created_at=now,
            updated_at=now,
        )
        self._sessions[session_id] = session
        return self._session_payload(session)

    def answer(self, session_id: str, question_id: str, selected_option: str) -> dict[str, Any]:
        self._cleanup_sessions()
        session = self._sessions.get(str(session_id or ""))
        if not session:
            raise ValueError("Placement session was not found.")

        question = session.current_question
        if str(question_id or "") != question.id:
            raise ValueError("Answer does not match the active question.")

        selected_option = str(selected_option or "").strip()
        correct = selected_option == question.answer
        session.history.append(
            PlacementAnswerRecord(
                id=question.id,
                word=question.word,
                level=question.level,
                answer=question.answer,
                selected_option=selected_option,
                correct=correct,
                difficulty_score=question.difficulty_score or ABILITY_LEVEL_SCORES.get(question.level, 8),
                difficulty_label=question.difficulty_label or ABILITY_LEVEL_LABELS.get(question.level, question.level),
                difficulty_reason=question.difficulty_reason,
            )
        )
        session.updated_at = time.time()

        if len(session.history) >= self._max_adaptive_questions:
            result = self._score_records(session.history)
            del self._sessions[session.id]
            return {
                "done": True,
                "correct": correct,
                "result": result,
            }

        current_level_index = ABILITY_LEVEL_INDEX.get(question.level, session.target_level_index)
        session.target_level_index = self._next_target_level_index(current_level_index, correct)
        session.current_question = self._select_question_from_bank(
            session_id=session.id,
            question_bank=session.question_bank,
            history=session.history,
            target_level_index=session.target_level_index,
            position=len(session.history) + 1,
        )
        session.updated_at = time.time()

        return {
            "done": False,
            "correct": correct,
            **self._session_payload(session),
        }

    def score(self, answers: list[dict[str, str]]) -> dict[str, Any]:
        selected_by_id = {
            str(answer.get("id")): str(answer.get("selectedOption"))
            for answer in answers
            if answer.get("id") is not None
        }

        correct_questions = [
            question
            for question in self._questions
            if selected_by_id.get(question.id) == question.answer
        ]

        total = len(self._questions)
        correct = len(correct_questions)
        weighted_score = sum(LEVEL_POINTS[question.level] for question in correct_questions)
        recommended_level = self._recommend_level(correct=correct, weighted_score=weighted_score)
        generated_reading_level = CEFR_TO_GENERATED_READING_LEVEL[recommended_level]

        return {
            "total": total,
            "correct": correct,
            "accuracy": round(correct / total, 2) if total else 0,
            "weightedScore": weighted_score,
            "recommendedLevel": recommended_level,
            "recommendedLevelLabel": LEVEL_LABELS[recommended_level],
            "recommendedReadingLevel": generated_reading_level,
            "recommendedReadingLevelLabel": READING_LEVEL_LABELS[generated_reading_level],
            "breakdown": self._build_breakdown(correct_questions),
            "message": self._build_message(recommended_level, correct, total),
        }

    def _session_payload(self, session: PlacementSession) -> dict[str, Any]:
        return {
            "sessionId": session.id,
            "current": len(session.history) + 1,
            "total": self._max_adaptive_questions,
            "mode": self.provider_metadata()["mode"],
            "bankReady": True,
            "questionsPerLevel": PREGENERATED_QUESTIONS_PER_LEVEL,
            "bankQuestionCount": sum(len(questions) for questions in session.question_bank.values()),
            "question": session.current_question.to_public(),
        }

    def _next_target_level_index(self, current_level_index: int, correct: bool) -> int:
        if correct:
            return min(current_level_index + 1, len(ABILITY_LEVELS) - 1)
        return max(current_level_index - 1, 0)

    def _prepare_question_bank(self, session_id: str) -> dict[str, list[PlacementQuestion]]:
        if self._llm_client.is_configured:
            try:
                return self._generate_llm_question_bank(session_id=session_id)
            except (LLMClientError, ValueError):
                pass

        return self._generate_local_question_bank(session_id=session_id)

    def _generate_llm_question_bank(self, session_id: str) -> dict[str, list[PlacementQuestion]]:
        raw_questions: list[dict[str, Any]] = []
        configured_workers = _env_int("PLACEMENT_BANK_WORKERS", DEFAULT_PLACEMENT_BANK_WORKERS)
        max_workers = max(1, min(configured_workers, len(ABILITY_LEVELS)))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_by_level = {
                executor.submit(self._generate_llm_level_questions, level): level
                for level in ABILITY_LEVELS
            }
            for future in as_completed(future_by_level):
                try:
                    raw_questions.extend(future.result())
                except (LLMClientError, ValueError):
                    continue

        return self._normalize_llm_question_bank(
            payload={"questions": raw_questions},
            session_id=session_id,
        )

    def _generate_llm_level_questions(self, level: str) -> list[dict[str, Any]]:
        system_prompt = (
            "你是一个严谨的美国英语阅读词汇测评题库生成器。"
            "只返回一个 JSON 对象，不要 Markdown，不要解释。"
            "JSON 字段必须包含 questions。questions 必须是数组。"
            "每道题字段必须是 word, abilityLevel, difficultyScore, difficultyLabel, difficultyReason, answer, options。"
            "options 必须是 5 个互不重复的中文释义，并且包含 answer。"
        )
        user_prompt = json.dumps(
            {
                "task": "生成某个等级的英语阅读词汇测评题库",
                "targetAbilityLevel": level,
                "targetAbilityLabel": ABILITY_LEVEL_LABELS[level],
                "targetTypicalDifficultyScore": ABILITY_LEVEL_SCORES[level],
                "targetDescription": ABILITY_LEVEL_DESCRIPTIONS[level],
                "questionsPerAbilityLevel": PREGENERATED_QUESTIONS_PER_LEVEL,
                "rules": [
                    f"只为 {level} 生成 {PREGENERATED_QUESTIONS_PER_LEVEL} 道题。",
                    f"每道题 abilityLevel 必须是 {level}。",
                    "每个 word 必须是英文单词或常见短语，本等级内不要重复 word。",
                    "answer 使用简洁中文释义。",
                    "干扰项要和答案词性接近，不能用明显荒唐的选项。",
                    "请以美国本土学生年级阅读能力估计 difficultyScore，不要用 ESL 初学者词表作为起点。",
                    "L1/L2 也不要出 apple、water、family、school 这类过低词；应是美国小学高年级阅读中有区分度的词。",
                    "L10-L12 应是普通美国大学生会在通识课教材、长篇评论、社会科学/人文/自然科学入门论文中遇到的词。",
                    "L10-L12 不要使用研究生专业术语、医学/法律极专业术语、冷僻古词、专有名词或拼写变体。",
                    "返回格式必须是 {\"questions\": [...]}，不要按等级嵌套。",
                ],
                "jsonExampleItem": {
                    "word": "contingent",
                    "abilityLevel": "L12",
                    "difficultyScore": 96,
                    "difficultyLabel": "美国大学成熟阅读",
                    "difficultyReason": "大学通识阅读和学术论述中常见，含义依赖条件关系，非中学基础词。",
                    "answer": "取决于特定条件的",
                    "options": ["取决于特定条件的", "完全无关的", "过于仓促的", "容易腐烂的", "公开可见的"],
                },
            },
            ensure_ascii=False,
        )
        payload = self._llm_client.chat_json(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.28,
            max_tokens=_env_int("PLACEMENT_LEVEL_BANK_MAX_TOKENS", DEFAULT_PLACEMENT_LEVEL_BANK_MAX_TOKENS),
        )
        raw_questions = payload.get("questions") or []
        if not isinstance(raw_questions, list):
            raise ValueError("LLM level bank did not contain questions.")

        normalized = []
        for raw_question in raw_questions[:PREGENERATED_QUESTIONS_PER_LEVEL]:
            if not isinstance(raw_question, dict):
                continue
            raw_question = dict(raw_question)
            raw_question["abilityLevel"] = raw_question.get("abilityLevel") or level
            normalized.append(raw_question)
        return normalized

    def _normalize_llm_question_bank(self, payload: dict[str, Any], session_id: str) -> dict[str, list[PlacementQuestion]]:
        raw_questions = payload.get("questions") or []
        if not isinstance(raw_questions, list):
            raw_questions = []

        bank: dict[str, list[PlacementQuestion]] = {level: [] for level in ABILITY_LEVELS}
        used_words: set[str] = set()

        for raw_question in raw_questions:
            if not isinstance(raw_question, dict):
                continue

            level = str(raw_question.get("abilityLevel") or raw_question.get("level") or "").strip().upper()
            if level not in bank or len(bank[level]) >= PREGENERATED_QUESTIONS_PER_LEVEL:
                continue

            question = self._normalize_bank_question(
                payload=raw_question,
                session_id=session_id,
                level=level,
                index=len(bank[level]) + 1,
                used_words=used_words,
            )
            if not question:
                continue

            bank[level].append(question)
            used_words.add(question.word.lower())

        fallback_bank = self._generate_local_question_bank(session_id=session_id)
        for level in ABILITY_LEVELS:
            while len(bank[level]) < PREGENERATED_QUESTIONS_PER_LEVEL:
                fallback_index = len(bank[level]) % len(fallback_bank[level])
                fallback_question = fallback_bank[level][fallback_index]
                fallback_seed = f"{fallback_question.word}:{len(bank[level])}"
                bank[level].append(
                    PlacementQuestion(
                        id=f"bank-{session_id[:8]}-{level.lower()}-{len(bank[level]) + 1}-{_stable_digest(fallback_seed)[:8]}",
                        word=fallback_question.word,
                        level=level,
                        answer=fallback_question.answer,
                        options=list(fallback_question.options),
                        difficulty_score=ABILITY_LEVEL_SCORES[level],
                        difficulty_label=ABILITY_LEVEL_LABELS[level],
                        difficulty_reason=ABILITY_LEVEL_DESCRIPTIONS[level],
                    )
                )

        return bank

    def _normalize_bank_question(
        self,
        *,
        payload: dict[str, Any],
        session_id: str,
        level: str,
        index: int,
        used_words: set[str],
    ) -> PlacementQuestion | None:
        word = self._clean_text(payload.get("word"), max_length=48)
        answer = self._clean_text(payload.get("answer"), max_length=32)
        if not word or not answer or word.lower() in used_words:
            return None

        difficulty_score = self._normalize_difficulty_score(payload.get("difficultyScore"), level)
        score_level = self._ability_level_from_score(difficulty_score)
        if abs(ABILITY_LEVEL_INDEX[score_level] - ABILITY_LEVEL_INDEX[level]) > 1:
            difficulty_score = ABILITY_LEVEL_SCORES[level]

        difficulty_label = self._clean_text(
            payload.get("difficultyLabel") or ABILITY_LEVEL_LABELS[level].split(" · ", 1)[-1],
            max_length=32,
        )
        difficulty_reason = self._clean_text(payload.get("difficultyReason"), max_length=120)

        raw_options = payload.get("options") or []
        options = self._unique_options(raw_options if isinstance(raw_options, list) else [])
        if answer not in options:
            options.insert(0, answer)

        while len(options) < 5:
            filler = self._fallback_option(answer, options)
            if filler not in options:
                options.append(filler)

        return PlacementQuestion(
            id=f"bank-{session_id[:8]}-{level.lower()}-{index}-{_stable_digest(word)[:8]}",
            word=word,
            level=level,
            answer=answer,
            options=options[:5],
            difficulty_score=difficulty_score,
            difficulty_label=difficulty_label,
            difficulty_reason=difficulty_reason,
        )

    def _generate_local_question_bank(self, session_id: str) -> dict[str, list[PlacementQuestion]]:
        bank: dict[str, list[PlacementQuestion]] = {level: [] for level in ABILITY_LEVELS}

        for level in ABILITY_LEVELS:
            reading_level = ABILITY_TO_READING_LEVEL[level]
            candidates = [question for question in self._questions if question.level == reading_level]
            if not candidates:
                target_index = LEVEL_INDEX[reading_level]
                candidates = [
                    question
                    for question in self._questions
                    if abs(LEVEL_INDEX[question.level] - target_index) <= 1
                ]
            candidates = candidates or self._questions
            ordered_candidates = sorted(
                candidates,
                key=lambda question: _stable_digest(f"{session_id}:{level}:{question.id}"),
            )

            while len(bank[level]) < PREGENERATED_QUESTIONS_PER_LEVEL:
                source = ordered_candidates[len(bank[level]) % len(ordered_candidates)]
                bank[level].append(
                    PlacementQuestion(
                        id=f"local-bank-{session_id[:8]}-{level.lower()}-{len(bank[level]) + 1}-{source.id}",
                        word=source.word,
                        level=level,
                        answer=source.answer,
                        options=list(source.options),
                        difficulty_score=ABILITY_LEVEL_SCORES[level],
                        difficulty_label=ABILITY_LEVEL_LABELS[level],
                        difficulty_reason=ABILITY_LEVEL_DESCRIPTIONS[level],
                    )
                )

        return bank

    def _select_question_from_bank(
        self,
        *,
        session_id: str,
        question_bank: dict[str, list[PlacementQuestion]],
        history: list[PlacementAnswerRecord],
        target_level_index: int,
        position: int,
    ) -> PlacementQuestion:
        target_level = ABILITY_LEVELS[target_level_index]
        used_question_ids = {record.id for record in history}
        used_words = {record.word.lower() for record in history}
        candidates = [
            question
            for question in question_bank.get(target_level, [])
            if question.id not in used_question_ids and question.word.lower() not in used_words
        ]
        if not candidates:
            candidates = [
                question
                for questions in question_bank.values()
                for question in questions
                if question.id not in used_question_ids and question.word.lower() not in used_words
            ]
        if not candidates:
            candidates = [question for questions in question_bank.values() for question in questions]
        if not candidates:
            return self._generate_local_question(
                session_id=session_id,
                history=history,
                target_level=target_level,
                position=position,
            )

        return candidates[0]

    def _generate_question(
        self,
        *,
        session_id: str,
        history: list[PlacementAnswerRecord],
        target_level_index: int,
        position: int,
    ) -> PlacementQuestion:
        target_level = ABILITY_LEVELS[target_level_index]
        if self._llm_client.is_configured:
            try:
                return self._generate_llm_question(
                    session_id=session_id,
                    history=history,
                    target_level=target_level,
                    position=position,
                )
            except (LLMClientError, ValueError):
                pass

        return self._generate_local_question(
            session_id=session_id,
            history=history,
            target_level=target_level,
            position=position,
        )

    def _generate_llm_question(
        self,
        *,
        session_id: str,
        history: list[PlacementAnswerRecord],
        target_level: str,
        position: int,
    ) -> PlacementQuestion:
        history_payload = [
            {
                "word": record.word,
                "abilityLevel": record.level,
                "difficultyScore": record.difficulty_score,
                "difficultyLabel": record.difficulty_label,
                "selectedOption": record.selected_option,
                "correct": record.correct,
            }
            for record in history
        ]
        system_prompt = (
            "你是一个严谨的美国英语阅读词汇测评器，量尺下限是美国小学4年级阅读水平，上限是美国普通大学生成熟阅读水平。"
            "只返回一个 JSON 对象，不要 Markdown，不要解释。"
            "字段必须是 word, abilityLevel, difficultyScore, difficultyLabel, difficultyReason, answer, options。"
            "abilityLevel 必须是 L1 到 L12 之一；difficultyScore 必须是 1 到 100 的整数。"
            "options 必须是 5 个互不重复的中文释义，并且包含 answer。"
            "干扰项要和答案词性接近，不能用明显荒唐的选项。"
            "请以美国本土学生年级阅读能力估计难度，不要用 ESL 初学者词表作为起点。"
        )
        user_prompt = json.dumps(
            {
                "task": "生成下一道英语单词中文释义选择题",
                "targetAbilityLevel": target_level,
                "position": position,
                "total": self._max_adaptive_questions,
                "abilityScale": [
                    {
                        "level": level,
                        "label": ABILITY_LEVEL_LABELS[level],
                        "typicalDifficultyScore": ABILITY_LEVEL_SCORES[level],
                        "description": ABILITY_LEVEL_DESCRIPTIONS[level],
                    }
                    for level in ABILITY_LEVELS
                ],
                "rules": [
                    "第一题从 L1 美国小学4年级阅读水平开始；答对后逐步增加难度，现在请贴近 targetAbilityLevel。",
                    "你必须根据美国学生阅读年级、词频、语域、抽象度、学科通用性和上下文依赖度自动分析 difficultyScore。",
                    "L1/L2 也不要出 apple、water、family、school 这类过低词；应是美国小学高年级阅读中有区分度的词。",
                    "L10-L12 应是普通美国大学生会在通识课教材、长篇评论、社会科学/人文/自然科学入门论文中遇到的词。",
                    "L10-L12 不要使用研究生专业术语、医学/法律极专业术语、冷僻古词、专有名词或拼写变体。",
                    "不要重复 history 中出现过的 word。",
                    "word 使用英文单词或常见短语，answer 使用简洁中文释义。",
                ],
                "history": history_payload,
                "jsonExample": {
                    "word": "contingent",
                    "abilityLevel": "L12",
                    "difficultyScore": 96,
                    "difficultyLabel": "美国大学成熟阅读",
                    "difficultyReason": "大学通识阅读和学术论述中常见，含义依赖条件关系，非中学基础词。",
                    "answer": "取决于特定条件的",
                    "options": ["取决于特定条件的", "完全无关的", "过于仓促的", "容易腐烂的", "公开可见的"],
                },
            },
            ensure_ascii=False,
        )
        payload = self._llm_client.chat_json(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.28,
            max_tokens=600,
        )
        return self._normalize_llm_question(
            payload=payload,
            session_id=session_id,
            history=history,
            target_level=target_level,
            position=position,
        )

    def _normalize_llm_question(
        self,
        *,
        payload: dict[str, Any],
        session_id: str,
        history: list[PlacementAnswerRecord],
        target_level: str,
        position: int,
    ) -> PlacementQuestion:
        word = self._clean_text(payload.get("word"), max_length=48)
        answer = self._clean_text(payload.get("answer"), max_length=32)
        level = str(payload.get("abilityLevel") or payload.get("level") or target_level).strip().upper()
        if level not in ABILITY_LEVEL_INDEX:
            level = target_level
        difficulty_score = self._normalize_difficulty_score(payload.get("difficultyScore"), level)
        score_level = self._ability_level_from_score(difficulty_score)
        if abs(ABILITY_LEVEL_INDEX[score_level] - ABILITY_LEVEL_INDEX[level]) > 1:
            level = score_level
        difficulty_label = self._clean_text(
            payload.get("difficultyLabel") or ABILITY_LEVEL_LABELS[level].split(" · ", 1)[-1],
            max_length=32,
        )
        difficulty_reason = self._clean_text(payload.get("difficultyReason"), max_length=120)

        used_words = {record.word.lower() for record in history}
        if not word or not answer or word.lower() in used_words:
            raise ValueError("LLM question did not contain a usable new word.")

        raw_options = payload.get("options") or []
        options = self._unique_options(raw_options if isinstance(raw_options, list) else [])
        if answer not in options:
            options.insert(0, answer)

        while len(options) < 5:
            filler = self._fallback_option(answer, options)
            if filler not in options:
                options.append(filler)

        question_id = f"llm-{session_id[:8]}-{position}-{_stable_digest(word)[:8]}"
        return PlacementQuestion(
            id=question_id,
            word=word,
            level=level,
            answer=answer,
            options=options[:5],
            difficulty_score=difficulty_score,
            difficulty_label=difficulty_label,
            difficulty_reason=difficulty_reason,
        )

    def _generate_local_question(
        self,
        *,
        session_id: str,
        history: list[PlacementAnswerRecord],
        target_level: str,
        position: int,
    ) -> PlacementQuestion:
        used_words = {record.word.lower() for record in history}
        reading_level = ABILITY_TO_READING_LEVEL[target_level]
        candidates = [question for question in self._questions if question.level == reading_level and question.word.lower() not in used_words]
        if not candidates:
            target_index = LEVEL_INDEX[reading_level]
            candidates = [
                question
                for question in self._questions
                if question.word.lower() not in used_words
                and abs(LEVEL_INDEX[question.level] - target_index) <= 1
            ]
        if not candidates:
            candidates = [question for question in self._questions if question.word.lower() not in used_words] or self._questions

        seed = f"{session_id}:{position}:{target_level}"
        question = sorted(candidates, key=lambda item: _stable_digest(f"{seed}:{item.id}"))[0]
        return PlacementQuestion(
            id=f"local-{session_id[:8]}-{position}-{question.id}",
            word=question.word,
            level=target_level,
            answer=question.answer,
            options=list(question.options),
            difficulty_score=ABILITY_LEVEL_SCORES[target_level],
            difficulty_label=ABILITY_LEVEL_LABELS[target_level],
            difficulty_reason=ABILITY_LEVEL_DESCRIPTIONS[target_level],
        )

    def _score_records(self, records: list[PlacementAnswerRecord]) -> dict[str, Any]:
        total = len(records)
        correct_records = [record for record in records if record.correct]
        correct = len(correct_records)
        ability_score = self._estimate_ability_score(records)
        ability_level = self._ability_level_from_score(ability_score)
        recommended_level = ABILITY_TO_READING_LEVEL[ability_level]
        generated_reading_level = ABILITY_TO_GENERATED_READING_LEVEL[ability_level]

        return {
            "total": total,
            "correct": correct,
            "accuracy": round(correct / total, 2) if total else 0,
            "weightedScore": round(ability_score, 1),
            "abilityScore": round(ability_score, 1),
            "abilityLevel": ability_level,
            "abilityLevelLabel": ABILITY_LEVEL_LABELS[ability_level],
            "abilityLevelDescription": ABILITY_LEVEL_DESCRIPTIONS[ability_level],
            "recommendedLevel": recommended_level,
            "recommendedLevelLabel": LEVEL_LABELS[recommended_level],
            "recommendedReadingLevel": generated_reading_level,
            "recommendedReadingLevelLabel": READING_LEVEL_LABELS[generated_reading_level],
            "breakdown": self._build_record_breakdown(records),
            "message": self._build_adaptive_message(ability_level, generated_reading_level, correct, total, records),
        }

    def _recommend_adaptive_level(self, records: list[PlacementAnswerRecord]) -> str:
        return ABILITY_TO_READING_LEVEL[self._ability_level_from_score(self._estimate_ability_score(records))]

    def _estimate_ability_score(self, records: list[PlacementAnswerRecord]) -> float:
        if not records:
            return 1.0

        correct_scores = [record.difficulty_score for record in records if record.correct]
        failed_scores = [record.difficulty_score for record in records if not record.correct]
        if not correct_scores:
            first_failure = min(failed_scores) if failed_scores else ABILITY_LEVEL_SCORES["L1"]
            return float(max(1, min(first_failure - 18, ABILITY_LEVEL_SCORES["L1"])))

        highest_correct = max(correct_scores)
        score = float(highest_correct + 4)
        for failed_score in failed_scores:
            if failed_score > highest_correct:
                score = min(score, float(failed_score - 8))
            else:
                score -= 2.0

        high_correct_count = sum(1 for record in records if record.correct and record.difficulty_score >= highest_correct - 5)
        if records[-1].correct and high_correct_count >= 2:
            score += 3.0

        return max(1.0, min(100.0, score))

    def _ability_level_from_score(self, score: float | int) -> str:
        normalized_score = max(1, min(100, int(round(float(score)))))
        for max_score, level in ABILITY_SCORE_BOUNDS:
            if normalized_score <= max_score:
                return level
        return ABILITY_LEVELS[-1]

    def _build_record_breakdown(self, records: list[PlacementAnswerRecord]) -> list[dict[str, Any]]:
        correct_by_level = {level: 0 for level in ABILITY_LEVELS}
        total_by_level = {level: 0 for level in ABILITY_LEVELS}

        for record in records:
            if record.level not in total_by_level:
                continue
            total_by_level[record.level] += 1
            if record.correct:
                correct_by_level[record.level] += 1

        return [
            {
                "level": level,
                "label": ABILITY_LEVEL_LABELS[level],
                "correct": correct_by_level[level],
                "total": total_by_level[level],
            }
            for level in ABILITY_LEVELS
        ]

    def _build_adaptive_message(
        self,
        ability_level: str,
        generated_reading_level: str,
        correct: int,
        total: int,
        records: list[PlacementAnswerRecord],
    ) -> str:
        attempted_levels = [record.level for record in records]
        highest_attempted = max(attempted_levels, key=lambda level: ABILITY_LEVEL_INDEX[level]) if attempted_levels else "L1"
        return (
            f"动态测试正确 {correct}/{total}，最高挑战到 {ABILITY_LEVEL_LABELS[highest_attempted]}。"
            f"综合判断为 {ABILITY_LEVEL_LABELS[ability_level]}，建议阅读等级从 {READING_LEVEL_LABELS[generated_reading_level]} 开始。"
        )

    def _cleanup_sessions(self) -> None:
        now = time.time()
        expired_session_ids = [
            session_id
            for session_id, session in self._sessions.items()
            if now - session.updated_at > PLACEMENT_SESSION_TTL_SECONDS
        ]
        for session_id in expired_session_ids:
            del self._sessions[session_id]

    def _normalize_difficulty_score(self, value: Any, level: str) -> int:
        try:
            score = int(round(float(value)))
        except (TypeError, ValueError):
            score = ABILITY_LEVEL_SCORES[level]
        return max(1, min(100, score))

    def _clean_text(self, value: Any, max_length: int) -> str:
        return " ".join(str(value or "").strip().split())[:max_length]

    def _unique_options(self, values: list[Any]) -> list[str]:
        options = []
        seen = set()
        for value in values:
            option = self._clean_text(value, max_length=32)
            key = option.lower()
            if option and key not in seen:
                options.append(option)
                seen.add(key)
        return options

    def _fallback_option(self, answer: str, existing_options: list[str]) -> str:
        fallback_options = [
            question.answer
            for question in self._questions
            if question.answer != answer and question.answer not in existing_options
        ]
        if not fallback_options:
            return f"{answer}（干扰项{len(existing_options)}）"
        seed = f"{answer}:{len(existing_options)}"
        return sorted(fallback_options, key=lambda option: _stable_digest(f"{seed}:{option}"))[0]

    def _recommend_level(self, correct: int, weighted_score: int) -> str:
        if correct <= 2:
            return "A1"
        if weighted_score <= 10:
            return "A2"
        if weighted_score <= 20:
            return "B1"
        if weighted_score <= 33:
            return "B2"
        if weighted_score <= 48:
            return "C1"
        return "C2"

    def _build_breakdown(self, correct_questions: list[PlacementQuestion]) -> list[dict[str, Any]]:
        correct_by_level = {level: 0 for level in LEVELS}
        total_by_level = {level: 0 for level in LEVELS}

        for question in self._questions:
            total_by_level[question.level] += 1

        for question in correct_questions:
            correct_by_level[question.level] += 1

        return [
            {
                "level": level,
                "label": LEVEL_LABELS[level],
                "correct": correct_by_level[level],
                "total": total_by_level[level],
            }
            for level in LEVELS
        ]

    def _build_message(self, recommended_level: str, correct: int, total: int) -> str:
        return f"测试正确 {correct}/{total}，建议从 {LEVEL_LABELS[recommended_level]} 开始阅读。"
