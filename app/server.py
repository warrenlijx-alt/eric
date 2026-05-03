from __future__ import annotations

from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Lock, Thread
import time
from urllib.parse import urlparse
import uuid

try:
    from .article_generation import ArticleGenerationError, ArticleGenerationService
    from .dictionary import DictionaryLookupError, DictionaryLookupService
    from .env import load_env_file
    from .placement import PlacementTestService, load_placement_questions
    from .recommendation import RecommendationService, load_articles
    from .storage import LearningStorage
except ImportError:
    from article_generation import ArticleGenerationError, ArticleGenerationService
    from dictionary import DictionaryLookupError, DictionaryLookupService
    from env import load_env_file
    from placement import PlacementTestService, load_placement_questions
    from recommendation import RecommendationService, load_articles
    from storage import LearningStorage


ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
DEFAULT_PORT = 8000

load_env_file(ROOT_DIR / ".env")

ARTICLE_JOB_TTL_SECONDS = int(os.environ.get("ARTICLE_GENERATION_JOB_TTL_SECONDS", str(30 * 60)))


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


class ArticleGenerationJobStore:
    def __init__(self, ttl_seconds: int = ARTICLE_JOB_TTL_SECONDS) -> None:
        self._ttl_seconds = ttl_seconds
        self._jobs: dict[str, dict] = {}
        self._lock = Lock()

    def create(self, level: str, topic: str | None) -> dict:
        self._cleanup()
        job_id = uuid.uuid4().hex
        now = time.time()
        job = {
            "jobId": job_id,
            "status": "queued",
            "stage": "queued",
            "message": "文章生成任务已进入后台队列",
            "level": level,
            "topic": topic,
            "current": 0,
            "total": 1,
            "progress": 0,
            "createdAt": now,
            "updatedAt": now,
            "items": [],
            "error": "",
        }
        with self._lock:
            self._jobs[job_id] = job
        return self.public(job_id) or job

    def update(self, job_id: str, **updates) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            job.update(updates)
            job["updatedAt"] = time.time()
            return dict(job)

    def public(self, job_id: str) -> dict | None:
        self._cleanup()
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            payload = dict(job)
        now = time.time()
        payload["elapsedSeconds"] = round(now - float(payload.get("createdAt") or now))
        payload["maxBackgroundSeconds"] = self._ttl_seconds
        return payload

    def _cleanup(self) -> None:
        now = time.time()
        with self._lock:
            expired_ids = [
                job_id
                for job_id, job in self._jobs.items()
                if now - float(job.get("updatedAt") or now) > self._ttl_seconds
            ]
            for job_id in expired_ids:
                del self._jobs[job_id]


