from math import isfinite
from time import perf_counter
from typing import Any

import httpx

from sentineliq.decision.contracts import (
    ChoiceDecision,
    DecisionProvider,
    DecisionUsage,
    ProbabilityDecision,
    ScoreDecision,
)

DEFAULT_JEV_BASE_URL = "https://api.typesafe.ai"
DEFAULT_JEV_MODEL = "jev-latest"


class JevDecisionError(RuntimeError):
    pass


class JevDecisionProvider(DecisionProvider):
    def __init__(
        self,
        *,
        api_key: str,
        model: str = DEFAULT_JEV_MODEL,
        base_url: str = DEFAULT_JEV_BASE_URL,
        timeout_seconds: float = 10.0,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Jev API key cannot be empty")

        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")

        self._api_key = api_key.strip()
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds

    def choose(
        self,
        *,
        state: object,
        instructions: str,
        choices: dict[str, str],
    ) -> ChoiceDecision:
        if not choices:
            raise ValueError("choices cannot be empty")

        started = perf_counter()

        payload = self._request(
            state=state,
            questions={
                "decision": {
                    "type": "choice",
                    "instructions": instructions,
                    "criteria": choices,
                }
            },
        )

        answer = self._answer(
            payload,
            name="decision",
            expected_type="choice",
        )

        choice = answer.get("choice")

        if not isinstance(choice, str):
            raise JevDecisionError("Jev returned invalid choice")

        confidence = self._number(
            answer.get("confidence"),
            "confidence",
        )

        probabilities = self._probabilities(
            answer.get("probabilities"),
        )

        return ChoiceDecision(
            choice=choice,
            confidence=confidence,
            probabilities=probabilities,
            usage=self._usage(payload, started),
        )

    def score(
        self,
        *,
        state: object,
        instructions: str,
        levels: list[str],
    ) -> ScoreDecision:
        if not levels:
            raise ValueError("levels cannot be empty")

        started = perf_counter()

        payload = self._request(
            state=state,
            questions={
                "decision": {
                    "type": "score",
                    "instructions": instructions,
                    "criteria": levels,
                }
            },
        )

        answer = self._answer(
            payload,
            name="decision",
            expected_type="score",
        )

        return ScoreDecision(
            score=self._number(answer.get("score"), "score"),
            confidence=self._number(
                answer.get("confidence"),
                "confidence",
            ),
            probabilities=self._probabilities(
                answer.get("probabilities"),
            ),
            usage=self._usage(payload, started),
        )

    def probability(
        self,
        *,
        state: object,
        instructions: str,
        true_description: str | None = None,
        false_description: str | None = None,
    ) -> ProbabilityDecision:
        criteria: dict[str, str] = {}

        if true_description is not None:
            criteria["true"] = true_description

        if false_description is not None:
            criteria["false"] = false_description

        question: dict[str, object] = {
            "type": "noul",
            "instructions": instructions,
        }

        if criteria:
            question["criteria"] = criteria

        started = perf_counter()

        payload = self._request(
            state=state,
            questions={"decision": question},
        )

        answer = self._answer(
            payload,
            name="decision",
            expected_type="noul",
        )

        probability = self._number(
            answer.get("noul"),
            "probability",
        )

        if not 0.0 <= probability <= 1.0:
            raise JevDecisionError("Jev probability is outside the valid range")

        return ProbabilityDecision(
            probability=probability,
            usage=self._usage(payload, started),
        )

    def _request(
        self,
        *,
        state: object,
        questions: dict[str, object],
    ) -> dict[str, Any]:
        try:
            response = httpx.post(
                f"{self._base_url}/v1/systemone",
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "state": state,
                    "model": self._model,
                    "questions": questions,
                },
                timeout=self._timeout_seconds,
            )

            response.raise_for_status()

        except httpx.HTTPStatusError as exc:
            raise JevDecisionError(
                f"Jev request failed with HTTP {exc.response.status_code}"
            ) from exc

        except httpx.TimeoutException as exc:
            raise JevDecisionError("Jev request timed out") from exc

        except httpx.RequestError as exc:
            raise JevDecisionError("Jev request failed") from exc

        try:
            payload = response.json()

        except ValueError as exc:
            raise JevDecisionError("Jev returned invalid JSON") from exc

        if not isinstance(payload, dict):
            raise JevDecisionError("Jev returned invalid response")

        return payload

    @staticmethod
    def _answer(
        payload: dict[str, Any],
        *,
        name: str,
        expected_type: str,
    ) -> dict[str, Any]:
        answers = payload.get("answers")

        if not isinstance(answers, dict):
            raise JevDecisionError("Jev response has no answers")

        answer = answers.get(name)

        if not isinstance(answer, dict):
            raise JevDecisionError("Jev response is missing decision")

        if answer.get("type") != expected_type:
            raise JevDecisionError("Jev returned unexpected decision type")

        return answer

    @staticmethod
    def _number(
        value: Any,
        field: str,
    ) -> float:
        if isinstance(value, bool):
            raise JevDecisionError(f"Jev returned invalid {field}")

        if not isinstance(value, (int, float)):
            raise JevDecisionError(f"Jev returned invalid {field}")

        try:
            parsed = float(value)

        except (OverflowError, ValueError) as exc:
            raise JevDecisionError(f"Jev returned invalid {field}") from exc

        if not isfinite(parsed):
            raise JevDecisionError(f"Jev returned non-finite {field}")

        return parsed

    @classmethod
    def _probabilities(
        cls,
        values: Any,
    ) -> dict[str, float]:
        if not isinstance(values, dict):
            raise JevDecisionError("Jev returned invalid probabilities")

        parsed: dict[str, float] = {}

        for key, value in values.items():
            probability = cls._number(
                value,
                "distribution probability",
            )

            if not 0.0 <= probability <= 1.0:
                raise JevDecisionError("Jev returned out-of-range probability")

            parsed[str(key)] = probability

        return parsed

    @staticmethod
    def _token_count(
        value: Any,
    ) -> int | None:
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value

        return None

    def _usage(
        self,
        payload: dict[str, Any],
        started: float,
    ) -> DecisionUsage:
        usage = payload.get("usage")

        if not isinstance(usage, dict):
            usage = {}

        model = payload.get("model")

        return DecisionUsage(
            model=model if isinstance(model, str) else None,
            input_tokens=self._token_count(
                usage.get(
                    "input_tokens",
                    usage.get("prompt_tokens"),
                )
            ),
            output_tokens=self._token_count(
                usage.get(
                    "output_tokens",
                    usage.get("completion_tokens"),
                )
            ),
            latency_ms=(perf_counter() - started) * 1000.0,
        )
