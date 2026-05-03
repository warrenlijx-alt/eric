from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
import json
from pathlib import Path
from typing import Any

LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]

LEVEL_LABELS = {
    "A1": "A1 · 入门",
    "A2": "A2 · 基础",
    "B1": "B1 · 进阶",
    "B2": "B2 · 独立阅读",
    "C1": "C1 · 熟练",
    "C2": "C2 · 接近母语",
}

TOPIC_LABELS = {
    "daily-life": "日常生活",
    "school": "校园学习",
    "travel": "旅行出行",
    "health": "健康习惯",
    "technology": "科技工具",
    "work": "工作沟通",
    "culture": "文化观察",
    "science": "科学世界",
}

IDEAL_READING_MINUTES = {
    "A1": 2,
    "A2": 3,
    "B1": 4,
    "B2": 5,
    "C1": 6,
    "C2": 7,
}

READING_LEVELS = ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"]

READING_LEVEL_LABELS = {
    "R1": "R1 · 小学高年级阅读",
    "R2": "R2 · 初中低年级阅读",
    "R3": "R3 · 初中高年级阅读",
    "R4": "R4 · 高中普通阅读",
    "R5": "R5 · 高中高阶阅读",
    "R6": "R6 · 大学通识阅读",
    "R7": "R7 · 大学高阶/专业阅读",
    "R8": "R8 · 深度母语级阅读",
}

READING_LEVEL_SPECS = {
    "R1": {
        "matchedVocabularyLevel": "L1",
        "usGradeReference": "Grade 4-5",
        "learnerReference": "B1",
        "wordRange": (500, 800),
        "paragraphRange": (5, 7),
        "readingMinutes": 6,
        "description": "美国小学高年级母语阅读。具体主题、清晰段落、基础因果和比较结构。",
    },
    "R2": {
        "matchedVocabularyLevel": "L2",
        "usGradeReference": "Grade 6-7",
        "learnerReference": "B1-B2",
        "wordRange": (800, 1200),
        "paragraphRange": (6, 9),
        "readingMinutes": 9,
        "description": "美国初中低年级阅读。较长校园、社科、自然科学和青少年杂志文章。",
    },
    "R3": {
        "matchedVocabularyLevel": "L3",
        "usGradeReference": "Grade 8-9",
        "learnerReference": "B2",
        "wordRange": (1200, 1700),
        "paragraphRange": (8, 11),
        "readingMinutes": 12,
        "description": "美国初中高年级阅读。基础新闻解释、人物报道、历史和科学主题文章。",
    },
    "R4": {
        "matchedVocabularyLevel": "L4",
        "usGradeReference": "Grade 10-11",
        "learnerReference": "B2-C1",
        "wordRange": (1700, 2300),
        "paragraphRange": (10, 14),
        "readingMinutes": 17,
        "description": "美国高中普通阅读。成熟说明文、普通评论、新闻特写和一般议论文。",
    },
    "R5": {
        "matchedVocabularyLevel": "L5",
        "usGradeReference": "Grade 12 / AP Intro",
        "learnerReference": "C1",
        "wordRange": (2300, 3200),
        "paragraphRange": (12, 17),
        "readingMinutes": 23,
        "description": "美国高中高阶阅读。AP 入门材料、正式长篇评论和复杂非虚构文章。",
    },
    "R6": {
        "matchedVocabularyLevel": "L6",
        "usGradeReference": "College General",
        "learnerReference": "C1-C2",
        "wordRange": (3200, 4500),
        "paragraphRange": (15, 22),
        "readingMinutes": 33,
        "description": "大学通识阅读。公共评论、学术科普、商业/法律/社会议题分析。",
    },
    "R7": {
        "matchedVocabularyLevel": "L7",
        "usGradeReference": "College Advanced",
        "learnerReference": "C2+",
        "wordRange": (4500, 6500),
        "paragraphRange": (20, 30),
        "readingMinutes": 46,
        "description": "大学高阶/专业阅读。专业评论、文学/哲学/法律/社会科学长文。",
    },
    "R8": {
        "matchedVocabularyLevel": "L8",
        "usGradeReference": "Educated Native",
        "learnerReference": "Native+",
        "wordRange": (6500, 9000),
        "paragraphRange": (28, 45),
        "readingMinutes": 68,
        "description": "受过良好教育的母语者深度阅读。长篇思想评论、文学非虚构和高度语域化文本。",
    },
}


def level_label(level: str) -> str:
    return READING_LEVEL_LABELS.get(level) or LEVEL_LABELS.get(level) or level


