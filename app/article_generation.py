from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable
import uuid

try:
    from .llm import ClawkeyClient, LLMClientError
    from .recommendation import Article, READING_LEVEL_LABELS, READING_LEVEL_SPECS, TOPIC_LABELS, topic_label
except ImportError:
    from llm import ClawkeyClient, LLMClientError
    from recommendation import Article, READING_LEVEL_LABELS, READING_LEVEL_SPECS, TOPIC_LABELS, topic_label


MAX_GENERATION_ATTEMPTS = 2
SEGMENTED_READING_LEVELS = {"R5", "R6", "R7", "R8"}
MAX_SEGMENT_TARGET_WORDS = 1400


class ArticleGenerationError(Exception):
    pass


ProgressCallback = Callable[[dict[str, Any]], None]


class ArticleGenerationService:
    def __init__(
        self,
        llm_client: ClawkeyClient | None = None,
        difficulty_path: Path | None = None,
        max_attempts: int = MAX_GENERATION_ATTEMPTS,
    ) -> None:
        article_timeout = float(os.environ.get("ARTICLE_GENERATION_TIMEOUT", "240"))
        self._llm_client = llm_client or ClawkeyClient(timeout=article_timeout)
        self._difficulty_path = difficulty_path or Path(__file__).resolve().parent.parent / "READING_DIFFICULTY_LEVELS.md"
        self._max_attempts = max(1, max_attempts)

    def provider_metadata(self) -> dict[str, Any]:
        return {
            "mode": "clawkey-llm-generation" if self._llm_client.is_configured else "unavailable",
            "apiKeyReady": self._llm_client.is_configured,
            "model": self._llm_client.model,
            "baseUrl": self._llm_client.base_url,
            "message": (
                f"文章会由 {self._llm_client.model} 按 R1-R8 实时生成；R5-R8 会分段生成，并在返回前完成难度复核。"
                if self._llm_client.is_configured
                else "未配置 Clawkey API key，暂时不能实时生成和复核文章。"
            ),
        }

    def generate(
        self,
        level: str,
        topic: str | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> Article:
        if not self._llm_client.is_configured:
            raise ArticleGenerationError("Clawkey API key 未配置，无法实时生成文章。")

        normalized_level = self._normalize_level(level)
        normalized_topic = self._normalize_topic(topic)
        previous_review: dict[str, Any] | None = None
        self._emit_progress(
            progress_callback,
            stage="preparing",
            message=f"准备生成 {READING_LEVEL_LABELS[normalized_level]} 文章",
            current=0,
            total=1,
        )

        for _ in range(self._max_attempts):
            try:
                article = self._generate_once(
                    level=normalized_level,
                    topic=normalized_topic,
                    previous_review=previous_review,
                    progress_callback=progress_callback,
                )
            except LLMClientError as error:
                raise ArticleGenerationError("文章生成失败，请稍后重试。") from error
            self._emit_progress(
                progress_callback,
                stage="reviewing",
                message="正在复核文章难度、长度和主题匹配度",
                current=9,
                total=10,
            )
            review = self._review_article(article=article, target_level=normalized_level)
            if self._review_passes(article=article, review=review, target_level=normalized_level):
                self._emit_progress(
                    progress_callback,
                    stage="completed",
                    message="文章生成完成，难度复核已通过",
                    current=10,
                    total=10,
                )
                return Article(
                    id=article.id,
                    title=article.title,
                    level=article.level,
                    topics=article.topics,
                    summary=article.summary,
                    reading_minutes=article.reading_minutes,
                    body=article.body,
                    word_count=article.word_count,
                    difficulty_analysis=article.difficulty_analysis,
                    review=review,
                    generated=True,
                )
            previous_review = review

        reason = previous_review.get("revisionInstructions") if previous_review else ""
        raise ArticleGenerationError(f"文章生成后未通过难度复核。{reason}".strip())

    def _generate_once(
        self,
        *,
        level: str,
        topic: str | None,
        previous_review: dict[str, Any] | None,
        progress_callback: ProgressCallback | None,
    ) -> Article:
        if level in SEGMENTED_READING_LEVELS:
            return self._generate_segmented_once(
                level=level,
                topic=topic,
                previous_review=previous_review,
                progress_callback=progress_callback,
            )

        spec = READING_LEVEL_SPECS[level]
        min_words, max_words = spec["wordRange"]
        min_paragraphs, max_paragraphs = spec["paragraphRange"]
        target_words = self._target_word_count(min_words, max_words)
        safe_minimum_words = self._safe_minimum_word_count(min_words, max_words)
        paragraph_guidance = self._paragraph_word_guidance(
            min_words=min_words,
            max_words=max_words,
            min_paragraphs=min_paragraphs,
            max_paragraphs=max_paragraphs,
        )
        topic_context = (
            f"用户选择的主题是 {topic_label(topic)}，topics 必须包含 {topic}。"
            if topic
            else "用户选择全部主题，请从 allowedTopics 中选择一个最适合目标难度的主题。"
        )
        retry_context = (
            {
                "previousReview": previous_review,
                "rewriteInstruction": self._rewrite_instruction(
                    previous_review=previous_review,
                    min_words=min_words,
                    max_words=max_words,
                    target_words=target_words,
                ),
            }
            if previous_review
            else {}
        )
        self._emit_progress(
            progress_callback,
            stage="generating",
            message="正在一次性生成文章正文",
            current=4,
            total=10,
        )
        system_prompt = (
            "你是美国母语教育体系下的分级阅读文章作者。"
            "你必须写原创英文文章，不要复制或改写受版权保护的现成文章。"
            "只返回一个 JSON 对象，不要 Markdown，不要解释。"
            "JSON 字段必须包含 title, readingLevel, matchedVocabularyLevel, usGradeReference, learnerReference, "
            "topics, summary, wordCount, readingMinutes, difficultyAnalysis, body。"
            "body 必须是英文段落数组。"
        )
        user_prompt = json.dumps(
            {
                "task": "Generate one original graded reading article.",
                "targetReadingLevel": level,
                "targetReadingLabel": READING_LEVEL_LABELS[level],
                "targetSpec": {
                    **spec,
                    "wordRange": [min_words, max_words],
                    "paragraphRange": [min_paragraphs, max_paragraphs],
                    "targetWordCount": target_words,
                    "safeMinimumWordCount": safe_minimum_words,
                    "paragraphWordGuidance": paragraph_guidance,
                },
                "topicRequirement": topic_context,
                "allowedTopics": [{"value": key, "label": label} for key, label in TOPIC_LABELS.items()],
                "difficultyReferenceDocument": self._difficulty_document(),
                "hardRules": [
                    f"The article must be {min_words}-{max_words} English words.",
                    f"Aim for about {target_words} words, not the lower boundary.",
                    f"Write at least {safe_minimum_words} words by your own estimate so the server-side whitespace count does not fall below {min_words}.",
                    f"The article must have {min_paragraphs}-{max_paragraphs} paragraphs.",
                    paragraph_guidance,
                    f"readingLevel must be exactly {level}.",
                    "The article must match the target US grade/native reading level, not ESL beginner material.",
                    "Higher levels must increase argument complexity, background integration, sentence control, and knowledge density.",
                    "Do not simplify the vocabulary, sentence structure, or argument just to add length.",
                    "If you need more words, add a developed example, explanation, or counterpoint that deepens the same target difficulty.",
                    "The wordCount field must be your honest estimate, but the server will independently recount body text by whitespace.",
                    "Do not return a recommendation list. Generate exactly one complete article.",
                    "The article will be reviewed by another LLM before users see it.",
                ],
                **retry_context,
            },
            ensure_ascii=False,
        )
        payload = self._llm_client.chat_json(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.45,
            max_tokens=self._max_generation_tokens(max_words),
        )
        return self._normalize_article(payload=payload, target_level=level, selected_topic=topic)

    def _generate_segmented_once(
        self,
        *,
        level: str,
        topic: str | None,
        previous_review: dict[str, Any] | None,
        progress_callback: ProgressCallback | None,
    ) -> Article:
        spec = READING_LEVEL_SPECS[level]
        min_words, max_words = spec["wordRange"]
        min_paragraphs, max_paragraphs = spec["paragraphRange"]
        target_words = self._target_word_count(min_words, max_words)
        target_paragraphs = self._target_paragraph_count(min_paragraphs, max_paragraphs)
        section_count = self._segment_count(target_words)
        word_targets = self._distribute_count(target_words, section_count)
        paragraph_targets = self._distribute_count(target_paragraphs, section_count)
        total_steps = section_count + 3
        self._emit_progress(
            progress_callback,
            stage="planning",
            message="正在生成长文蓝图",
            current=1,
            total=total_steps,
        )
        blueprint = self._generate_blueprint(
            level=level,
            topic=topic,
            previous_review=previous_review,
            section_count=section_count,
            target_words=target_words,
            target_paragraphs=target_paragraphs,
        )

        body: list[str] = []
        section_summaries = self._normalize_section_summaries(blueprint.get("sections"), section_count)
        for index, section_summary in enumerate(section_summaries):
            self._emit_progress(
                progress_callback,
                stage="section",
                message=f"正在生成第 {index + 1} / {section_count} 个正文部分",
                current=index + 2,
                total=total_steps,
                section=index + 1,
                sections=section_count,
            )
            section_paragraphs = self._generate_section(
                level=level,
                topic=topic,
                blueprint=blueprint,
                section_summary=section_summary,
                section_index=index + 1,
                section_count=section_count,
                target_words=word_targets[index],
                target_paragraphs=paragraph_targets[index],
            )
            body.extend(section_paragraphs)

        self._emit_progress(
            progress_callback,
            stage="assembling",
            message="正在合并分段正文并统计字数",
            current=section_count + 2,
            total=total_steps,
        )
        payload = {
            "title": blueprint.get("title"),
            "readingLevel": level,
            "matchedVocabularyLevel": blueprint.get("matchedVocabularyLevel") or spec["matchedVocabularyLevel"],
            "usGradeReference": blueprint.get("usGradeReference") or spec["usGradeReference"],
            "learnerReference": blueprint.get("learnerReference") or spec["learnerReference"],
            "topics": blueprint.get("topics"),
            "summary": blueprint.get("summary"),
            "wordCount": self._count_words(body),
            "readingMinutes": spec["readingMinutes"],
            "difficultyAnalysis": blueprint.get("difficultyAnalysis") or {},
            "body": body,
        }
        return self._normalize_article(payload=payload, target_level=level, selected_topic=topic)

    def _generate_blueprint(
        self,
        *,
        level: str,
        topic: str | None,
        previous_review: dict[str, Any] | None,
        section_count: int,
        target_words: int,
        target_paragraphs: int,
    ) -> dict[str, Any]:
        spec = READING_LEVEL_SPECS[level]
        min_words, max_words = spec["wordRange"]
        min_paragraphs, max_paragraphs = spec["paragraphRange"]
        topic_context = (
            f"用户选择的主题是 {topic_label(topic)}，topics 必须包含 {topic}。"
            if topic
            else "用户选择全部主题，请从 allowedTopics 中选择一个最适合目标难度的主题。"
        )
        retry_context = (
            {
                "previousReview": previous_review,
                "rewriteInstruction": self._rewrite_instruction(
                    previous_review=previous_review,
                    min_words=min_words,
                    max_words=max_words,
                    target_words=target_words,
                ),
            }
            if previous_review
            else {}
        )
        system_prompt = (
            "你是美国母语教育体系下的长文分级阅读总编辑。"
            "只返回一个 JSON 对象，不要 Markdown，不要解释。"
            "这一步只生成文章蓝图，不生成正文。"
        )
        user_prompt = json.dumps(
            {
                "task": "Plan one long original graded reading article.",
                "targetReadingLevel": level,
                "targetReadingLabel": READING_LEVEL_LABELS[level],
                "targetSpec": {
                    **spec,
                    "wordRange": [min_words, max_words],
                    "paragraphRange": [min_paragraphs, max_paragraphs],
                    "targetWordCount": target_words,
                    "targetParagraphCount": target_paragraphs,
                    "sectionCount": section_count,
                },
                "topicRequirement": topic_context,
                "allowedTopics": [{"value": key, "label": label} for key, label in TOPIC_LABELS.items()],
                "difficultyRules": self._compact_difficulty_rules(level),
                "requiredFields": [
                    "title",
                    "readingLevel",
                    "matchedVocabularyLevel",
                    "usGradeReference",
                    "learnerReference",
                    "topics",
                    "summary",
                    "difficultyAnalysis",
                    "sections",
                ],
                "sectionRules": [
                    f"Create exactly {section_count} section plans.",
                    "Each section plan must include heading, purpose, keyPoints, difficultyNotes, and transition.",
                    "The complete article will be generated section by section from this blueprint.",
                    "Plan enough conceptual development for the final article to pass a strict difficulty review.",
                    "Keep the blueprint concise; do not write article paragraphs in this step.",
                ],
                **retry_context,
            },
            ensure_ascii=False,
        )
        try:
            return self._llm_client.chat_json(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.35,
                max_tokens=1000,
            )
        except LLMClientError as error:
            raise ArticleGenerationError("文章蓝图生成失败，请稍后重试。") from error

    def _generate_section(
        self,
        *,
        level: str,
        topic: str | None,
        blueprint: dict[str, Any],
        section_summary: dict[str, Any],
        section_index: int,
        section_count: int,
        target_words: int,
        target_paragraphs: int,
    ) -> list[str]:
        spec = READING_LEVEL_SPECS[level]
        topic_context = (
            f"用户选择的主题是 {topic_label(topic)}，本段必须自然服务于该主题。"
            if topic
            else "主题来自文章蓝图。"
        )
        system_prompt = (
            "You are a long-form graded-reading author in the US native education scale. "
            "Return only the current section's English prose paragraphs. "
            "Do not return JSON, Markdown, headings, bullets, commentary, or labels."
        )
        user_prompt = json.dumps(
            {
                "task": "Generate one section of a long original graded reading article.",
                "targetReadingLevel": level,
                "targetReadingLabel": READING_LEVEL_LABELS[level],
                "targetSpec": spec,
                "articleBlueprint": {
                    "title": blueprint.get("title"),
                    "summary": blueprint.get("summary"),
                    "topics": blueprint.get("topics"),
                    "difficultyAnalysis": blueprint.get("difficultyAnalysis"),
                },
                "sectionIndex": section_index,
                "sectionCount": section_count,
                "sectionPlan": section_summary,
                "topicRequirement": topic_context,
                "targetWordCountForThisSection": target_words,
                "targetParagraphCountForThisSection": target_paragraphs,
                "outputRules": [
                    f"Write exactly {target_paragraphs} prose paragraphs.",
                    "Separate paragraphs with one blank line.",
                    f"Aim for about {target_words} words in this section.",
                    "Do not include headings inside the paragraphs.",
                    "Do not wrap the output in JSON or code fences.",
                    "Do not repeat earlier framing generically; advance the section's purpose.",
                    "Keep the target reading level's vocabulary, syntax, discourse complexity, and knowledge density.",
                    "If this is the final section, provide a satisfying ending; otherwise create a transition.",
                ],
            },
            ensure_ascii=False,
        )
        content = self._llm_client.chat(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.42,
            max_tokens=self._max_generation_tokens(target_words),
        )
        normalized = self._plain_text_paragraphs(content)
        if not normalized:
            raise ArticleGenerationError(f"第 {section_index} 段正文生成失败。")
        return normalized

    def _review_article(self, *, article: Article, target_level: str) -> dict[str, Any]:
        spec = READING_LEVEL_SPECS[target_level]
        min_words, max_words = spec["wordRange"]
        system_prompt = (
            "你是严格的美国阅读年级难度审查员。"
            "只返回 JSON，不要 Markdown。"
            "字段必须包含 approved, estimatedLevel, wordCount, paragraphCount, difficultyReasons, "
            "lengthPass, levelPass, topicPass, revisionInstructions。"
        )
        user_prompt = json.dumps(
            {
                "task": "Review whether this generated article matches the target reading difficulty.",
                "targetReadingLevel": target_level,
                "targetReadingLabel": READING_LEVEL_LABELS[target_level],
                "targetSpec": {
                    **spec,
                    "wordRange": [min_words, max_words],
                    "paragraphRange": list(spec["paragraphRange"]),
                },
                "computedWordCount": article.word_count,
                "computedParagraphCount": len(article.body),
                "article": article.to_detail(),
                "approvalRules": [
                    "approved may be true only if estimatedLevel exactly matches targetReadingLevel.",
                    "approved may be true only if word count and paragraph count are within target ranges.",
                    "approved may be true only if topic is substantively present throughout the article.",
                    "Reject if the article is merely long but lacks the target level's conceptual, syntactic, and discourse complexity.",
                ],
            },
            ensure_ascii=False,
        )

        try:
            review = self._llm_client.chat_json(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.1,
                max_tokens=900,
            )
        except LLMClientError as error:
            raise ArticleGenerationError("文章已生成，但难度复核失败。") from error

        review["wordCount"] = article.word_count
        review["paragraphCount"] = len(article.body)
        return review

    def _normalize_article(self, payload: dict[str, Any], target_level: str, selected_topic: str | None) -> Article:
        body = payload.get("body") or []
        if not isinstance(body, list):
            body = []
        paragraphs = [self._clean_text(paragraph, max_length=12000) for paragraph in body]
        paragraphs = [paragraph for paragraph in paragraphs if paragraph]
        if not paragraphs:
            raise ArticleGenerationError("LLM 未返回可阅读的文章正文。")

        topics = self._normalize_topics(payload.get("topics"), selected_topic)
        word_count = self._count_words(paragraphs)
        spec = READING_LEVEL_SPECS[target_level]
        difficulty_analysis = payload.get("difficultyAnalysis") if isinstance(payload.get("difficultyAnalysis"), dict) else {}

        return Article(
            id=f"generated-{target_level.lower()}-{uuid.uuid4().hex[:12]}",
            title=self._clean_text(payload.get("title"), max_length=120) or f"{READING_LEVEL_LABELS[target_level]} Article",
            level=target_level,
            topics=topics,
            summary=self._clean_text(payload.get("summary"), max_length=360),
            reading_minutes=int(payload.get("readingMinutes") or spec["readingMinutes"]),
            body=paragraphs,
            word_count=word_count,
            difficulty_analysis=difficulty_analysis,
            generated=True,
        )

    def _review_passes(self, *, article: Article, review: dict[str, Any], target_level: str) -> bool:
        spec = READING_LEVEL_SPECS[target_level]
        min_words, max_words = spec["wordRange"]
        min_paragraphs, max_paragraphs = spec["paragraphRange"]
        estimated_level = str(review.get("estimatedLevel") or "").strip().upper()
        approved = review.get("approved") is True or str(review.get("approved")).lower() == "true"
        return (
            approved
            and estimated_level == target_level
            and min_words <= article.word_count <= max_words
            and min_paragraphs <= len(article.body) <= max_paragraphs
        )

    def _difficulty_document(self) -> str:
        try:
            return self._difficulty_path.read_text(encoding="utf-8")[:20000]
        except OSError:
            return ""

    def _compact_difficulty_rules(self, level: str) -> list[str]:
        spec = READING_LEVEL_SPECS[level]
        min_words, max_words = spec["wordRange"]
        min_paragraphs, max_paragraphs = spec["paragraphRange"]
        return [
            f"Target level: {level} / {READING_LEVEL_LABELS[level]}.",
            f"US grade reference: {spec['usGradeReference']}.",
            f"Learner reference: {spec['learnerReference']}.",
            f"Final article length: {min_words}-{max_words} words.",
            f"Final paragraph count: {min_paragraphs}-{max_paragraphs}.",
            spec["description"],
            "R8 must read like educated-native long-form nonfiction with conceptual density, rhetorical control, and mature argument structure.",
            "Difficulty must come from real intellectual structure, not rare-word stuffing.",
        ]

    def _emit_progress(
        self,
        progress_callback: ProgressCallback | None,
        *,
        stage: str,
        message: str,
        current: int,
        total: int,
        **extra: Any,
    ) -> None:
        if not progress_callback:
            return

        total = max(1, total)
        current = max(0, min(current, total))
        progress_callback(
            {
                "stage": stage,
                "message": message,
                "current": current,
                "total": total,
                "progress": round((current / total) * 100),
                **extra,
            }
        )

    def _normalize_level(self, level: str) -> str:
        normalized = str(level or "").strip().upper()
        return normalized if normalized in READING_LEVEL_SPECS else "R1"

    def _normalize_topic(self, topic: str | None) -> str | None:
        normalized = str(topic or "").strip()
        return normalized if normalized in TOPIC_LABELS else None

    def _normalize_topics(self, value: Any, selected_topic: str | None) -> list[str]:
        raw_topics = value if isinstance(value, list) else []
        topics = [str(topic or "").strip() for topic in raw_topics]
        topics = [topic for topic in topics if topic in TOPIC_LABELS]
        if selected_topic and selected_topic not in topics:
            topics.insert(0, selected_topic)
        if not topics:
            topics = [selected_topic or "culture"]
        return self._unique(topics)[:3]

    def _count_words(self, paragraphs: list[str]) -> int:
        return sum(len(paragraph.split()) for paragraph in paragraphs)

    def _max_generation_tokens(self, max_words: int) -> int:
        return max(2400, int(max_words * 2.1) + 1400)

    def _target_word_count(self, min_words: int, max_words: int) -> int:
        return min(max_words, min_words + int((max_words - min_words) * 0.55))

    def _safe_minimum_word_count(self, min_words: int, max_words: int) -> int:
        buffer = max(120, int((max_words - min_words) * 0.2))
        return min(max_words, min_words + buffer)

    def _paragraph_word_guidance(
        self,
        *,
        min_words: int,
        max_words: int,
        min_paragraphs: int,
        max_paragraphs: int,
    ) -> str:
        target_words = self._target_word_count(min_words, max_words)
        target_paragraphs = min(max_paragraphs, max(min_paragraphs, round((min_paragraphs + max_paragraphs) / 2)))
        average_words = max(80, round(target_words / target_paragraphs))
        return (
            f"Use about {target_paragraphs} paragraphs, averaging roughly {average_words} words per paragraph; "
            "avoid many very short paragraphs because they often fail the minimum word count."
        )

    def _target_paragraph_count(self, min_paragraphs: int, max_paragraphs: int) -> int:
        return min(max_paragraphs, max(min_paragraphs, round((min_paragraphs + max_paragraphs) / 2)))

    def _segment_count(self, target_words: int) -> int:
        count = (target_words + MAX_SEGMENT_TARGET_WORDS - 1) // MAX_SEGMENT_TARGET_WORDS
        return max(3, min(7, count))

    def _distribute_count(self, total: int, parts: int) -> list[int]:
        base = total // parts
        remainder = total % parts
        return [base + (1 if index < remainder else 0) for index in range(parts)]

    def _normalize_section_summaries(self, value: Any, section_count: int) -> list[dict[str, Any]]:
        raw_sections = value if isinstance(value, list) else []
        summaries = []
        for index in range(section_count):
            section = raw_sections[index] if index < len(raw_sections) and isinstance(raw_sections[index], dict) else {}
            summaries.append(
                {
                    "heading": self._clean_text(section.get("heading"), max_length=120) or f"Section {index + 1}",
                    "purpose": self._clean_text(section.get("purpose"), max_length=500),
                    "keyPoints": section.get("keyPoints") if isinstance(section.get("keyPoints"), list) else [],
                    "difficultyNotes": self._clean_text(section.get("difficultyNotes"), max_length=500),
                    "transition": self._clean_text(section.get("transition"), max_length=300),
                }
            )
        return summaries

    def _rewrite_instruction(
        self,
        *,
        previous_review: dict[str, Any],
        min_words: int,
        max_words: int,
        target_words: int,
    ) -> str:
        previous_count = self._coerce_int(previous_review.get("wordCount"), default=0)
        deficit = max(0, min_words - previous_count)
        compensation = max(180, deficit * 2)
        revised_target = min(max_words, max(target_words, min_words + compensation))
        return (
            "上一篇未通过难度复核，请重写整篇文章，而不是只回复修改说明。"
            f"上一版按服务器统计为 {previous_count} words，最低要求是 {min_words} words。"
            f"下一版请瞄准约 {revised_target} words，并保持在 {min_words}-{max_words} words 内。"
            "如果复核意见指出字数不足，请至少新增一个充分展开的例子、机制解释或反向观点；"
            "保持原目标阅读等级，不要为了补字数而降低词汇、句法或论证复杂度。"
        )

    def _clean_text(self, value: Any, max_length: int) -> str:
        return " ".join(str(value or "").strip().split())[:max_length]

    def _plain_text_paragraphs(self, content: str) -> list[str]:
        text = str(content or "").strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            text = "\n".join(lines).strip()

        blocks = [block for block in text.replace("\r\n", "\n").split("\n\n") if block.strip()]
        if len(blocks) <= 1:
            blocks = [line for line in text.splitlines() if line.strip()]
        return [self._clean_text(block, max_length=12000) for block in blocks if self._clean_text(block, max_length=12000)]

    def _coerce_int(self, value: Any, default: int = 0) -> int:
        try:
            return int(round(float(value)))
        except (TypeError, ValueError):
            return default

    def _unique(self, values: list[str]) -> list[str]:
        unique = []
        seen = set()
        for value in values:
            key = value.lower()
            if value and key not in seen:
                seen.add(key)
                unique.append(value)
        return unique