class ReadingAppHandler(SimpleHTTPRequestHandler):
    service = RecommendationService(load_articles())
    article_generation_service = ArticleGenerationService()
    article_generation_jobs = ArticleGenerationJobStore()
    placement_service = PlacementTestService(load_placement_questions())
    dictionary_service = DictionaryLookupService()
    storage = LearningStorage()

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def do_GET(self) -> None:
        parsed_url = urlparse(self.path)
        path = parsed_url.path

        if path == "/api/meta":
            provider = self.placement_service.provider_metadata()
            article_provider = self.article_generation_service.provider_metadata()
            self._write_json(
                {
                    "levels": self.service.levels(),
                    "topics": self.service.topics(),
                    "defaultLevel": "R1",
                    "provider": {
                        **provider,
                        "message": (
                            f"{provider['message']} {article_provider['message']}"
                        ),
                    },
                    "articleProvider": article_provider,
                    "articleGeneration": {
                        "backgroundMaxSeconds": ARTICLE_JOB_TTL_SECONDS,
                        "progressEndpoint": "/api/article-generation-jobs/{jobId}",
                    },
                }
            )
            return

        if path == "/api/placement-test":
            self._write_json(self.placement_service.questions())
            return

        if path == "/api/dictionary":
            query_params = self._parse_query_params(parsed_url.query)
            word = query_params.get("word") or ""
            try:
                result = self.dictionary_service.lookup(word)
                self.storage.save_lookup(result)
                self._write_json(result)
            except ValueError:
                self._write_json({"error": "Word is required."}, status=HTTPStatus.BAD_REQUEST)
            except DictionaryLookupError:
                self._write_json({"error": "Dictionary service is unavailable."}, status=HTTPStatus.BAD_GATEWAY)
            return

        if path == "/api/reading-history":
            self._write_json(self.storage.reading_overview())
            return

        if path == "/api/vocabulary":
            self._write_json({"items": self.storage.list_vocabulary()})
            return

        if path == "/api/vocabulary-analysis":
            self._write_json({"items": self.storage.vocabulary_analysis()})
            return

        if path == "/api/vocabulary-exercise":
            self._write_json({"items": self.storage.vocabulary_exercise(limit=10)})
            return

        if path.startswith("/api/articles/"):
            article_id = path.removeprefix("/api/articles/")
            article = self.service.get_article(article_id)
            if not article:
                self._write_json({"error": "Article not found."}, status=HTTPStatus.NOT_FOUND)
                return
            self._write_json(article.to_detail())
            return

        if path.startswith("/api/article-generation-jobs/"):
            job_id = path.removeprefix("/api/article-generation-jobs/")
            payload = self.article_generation_jobs.public(job_id)
            if not payload:
                self._write_json({"error": "Article generation job not found."}, status=HTTPStatus.NOT_FOUND)
                return
            self._write_json(payload)
            return

        if path == "/":
            self.path = "/index.html"
        else:
            self.path = path

        super().do_GET()

    def do_POST(self) -> None:
        parsed_url = urlparse(self.path)

        if parsed_url.path == "/api/reading-history":
            body = self._read_json_body()
            article_id = str(body.get("articleId") or "")
            article = self.service.get_article(article_id)
            if not article:
                self._write_json({"error": "Article not found."}, status=HTTPStatus.NOT_FOUND)
                return
            self._write_json(self.storage.save_reading_history(article.to_detail()))
            return

        if parsed_url.path == "/api/reading-status":
            body = self._read_json_body()
            article_id = str(body.get("articleId") or "")
            article = self.service.get_article(article_id)
            if not article:
                self._write_json({"error": "Article not found."}, status=HTTPStatus.NOT_FOUND)
                return
            favorite = body.get("favorite") if "favorite" in body else None
            read_later = body.get("readLater") if "readLater" in body else None
            self._write_json(
                self.storage.save_reading_status(
                    article.to_detail(),
                    favorite=bool(favorite) if favorite is not None else None,
                    read_later=bool(read_later) if read_later is not None else None,
                )
            )
            return

        if parsed_url.path == "/api/placement-test/score":
            body = self._read_json_body()
            answers = body.get("answers") or []
            if not isinstance(answers, list):
                self._write_json({"error": "Answers must be a list."}, status=HTTPStatus.BAD_REQUEST)
                return
            self._write_json(self.placement_service.score(answers))
            return

        if parsed_url.path == "/api/placement-test/start":
            self._write_json(self.placement_service.start_session())
            return

        if parsed_url.path == "/api/placement-test/answer":
            body = self._read_json_body()
            try:
                payload = self.placement_service.answer(
                    session_id=str(body.get("sessionId") or ""),
                    question_id=str(body.get("questionId") or ""),
                    selected_option=str(body.get("selectedOption") or ""),
                )
            except ValueError as error:
                self._write_json({"error": str(error)}, status=HTTPStatus.BAD_REQUEST)
                return
            self._write_json(payload)
            return

        if parsed_url.path != "/api/recommendations":
            self._write_json({"error": "Unsupported endpoint."}, status=HTTPStatus.NOT_FOUND)
            return

        body = self._read_json_body()
        level = str(body.get("level") or "R1")
        topic = body.get("topic")
        if body.get("background") is True or body.get("async") is True:
            payload = self._start_article_generation_job(level=level, topic=topic)
            self._write_json(payload, status=HTTPStatus.ACCEPTED)
            return

        try:
            article = self.article_generation_service.generate(level=level, topic=topic)
        except ArticleGenerationError as error:
            self._write_json({"error": str(error)}, status=HTTPStatus.BAD_GATEWAY)
            return

        self.service.save_article(article)
        card = article.to_card(
            reason="LLM 已生成文章，并在返回前完成难度复核。",
            score=100,
        )
        self._write_json({"items": [card], "generated": True})

    def _start_article_generation_job(self, level: str, topic: str | None) -> dict:
        job = self.article_generation_jobs.create(level=level, topic=topic)
        job_id = job["jobId"]
        handler = type(self)

        def progress(update: dict) -> None:
            handler.article_generation_jobs.update(
                job_id,
                status="running",
                stage=update.get("stage") or "running",
                message=update.get("message") or "正在生成文章",
                current=update.get("current", 0),
                total=update.get("total", 1),
                progress=update.get("progress", 0),
                section=update.get("section"),
                sections=update.get("sections"),
            )

        def run() -> None:
            handler.article_generation_jobs.update(
                job_id,
                status="running",
                stage="starting",
                message="后台任务已启动，正在连接 LLM",
                progress=1,
            )
            try:
                article = handler.article_generation_service.generate(
                    level=level,
                    topic=topic,
                    progress_callback=progress,
                )
                handler.service.save_article(article)
                card = article.to_card(
                    reason="LLM 已生成文章，并在返回前完成难度复核。",
                    score=100,
                )
                handler.article_generation_jobs.update(
                    job_id,
                    status="succeeded",
                    stage="completed",
                    message="文章生成完成，难度复核已通过",
                    progress=100,
                    current=1,
                    total=1,
                    items=[card],
                    articleId=article.id,
                )
            except ArticleGenerationError as error:
                handler.article_generation_jobs.update(
                    job_id,
                    status="failed",
                    stage="failed",
                    message="文章生成失败",
                    error=str(error),
                    progress=100,
                )

        Thread(target=run, daemon=True).start()
        return self.article_generation_jobs.public(job_id) or job

    def _read_json_body(self) -> dict:
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_length = 0

        if content_length <= 0:
            return {}

        raw_body = self.rfile.read(content_length)
        try:
            return json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def _parse_query_params(self, query: str) -> dict[str, str]:
        params = {}
        for item in query.split("&"):
            if not item:
                continue
            key, _, value = item.partition("=")
            params[key] = value.replace("+", " ")
        return {key: self._url_decode(value) for key, value in params.items()}

    def _url_decode(self, value: str) -> str:
        from urllib.parse import unquote

        return unquote(value)

    def _write_json(self, payload: dict, status: HTTPStatus = HTTPStatus.OK) -> None:
        response = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status.value)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)


def main() -> None:
    port = int(os.environ.get("PORT", DEFAULT_PORT))
    server = ReusableThreadingHTTPServer(("127.0.0.1", port), ReadingAppHandler)
    print(f"Reading app running at http://127.0.0.1:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