def topic_label(topic: str) -> str:
    return TOPIC_LABELS.get(topic) or topic


@dataclass(frozen=True)
class Article:
    id: str
    title: str
    level: str
    topics: list[str]
    summary: str
    reading_minutes: int
    body: list[str]
    word_count: int = 0
    difficulty_analysis: dict[str, Any] = field(default_factory=dict)
    review: dict[str, Any] = field(default_factory=dict)
    generated: bool = False

    def to_card(self, reason: str, score: float) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "level": self.level,
            "levelLabel": level_label(self.level),
            "topics": self.topics,
            "topicLabels": [topic_label(topic) for topic in self.topics],
            "summary": self.summary,
            "readingMinutes": self.reading_minutes,
            "wordCount": self.word_count or self._estimate_word_count(),
            "preview": self.body[0] if self.body else "",
            "reason": reason,
            "score": round(score, 2),
            "generated": self.generated,
            "review": self.review,
        }

    def to_detail(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "level": self.level,
            "levelLabel": level_label(self.level),
            "topics": self.topics,
            "topicLabels": [topic_label(topic) for topic in self.topics],
            "summary": self.summary,
            "readingMinutes": self.reading_minutes,
            "wordCount": self.word_count or self._estimate_word_count(),
            "body": self.body,
            "difficultyAnalysis": self.difficulty_analysis,
            "review": self.review,
            "generated": self.generated,
        }

    def _estimate_word_count(self) -> int:
        return sum(len(paragraph.split()) for paragraph in self.body)


def _default_articles_path() -> Path:
    return Path(__file__).resolve().parent / "data" / "articles.json"


def load_articles(path: Path | None = None) -> list[Article]:
    raw_articles = json.loads((path or _default_articles_path()).read_text(encoding="utf-8"))
    return [Article(**raw_article) for raw_article in raw_articles]


class RecommendationService:
    def __init__(self, articles: list[Article]) -> None:
        self._articles = articles
        self._articles_by_id = {article.id: article for article in articles}

    def levels(self) -> list[dict[str, str]]:
        return [{"value": level, "label": READING_LEVEL_LABELS[level]} for level in READING_LEVELS]

    def topics(self) -> list[dict[str, str]]:
        return [{"value": key, "label": label} for key, label in TOPIC_LABELS.items()]

    def get_article(self, article_id: str) -> Article | None:
        return self._articles_by_id.get(article_id)

    def save_article(self, article: Article) -> None:
        self._articles_by_id[article.id] = article
        if all(existing.id != article.id for existing in self._articles):
            self._articles.append(article)

    def recommend(self, level: str, topic: str | None, limit: int = 6) -> list[dict[str, Any]]:
        normalized_level = level if level in LEVELS else "A2"
        normalized_topic = topic if topic in TOPIC_LABELS else None

        scored_articles = []
        for article in self._articles:
            score = self._score_article(article, normalized_level, normalized_topic)
            reason = self._build_reason(article, normalized_level, normalized_topic)
            scored_articles.append((score, article.reading_minutes, article.title, reason, article))

        ranked = sorted(scored_articles, key=lambda item: (-item[0], item[1], item[2]))
        return [article.to_card(reason=reason, score=score) for score, _, _, reason, article in ranked[:limit]]

    def _score_article(self, article: Article, level: str, topic: str | None) -> float:
        target_index = LEVELS.index(level)
        article_index = LEVELS.index(article.level)
        level_distance = abs(target_index - article_index)

        score = 100.0
        score -= level_distance * 26

        if article.level == level:
            score += 12
        elif article_index == target_index + 1:
            # One level above is acceptable if the topic is highly relevant.
            score -= 4

        if topic:
            if article.topics and article.topics[0] == topic:
                score += 38
            elif topic in article.topics:
                score += 28
            else:
                score -= 22

        ideal_minutes = IDEAL_READING_MINUTES[level]
        minute_gap = abs(article.reading_minutes - ideal_minutes)
        score -= minute_gap * 4

        return score

    def _build_reason(self, article: Article, level: str, topic: str | None) -> str:
        if article.level == level and topic and topic in article.topics:
            return "难度和你的当前等级匹配，主题也符合你的选择。"
        if article.level == level:
            return "文章难度和你的当前等级匹配，适合作为本轮阅读输入。"
        if topic and topic in article.topics:
            return "主题贴合你的兴趣，即使略有挑战也适合拓展阅读。"
        return "文章整体可读性稳定，适合作为当前阶段的补充阅读。"
