from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any


def _default_database_path() -> Path:
    return Path(__file__).resolve().parent / "data" / "learning.sqlite3"


class LearningStorage:
    def __init__(self, database_path: Path | None = None) -> None:
        self._database_path = database_path or _default_database_path()
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def save_lookup(self, dictionary_result: dict[str, Any]) -> None:
        word = str(dictionary_result.get("word") or "").strip().lower()
        if not word:
            return

        now = self._now()
        meanings = dictionary_result.get("meanings") or []
        translations = dictionary_result.get("translations") or []
        primary_definition = self._primary_definition(meanings)

        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO word_lookups (
                    word, found, phonetic, translations_json, meanings_json,
                    primary_definition, query_count, first_queried_at, last_queried_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(word) DO UPDATE SET
                    found = excluded.found,
                    phonetic = excluded.phonetic,
                    translations_json = excluded.translations_json,
                    meanings_json = excluded.meanings_json,
                    primary_definition = excluded.primary_definition,
                    query_count = word_lookups.query_count + 1,
                    last_queried_at = excluded.last_queried_at
                """,
                (
                    word,
                    1 if dictionary_result.get("found") else 0,
                    dictionary_result.get("phonetic") or "",
                    json.dumps(translations, ensure_ascii=False),
                    json.dumps(meanings, ensure_ascii=False),
                    primary_definition,
                    now,
                    now,
                ),
            )

    def save_reading_history(self, article: dict[str, Any]) -> dict[str, Any]:
        return self._upsert_reading_record(article, mark_completed=True)

    def save_reading_status(self, article: dict[str, Any], favorite: bool | None = None, read_later: bool | None = None) -> dict[str, Any]:
        return self._upsert_reading_record(article, favorite=favorite, read_later=read_later)

    def _upsert_reading_record(
        self,
        article: dict[str, Any],
        mark_completed: bool = False,
        favorite: bool | None = None,
        read_later: bool | None = None,
    ) -> dict[str, Any]:
        article_id = str(article.get("id") or "").strip()
        if not article_id:
            raise ValueError("Article id is required.")

        now = self._now()
        topics = article.get("topicLabels") or article.get("topics") or []
        completed_at = now if mark_completed else ""
        read_count_increment = 1 if mark_completed else 0
        favorite_value = 1 if favorite is True else 0
        read_later_value = 1 if read_later is True else 0
        favorite_updated_at = now if favorite is not None else ""
        read_later_updated_at = now if read_later is not None else ""

        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO reading_history (
                    article_id, title, level, level_label, topics_json,
                    reading_minutes, read_count, first_completed_at, last_completed_at,
                    favorite, read_later, favorite_updated_at, read_later_updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(article_id) DO UPDATE SET
                    title = excluded.title,
                    level = excluded.level,
                    level_label = excluded.level_label,
                    topics_json = excluded.topics_json,
                    reading_minutes = excluded.reading_minutes,
                    read_count = reading_history.read_count + ?,
                    first_completed_at = CASE
                        WHEN excluded.first_completed_at != '' AND reading_history.first_completed_at = ''
                        THEN excluded.first_completed_at
                        ELSE reading_history.first_completed_at
                    END,
                    last_completed_at = CASE
                        WHEN excluded.last_completed_at != ''
                        THEN excluded.last_completed_at
                        ELSE reading_history.last_completed_at
                    END,
                    favorite = CASE
                        WHEN ? THEN excluded.favorite
                        ELSE reading_history.favorite
                    END,
                    read_later = CASE
                        WHEN ? THEN excluded.read_later
                        ELSE reading_history.read_later
                    END,
                    favorite_updated_at = CASE
                        WHEN ? THEN excluded.favorite_updated_at
                        ELSE reading_history.favorite_updated_at
                    END,
                    read_later_updated_at = CASE
                        WHEN ? THEN excluded.read_later_updated_at
                        ELSE reading_history.read_later_updated_at
                    END
                """,
                (
                    article_id,
                    article.get("title") or "",
                    article.get("level") or "",
                    article.get("levelLabel") or "",
                    json.dumps(topics, ensure_ascii=False),
                    int(article.get("readingMinutes") or article.get("reading_minutes") or 0),
                    read_count_increment,
                    completed_at,
                    completed_at,
                    favorite_value,
                    read_later_value,
                    favorite_updated_at,
                    read_later_updated_at,
                    read_count_increment,
                    favorite is not None,
                    read_later is not None,
                    favorite is not None,
                    read_later is not None,
                ),
            )

        return {
            "ok": True,
            "articleId": article_id,
            "completedAt": completed_at or None,
            "favorite": favorite,
            "readLater": read_later,
        }

    def reading_overview(self, limit: int = 50) -> dict[str, list[dict[str, Any]]]:
        items = self.list_reading_records(limit=limit)
        return {
            "history": [item for item in items if item["readCount"] > 0],
            "favorites": [item for item in items if item["favorite"]],
            "readLater": [item for item in items if item["readLater"]],
        }

    def list_reading_history(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.reading_overview(limit=limit)["history"]

    def list_reading_records(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT article_id, title, level, level_label, topics_json, reading_minutes,
                       read_count, first_completed_at, last_completed_at,
                       favorite, read_later, favorite_updated_at, read_later_updated_at
                FROM reading_history
                ORDER BY
                    COALESCE(NULLIF(last_completed_at, ''), NULLIF(favorite_updated_at, ''), NULLIF(read_later_updated_at, '')) DESC,
                    title ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return [
            {
                "articleId": row["article_id"],
                "title": row["title"],
                "level": row["level"],
                "levelLabel": row["level_label"],
                "topicLabels": json.loads(row["topics_json"] or "[]"),
                "readingMinutes": row["reading_minutes"],
                "readCount": row["read_count"],
                "firstCompletedAt": row["first_completed_at"],
                "lastCompletedAt": row["last_completed_at"],
                "favorite": bool(row["favorite"]),
                "readLater": bool(row["read_later"]),
                "favoriteUpdatedAt": row["favorite_updated_at"],
                "readLaterUpdatedAt": row["read_later_updated_at"],
            }
            for row in rows
        ]

    def list_vocabulary(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT word, found, phonetic, translations_json, meanings_json,
                       primary_definition, query_count, first_queried_at, last_queried_at
                FROM word_lookups
                ORDER BY last_queried_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return [self._row_to_vocabulary_item(row) for row in rows]

    def vocabulary_analysis(self, limit: int = 100) -> list[dict[str, Any]]:
        return [self._analyze_word(item) for item in self.list_vocabulary(limit=limit)]

    def vocabulary_exercise(self, limit: int = 10) -> list[dict[str, Any]]:
        vocabulary = [item for item in self.list_vocabulary(limit=100) if item.get("definition")]
        selected = vocabulary[:limit]
        fallback_definitions = [
            "A word used to describe a person, place, thing, or idea.",
            "A word often used to talk about actions or changes.",
            "A word that appears in everyday reading contexts.",
            "A word that may need more review before fluent reading.",
        ]

        exercises = []
        for index, item in enumerate(selected):
            distractors = [
                other["definition"]
                for other in vocabulary
                if other["word"] != item["word"] and other.get("definition")
            ][:3]
            options = self._stable_options(item["word"], item["definition"], distractors + fallback_definitions)
            exercises.append(
                {
                    "id": f"exercise-{index + 1}",
                    "word": item["word"],
                    "question": f"选择 “{item['word']}” 最合适的英文释义",
                    "answer": item["definition"],
                    "options": options,
                }
            )
        return exercises

    def _ensure_schema(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS word_lookups (
                    word TEXT PRIMARY KEY,
                    found INTEGER NOT NULL,
                    phonetic TEXT NOT NULL,
                    translations_json TEXT NOT NULL,
                    meanings_json TEXT NOT NULL,
                    primary_definition TEXT NOT NULL,
                    query_count INTEGER NOT NULL,
                    first_queried_at TEXT NOT NULL,
                    last_queried_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS reading_history (
                    article_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    level TEXT NOT NULL,
                    level_label TEXT NOT NULL,
                    topics_json TEXT NOT NULL,
                    reading_minutes INTEGER NOT NULL,
                    read_count INTEGER NOT NULL,
                    first_completed_at TEXT NOT NULL,
                    last_completed_at TEXT NOT NULL,
                    favorite INTEGER NOT NULL DEFAULT 0,
                    read_later INTEGER NOT NULL DEFAULT 0,
                    favorite_updated_at TEXT NOT NULL DEFAULT '',
                    read_later_updated_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            self._ensure_column(connection, "reading_history", "favorite", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(connection, "reading_history", "read_later", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(connection, "reading_history", "favorite_updated_at", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(connection, "reading_history", "read_later_updated_at", "TEXT NOT NULL DEFAULT ''")

    def _ensure_column(self, connection: sqlite3.Connection, table: str, column: str, definition: str) -> None:
        columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in columns:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _primary_definition(self, meanings: list[dict[str, Any]]) -> str:
        for meaning in meanings:
            for definition in meaning.get("definitions") or []:
                text = str(definition.get("definition") or "").strip()
                if text:
                    return text
        return ""

    def _row_to_vocabulary_item(self, row: sqlite3.Row) -> dict[str, Any]:
        meanings = json.loads(row["meanings_json"] or "[]")
        translations = json.loads(row["translations_json"] or "[]")
        parts_of_speech = [
            str(meaning.get("partOfSpeech") or "").strip()
            for meaning in meanings
            if meaning.get("partOfSpeech")
        ]

        return {
            "word": row["word"],
            "found": bool(row["found"]),
            "phonetic": row["phonetic"],
            "translations": translations,
            "meanings": meanings,
            "definition": row["primary_definition"],
            "partsOfSpeech": self._unique(parts_of_speech),
            "queryCount": row["query_count"],
            "firstQueriedAt": row["first_queried_at"],
            "lastQueriedAt": row["last_queried_at"],
        }

    def _analyze_word(self, item: dict[str, Any]) -> dict[str, Any]:
        word = item["word"]
        part = ", ".join(item.get("partsOfSpeech") or ["unknown"])
        difficulty = self._estimate_difficulty(word, item.get("queryCount") or 1)
        translations = "、".join(item.get("translations") or []) or "暂无中文翻译"

        return {
            "word": word,
            "phonetic": item.get("phonetic") or "",
            "difficulty": difficulty,
            "wordType": part,
            "translation": translations,
            "scenario": self._scenario_for_part(part),
            "advice": self._advice_for_difficulty(difficulty),
            "definition": item.get("definition") or "暂无释义",
            "source": "本地规则分析，后续可接入 AI API 生成更细分析。",
        }

    def _estimate_difficulty(self, word: str, query_count: int) -> str:
        if len(word) <= 5 and query_count <= 1:
            return "A1-A2"
        if len(word) <= 8:
            return "B1"
        if len(word) <= 11:
            return "B2"
        return "C1+"

    def _scenario_for_part(self, part: str) -> str:
        if "verb" in part:
            return "适合关注动作、变化和句子谓语位置。"
        if "adjective" in part:
            return "适合关注人物、事物或状态描述。"
        if "noun" in part:
            return "适合关注主题名词、概念和搭配对象。"
        return "适合在原文语境中复习具体用法。"

    def _advice_for_difficulty(self, difficulty: str) -> str:
        if difficulty in {"A1-A2", "B1"}:
            return "先记核心释义，再回到原句里复读一遍。"
        return "建议记录搭配和例句，避免只背单个中文意思。"

    def _stable_options(self, word: str, answer: str, candidates: list[str]) -> list[str]:
        unique_distractors = [candidate for candidate in self._unique(candidates) if candidate != answer][:4]
        while len(unique_distractors) < 4:
            unique_distractors.append(f"与 {word} 无关的干扰释义 {len(unique_distractors) + 1}")

        options = unique_distractors[:4]
        insert_at = sum(ord(char) for char in word) % 5
        options.insert(insert_at, answer)
        return options[:5]

    def _unique(self, values: list[str]) -> list[str]:
        unique = []
        seen = set()
        for value in values:
            text = str(value or "").strip()
            key = text.lower()
            if text and key not in seen:
                seen.add(key)
                unique.append(text)
        return unique
