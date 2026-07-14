import json
from pathlib import Path

import pytest
import requests

from config.settings import Settings
from models.keyword import KeywordResult, ResearchResult
from services.ollama_service import OllamaServiceError, generate_research_result


def make_settings(max_retries: int = 3) -> Settings:
    return Settings(
        ollama_host="http://localhost:11434",
        ollama_model="llama3",
        ollama_max_retries=max_retries,
        ollama_timeout_seconds=5,
        niche_max_length=100,
        keyword_count_min=1,
        keyword_count_max=50,
        output_dir=Path("output"),
        log_dir=Path("logs"),
        workbook_path=Path("data/Fiverr_Niche_Audit_Workbook.xlsm"),
        workbook_keep_vba=True,
        workbook_backup_directory=Path("output/backups"),
    )


class FakeResponse:
    def __init__(self, json_body=None, status_code=200, raise_json_error=False):
        self._json_body = json_body
        self.status_code = status_code
        self._raise_json_error = raise_json_error

    def json(self):
        if self._raise_json_error:
            raise ValueError("bad json")
        return self._json_body


def keywords_payload(entries):
    return {"response": json.dumps({"keywords": entries})}


def test_generate_research_result_returns_research_result_and_keyword_results(mocker):
    entries = [
        {"keyword": "logo design", "category": "Graphics & Design"},
        {"keyword": "flyer design", "category": "Graphics & Design"},
    ]
    mocker.patch(
        "services.ollama_service.requests.post",
        return_value=FakeResponse(keywords_payload(entries)),
    )

    result = generate_research_result("graphic design", 2, settings=make_settings())

    assert isinstance(result, ResearchResult)
    assert all(isinstance(k, KeywordResult) for k in result.keywords)
    assert result.status == "completed"
    assert result.requested_count == 2
    assert {k.keyword for k in result.keywords} == {"logo design", "flyer design"}
    assert all(k.category == "Graphics & Design" for k in result.keywords)
    assert all(k.source == "ollama" for k in result.keywords)


def test_generate_research_result_dedupes_across_case_and_spacing(mocker):
    entries = [
        {"keyword": "Logo Design", "category": "Graphics"},
        {"keyword": "logo   design", "category": "Graphics"},
    ]
    mocker.patch(
        "services.ollama_service.requests.post",
        return_value=FakeResponse(keywords_payload(entries)),
    )

    result = generate_research_result("graphic design", 5, settings=make_settings(max_retries=1))

    assert len(result.keywords) == 1
    assert result.status == "partial"


def test_generate_research_result_retries_when_below_target(mocker):
    first_attempt = FakeResponse(keywords_payload([{"keyword": "logo design", "category": "A"}]))
    second_attempt = FakeResponse(keywords_payload([{"keyword": "flyer design", "category": "A"}]))
    mocker.patch(
        "services.ollama_service.requests.post",
        side_effect=[first_attempt, second_attempt],
    )

    result = generate_research_result("graphic design", 2, settings=make_settings(max_retries=3))

    assert result.status == "completed"
    assert len(result.keywords) == 2


def test_generate_research_result_stops_after_retry_limit(mocker):
    mocker.patch(
        "services.ollama_service.requests.post",
        return_value=FakeResponse(keywords_payload([{"keyword": "logo design", "category": "A"}])),
    )

    result = generate_research_result("graphic design", 5, settings=make_settings(max_retries=2))

    assert result.status == "partial"
    assert len(result.keywords) == 1
    assert any("attempt" in w.lower() for w in result.warnings)


def test_generate_research_result_handles_ollama_unavailable(mocker):
    mocker.patch(
        "services.ollama_service.requests.post",
        side_effect=requests.exceptions.ConnectionError("refused"),
    )

    result = generate_research_result("niche", 3, settings=make_settings(max_retries=1))

    assert result.status == "failed"
    assert result.keywords == []
    assert any("unavailable" in w.lower() for w in result.warnings)


def test_generate_research_result_handles_model_missing(mocker):
    mocker.patch(
        "services.ollama_service.requests.post",
        return_value=FakeResponse(status_code=404),
    )

    result = generate_research_result("niche", 3, settings=make_settings(max_retries=1))

    assert result.status == "failed"
    assert any("missing" in w.lower() for w in result.warnings)


def test_generate_research_result_handles_timeout(mocker):
    mocker.patch(
        "services.ollama_service.requests.post",
        side_effect=requests.exceptions.Timeout("timed out"),
    )

    result = generate_research_result("niche", 3, settings=make_settings(max_retries=1))

    assert result.status == "failed"
    assert any("timed out" in w.lower() for w in result.warnings)


def test_generate_research_result_handles_invalid_json(mocker):
    mocker.patch(
        "services.ollama_service.requests.post",
        return_value=FakeResponse({"response": "not json"}),
    )

    result = generate_research_result("niche", 3, settings=make_settings(max_retries=1))

    assert result.status == "failed"
    assert any("not valid json" in w.lower() for w in result.warnings)


def test_generate_research_result_handles_empty_output(mocker):
    mocker.patch(
        "services.ollama_service.requests.post",
        return_value=FakeResponse(keywords_payload([])),
    )

    result = generate_research_result("niche", 3, settings=make_settings(max_retries=1))

    assert result.status == "failed"
    assert any("empty" in w.lower() for w in result.warnings)


def test_generate_research_result_handles_http_error(mocker):
    mocker.patch(
        "services.ollama_service.requests.post",
        return_value=FakeResponse({"response": "[]"}, status_code=500),
    )

    result = generate_research_result("niche", 3, settings=make_settings(max_retries=1))

    assert result.status == "failed"
    assert any("status 500" in w.lower() for w in result.warnings)


def test_generate_research_result_strips_markdown_fence(mocker):
    entries = [{"keyword": "logo design", "category": "Graphics"}]
    fenced_response = "```json\n" + json.dumps({"keywords": entries}) + "\n```"
    mocker.patch(
        "services.ollama_service.requests.post",
        return_value=FakeResponse({"response": fenced_response}),
    )

    result = generate_research_result("graphic design", 1, settings=make_settings(max_retries=1))

    assert result.status == "completed"
    assert result.keywords[0].keyword == "logo design"


def test_generate_research_result_handles_incomplete_result(mocker):
    entries = [{"keyword": "logo design", "category": "A"}]
    mocker.patch(
        "services.ollama_service.requests.post",
        return_value=FakeResponse(keywords_payload(entries)),
    )

    result = generate_research_result("niche", 4, settings=make_settings(max_retries=1))

    assert result.status == "partial"
    assert len(result.keywords) == 1
    assert result.requested_count == 4
