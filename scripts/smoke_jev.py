import os
from time import perf_counter
from unittest.mock import patch

import httpx
from dotenv import load_dotenv

from sentineliq.decision import JevDecisionProvider


def main() -> None:
    load_dotenv(override=True)

    api_key = os.environ["SENTINELIQ_JEV_API_KEY"].strip()

    state = {
        "query": (
            "Investigate whether the production payment "
            "system complies with the MFA policy."
        ),
    }

    instructions = (
        "Select the appropriate enterprise retrieval path. "
        "Choose based on complexity and evidence requirements."
    )

    choices = {
        "fast": "Pure conversational acknowledgement.",
        "normal": "Standard factual knowledge retrieval.",
        "deep": "Complex investigation requiring multiple sources.",
    }

    expected_payload = {
        "model": "jev-latest",
        "state": state,
        "questions": {
            "decision": {
                "type": "choice",
                "instructions": instructions,
                "criteria": choices,
            },
        },
    }

    expected_headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    original_post = httpx.post

    print("=== TEST 1: DIRECT REST ===")

    response = original_post(
        "https://api.typesafe.ai/v1/systemone",
        headers=expected_headers,
        json=expected_payload,
        timeout=30.0,
    )

    print("Status:", response.status_code)
    print("Response:", repr(response.text))

    print("\n=== TEST 2: SENTINELIQ PROVIDER ===")

    def traced_post(url, **kwargs):
        print("URL:", url)
        print("Payload matches:", kwargs.get("json") == expected_payload)
        print("Headers match:", kwargs.get("headers") == expected_headers)
        print("Timeout:", kwargs.get("timeout"))

        print("Actual payload:", kwargs.get("json"))

        result = original_post(url, **kwargs)

        print("Provider HTTP status:", result.status_code)
        print("Provider response:", repr(result.text))
        print("Cloudflare Ray:", result.headers.get("cf-ray"))

        return result

    provider = JevDecisionProvider(
        api_key=api_key,
        model="jev-latest",
        timeout_seconds=30.0,
    )

    started = perf_counter()

    with patch(
        "sentineliq.decision.jev.httpx.post",
        side_effect=traced_post,
    ):
        decision = provider.choose(
            state=state,
            instructions=instructions,
            choices=choices,
        )

    latency_ms = (perf_counter() - started) * 1000

    print("\n=== FINAL RESULT ===")
    print("Jev API connection: SUCCESS")
    print("Selected route:", decision.choice)
    print("Confidence:", decision.confidence)
    print("Probabilities:", decision.probabilities)
    print(f"Decision latency: {latency_ms:.2f} ms")


if __name__ == "__main__":
    main()
    