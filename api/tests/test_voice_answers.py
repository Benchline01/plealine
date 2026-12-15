"""Voice questions use the same permission-filtered search and answering client."""
from unittest.mock import Mock, patch

import httpx
import pytest

from app.services.llm import AnswerServiceError, OpenAICompatibleWriter, Source, normalize_citations


def test_groq_citation_formats_are_normalized_without_changing_numbers():
    assert normalize_citations("Eight days【1】. Policy [Source: 2] and [2, 3].") == "Eight days[1]. Policy [2] and [2][3]."


def test_unicode_citations_resolve_to_permitted_sources(client, as_user):
    writer = Mock()
    writer.answer.return_value = "Staff earn 21 days of paid leave【1】."
    with patch("app.services.search.get_writer", return_value=writer):
        response = client.post("/v1/ask", headers=as_user("priya@demo.law"),
                               json={"question": "How many days of earned leave do staff get?"})
    result = response.json()
    assert response.status_code == 200 and not result["refused"]
    assert "[1]" in result["answer"]
    assert result["citations"][0]["title"] == "Firm leave policy"


def test_invalid_unicode_citation_does_not_invent_a_source(client, as_user):
    writer = Mock()
    writer.answer.return_value = "An unsupported answer【999】."
    with patch("app.services.search.get_writer", return_value=writer):
        response = client.post("/v1/ask", headers=as_user("priya@demo.law"),
                               json={"question": "How many days of earned leave do staff get?"})
    assert response.json()["refused"] and not response.json()["citations"]


def test_groq_uses_configured_model_and_only_supplied_sources():
    response = Mock()
    response.json.return_value = {"choices": [{"message": {"content": "Eight days. [1]"}}]}
    writer = OpenAICompatibleWriter("https://api.groq.com/openai/v1", "test-only-key", "openai/gpt-oss-120b")
    with patch("app.services.llm.httpx.post", return_value=response) as post:
        assert writer.answer("How much sick leave?", [Source(1, "Firm policy", "Eight days.")]) == "Eight days. [1]"
    args = post.call_args
    assert args.args[0] == "https://api.groq.com/openai/v1/chat/completions"
    assert args.kwargs["json"]["model"] == "openai/gpt-oss-120b"
    assert args.kwargs["headers"]["Authorization"] == "Bearer test-only-key"
    assert "Eight days." in args.kwargs["json"]["messages"][1]["content"]


def test_provider_failure_does_not_expose_details():
    writer = OpenAICompatibleWriter("https://api.groq.com/openai/v1", "secret", "model")
    with patch("app.services.llm.httpx.post", side_effect=httpx.ConnectError("secret upstream details")):
        with pytest.raises(AnswerServiceError, match="answering service is unavailable") as error:
            writer.answer("Question", [])
    assert "secret" not in str(error.value)


def test_empty_provider_answer_is_a_service_error():
    response = Mock()
    response.json.return_value = {"choices": [{"message": {"content": None}}]}
    with patch("app.services.llm.httpx.post", return_value=response):
        with pytest.raises(AnswerServiceError):
            OpenAICompatibleWriter("http://model", "", "model").answer("Question", [])


def test_voice_question_returns_transcript_and_cited_answer(client, as_user):
    with patch("app.routes.ask.voice_client.transcribe_question", return_value="How many days of earned leave do staff get?"):
        result = client.post("/v1/ask/voice", headers=as_user("priya@demo.law"),
                             files={"audio": ("question.wav", b"audio", "audio/wav")})
    assert result.status_code == 200, result.text
    assert result.json()["question"].startswith("How many")
    assert not result.json()["refused"]
    assert result.json()["citations"]


def test_voice_question_cannot_bypass_matter_permissions(client, as_user, seeded):
    with patch("app.routes.ask.voice_client.transcribe_question") as transcribe:
        result = client.post("/v1/ask/voice", headers=as_user("priya@demo.law"),
                             data={"matter_id": seeded["KAP-2026-01"]},
                             files={"audio": ("question.wav", b"audio", "audio/wav")})
    assert result.status_code == 403
    transcribe.assert_not_called()


def test_voice_empty_upload_and_silence_are_rejected(client, as_user):
    headers = as_user("priya@demo.law")
    result = client.post("/v1/ask/voice", headers=headers, files={"audio": ("question.wav", b"", "audio/wav")})
    assert result.status_code == 422
    with patch("app.routes.ask.voice_client.transcribe_question", return_value=""):
        result = client.post("/v1/ask/voice", headers=headers, files={"audio": ("question.wav", b"audio", "audio/wav")})
    assert result.status_code == 422


def test_voice_answer_provider_outage_returns_clear_error(client, as_user):
    with patch("app.routes.ask.voice_client.transcribe_question", return_value="How many days of earned leave?"), \
         patch("app.routes.ask.search.ask", side_effect=AnswerServiceError("The answering service is unavailable.")):
        result = client.post("/v1/ask/voice", headers=as_user("priya@demo.law"),
                             files={"audio": ("question.wav", b"audio", "audio/wav")})
    assert result.status_code == 503
    assert "answering service" in result.json()["detail"]
