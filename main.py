import json
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, StringConstraints

from build_index import PROJECT_DIR
from generation import (
    UNKNOWN_ANSWER,
    GenerationError,
    ModelSettings,
    generate_answer,
    get_model_settings,
    stream_answer,
)
from search import index_store, search

app = FastAPI(title="企业知识问答助手")
logger = logging.getLogger(__name__)
QueryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
TopK = Annotated[int, Field(ge=1, le=10)]
Settings = Annotated[ModelSettings, Depends(get_model_settings)]


class SearchQuery(BaseModel):
    q: QueryText
    top_k: TopK = 3


class AskRequest(BaseModel):
    question: QueryText
    top_k: TopK = 3


class SearchResult(BaseModel):
    id: str
    source: str
    heading: str
    text: str
    score: float


class Source(SearchResult):
    number: int


class AskResponse(BaseModel):
    answer: str | None
    sources: list[Source]
    mode: Literal["generated", "retrieval_only", "no_match"]


@app.get("/")
def read_root():
    return {"message": "知识库问答服务"}


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/demo", response_class=FileResponse)
def demo():
    return FileResponse(PROJECT_DIR / "demo.html", media_type="text/html")


@app.get("/search")
def search_endpoint(query: Annotated[SearchQuery, Query()]) -> dict[str, list[SearchResult]]:
    return {"results": search(query.q, query.top_k)}


def numbered_sources(request: AskRequest) -> list[dict]:
    return [
        {"number": number, **result}
        for number, result in enumerate(search(request.question, request.top_k), start=1)
    ]


@app.post("/ask", response_model=AskResponse)
async def ask(request: AskRequest, settings: Settings):
    sources = numbered_sources(request)
    if not sources:
        return {"answer": UNKNOWN_ANSWER, "sources": sources, "mode": "no_match"}
    if not settings.api_key:
        return {"answer": None, "sources": sources, "mode": "retrieval_only"}

    try:
        answer = await generate_answer(settings, request.question, sources)
    except GenerationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"answer": answer, "sources": sources, "mode": "generated"}


def event(name: str, payload: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def answer_events(request: AskRequest, settings: ModelSettings) -> AsyncIterator[str]:
    sources = numbered_sources(request)
    yield event("sources", {"sources": sources})

    if not sources:
        yield event("delta", {"text": UNKNOWN_ANSWER})
        yield event("done", {"mode": "no_match"})
        return
    if not settings.api_key:
        yield event("done", {"mode": "retrieval_only"})
        return

    try:
        async with aclosing(stream_answer(settings, request.question, sources)) as stream:
            async for text in stream:
                yield event("delta", {"text": text})
    except GenerationError as exc:
        yield event("error", {"detail": str(exc), "status_code": exc.status_code})
        return
    yield event("done", {"mode": "generated"})


class EventStreamResponse(StreamingResponse):
    media_type = "text/event-stream"


@app.post("/ask/stream", response_class=EventStreamResponse)
async def ask_stream(request: AskRequest, settings: Settings):
    return EventStreamResponse(
        answer_events(request, settings),
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/admin/reindex")
def reindex(request: Request) -> dict[str, int]:
    origin = request.headers.get("origin")
    if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
        raise HTTPException(status_code=403, detail="索引重建仅允许本机调用。")
    if origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(status_code=403, detail="索引重建仅允许同源调用。")

    try:
        return index_store.reindex()
    except (OSError, ValueError) as exc:
        logger.exception("索引重建失败")
        raise HTTPException(status_code=500, detail="索引重建失败，仍在使用上一次成功的索引。") from exc
