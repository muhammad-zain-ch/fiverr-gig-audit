import json
import re

import requests

from config.settings import Settings, load_settings
from models.keyword import KeywordResult, ResearchResult
from services.keyword_validator import validate_and_normalize_keywords

_PROMPT_TEMPLATE = (
    "Generate {count} Fiverr search keywords related to the niche \"{niche}\". "
    "{exclusion_clause}"
    'Return ONLY a JSON object in this exact shape, with no explanation, '
    'no markdown, and no extra text: '
    '{{"keywords": [{{"keyword": "example keyword", "category": "Example Category"}}]}}'
)


class OllamaServiceError(Exception):
    pass


_MARKDOWN_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def _strip_markdown_fence(raw_response: str) -> str:
    return _MARKDOWN_FENCE_RE.sub("", raw_response).strip()


def _build_prompt(niche: str, count: int, exclude_keywords: list[str]) -> str:
    exclusion_clause = ""
    if exclude_keywords:
        joined = ", ".join(exclude_keywords)
        exclusion_clause = f"Do not repeat these already-found keywords: {joined}. "
    return _PROMPT_TEMPLATE.format(niche=niche, count=count, exclusion_clause=exclusion_clause)


def _call_ollama(prompt: str, settings: Settings) -> str:
    try:
        response = requests.post(
            f"{settings.ollama_host}/api/generate",
            json={
                "model": settings.ollama_model,
                "prompt": prompt,
                "stream": False,
                "format": "json",
            },
            timeout=settings.ollama_timeout_seconds,
        )
    except requests.exceptions.Timeout as exc:
        raise OllamaServiceError(f"Ollama request timed out: {exc}") from exc
    except requests.exceptions.ConnectionError as exc:
        raise OllamaServiceError(f"Ollama is unavailable: {exc}") from exc
    except requests.RequestException as exc:
        raise OllamaServiceError(f"Ollama request failed: {exc}") from exc

    if response.status_code == 404:
        raise OllamaServiceError(f"Ollama model '{settings.ollama_model}' is missing")
    if response.status_code >= 400:
        raise OllamaServiceError(f"Ollama request failed with status {response.status_code}")

    try:
        response_body = response.json()
    except ValueError as exc:
        raise OllamaServiceError(f"Ollama response was not valid JSON: {exc}") from exc

    return response_body.get("response", "")


def _parse_keyword_entries(raw_response: str) -> list[dict]:
    if not raw_response or not raw_response.strip():
        raise OllamaServiceError("Ollama returned empty output")

    cleaned_response = _strip_markdown_fence(raw_response)
    if not cleaned_response:
        raise OllamaServiceError("Ollama returned empty output")

    try:
        parsed = json.loads(cleaned_response)
    except json.JSONDecodeError as exc:
        raise OllamaServiceError(f"Ollama response was not valid JSON: {exc}") from exc

    if not isinstance(parsed, dict) or "keywords" not in parsed:
        raise OllamaServiceError("Ollama response JSON was missing the 'keywords' field")

    entries = parsed["keywords"]
    if not isinstance(entries, list):
        raise OllamaServiceError("Ollama response 'keywords' field was not a list")
    if not entries:
        raise OllamaServiceError("Ollama returned empty output")

    return entries


def generate_research_result(
    niche: str, target_count: int, settings: Settings | None = None
) -> ResearchResult:
    settings = settings or load_settings()

    keyword_results: list[KeywordResult] = []
    warnings: list[str] = []
    seen_normalized: set[str] = set()

    attempts = 0
    max_attempts = max(settings.ollama_max_retries, 1)

    while len(keyword_results) < target_count and attempts < max_attempts:
        attempts += 1
        remaining = target_count - len(keyword_results)
        already_found = [result.keyword for result in keyword_results]
        prompt = _build_prompt(niche, remaining, already_found)

        try:
            raw_response = _call_ollama(prompt, settings)
            entries = _parse_keyword_entries(raw_response)
        except OllamaServiceError as exc:
            warnings.append(f"Attempt {attempts}: {exc}")
            continue

        raw_keywords = [
            entry.get("keyword") for entry in entries if isinstance(entry, dict)
        ]
        categories_by_raw = {
            entry.get("keyword"): entry.get("category")
            for entry in entries
            if isinstance(entry, dict)
        }

        validated_keywords, validation_warnings = validate_and_normalize_keywords(raw_keywords)
        warnings.extend(f"Attempt {attempts}: {warning}" for warning in validation_warnings)

        for validated in validated_keywords:
            if validated.normalized_keyword in seen_normalized:
                continue
            seen_normalized.add(validated.normalized_keyword)

            category = categories_by_raw.get(validated.display_keyword)
            keyword_results.append(
                KeywordResult(
                    keyword=validated.display_keyword,
                    normalized_keyword=validated.normalized_keyword,
                    category=category,
                    source="ollama",
                    seed_query=niche,
                )
            )

    if len(keyword_results) >= target_count:
        status = "completed"
    elif keyword_results:
        status = "partial"
        warnings.append(
            f"Only {len(keyword_results)} of {target_count} requested keywords were generated "
            f"after {attempts} attempt(s)"
        )
    else:
        status = "failed"
        warnings.append(f"No valid keywords were generated after {attempts} attempt(s)")

    return ResearchResult(
        niche=niche,
        requested_count=target_count,
        keywords=keyword_results,
        category_hints=[],
        status=status,
        warnings=warnings,
    )


def run_manual_live_test() -> None:
    """Optional manual smoke test against a real Ollama instance.

    Not run automatically. Invoke directly:
        .venv/bin/python -m services.ollama_service
    """
    result = generate_research_result(niche="graphic design", target_count=5)
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    run_manual_live_test()
