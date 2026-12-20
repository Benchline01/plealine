from dataclasses import asdict
from time import perf_counter

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..core.access import Principal
from ..core.security import current_user
from ..ingest.parsers import AUDIO_TYPES, extension
from ..services import search, voice_client
from ..services.llm import AnswerServiceError
from .documents import read_upload

router = APIRouter(prefix="/v1", tags=["ask"])


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    matter_id: str | None = None
    session_id: str | None = None


def _timed_result(result: search.AskResult, started: float) -> dict:
    return {**asdict(result), "runtime_ms": round((perf_counter() - started) * 1000, 1)}


@router.post("/ask")
def ask(body: AskIn, user: Principal = Depends(current_user)):
    started = perf_counter()
    try:
        result = search.ask(user, body.question, body.matter_id or None, session_id=body.session_id or None)
        return _timed_result(result, started)
    except AnswerServiceError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/ask/voice")
async def ask_by_voice(audio: UploadFile = File(...), matter_id: str | None = Form(None),
                       session_id: str | None = Form(None), user: Principal = Depends(current_user)):
    """Ask by voice: the question is transcribed, then answered exactly like a typed one.
    Who is asking comes from the login, never from the voice."""
    if extension(audio.filename or "") not in AUDIO_TYPES:
        raise HTTPException(415, "Unsupported audio type")
    if matter_id and not user.can_see_matter(matter_id):
        raise HTTPException(403, "You don't have access to that matter.")
    data = await read_upload(audio)
    try:
        question = await run_in_threadpool(voice_client.transcribe_question, audio.filename or "question.webm", data)
    except voice_client.VoiceServiceError as exc:
        raise HTTPException(503, str(exc))
    if not question:
        raise HTTPException(422, "Couldn't hear a question in that recording")
    if not 2 <= len(question) <= 2000:
        raise HTTPException(422, "Keep the spoken question between 2 and 2000 characters.")
    result = await run_in_threadpool(ask, AskIn(question=question, matter_id=matter_id, session_id=session_id), user)
    return {"question": question, **result}
