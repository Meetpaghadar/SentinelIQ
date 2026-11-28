import json
from importlib.metadata import version

import httpx
import httpx2

from sentineliq.config import get_settings


def main() -> None:
    settings = get_settings()

    key = (settings.jev_api_key or "").strip()

    if not key:
        raise RuntimeError("Jev API key is missing")

    base_url = "https://api.typesafe.ai"

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": "SentinelIQ/1.0",
    }

    payload = {
        "model": settings.jev_model,
        "state": {
            "query": "What is MFA?",
        },
        "questions": {
            "decision": {
                "type": "choice",
                "instructions": "Select the query route.",
                "criteria": {
                    "fast": "Conversational greeting",
                    "normal": "Factual question",
                    "deep": "Complex investigation",
                },
            }
        },
    }

    body = json.dumps(payload).encode("utf-8")

    print("HTTPX:", version("httpx"))
    print("HTTPX2:", version("httpx2"))
    print("TypeSafe SDK:", version("typesafe-sdk"))
    print("Model:", settings.jev_model)

    print("\n--- Models endpoint ---")

    try:
        response = httpx.get(
            f"{base_url}/v1/models",
            headers=headers,
            timeout=30.0,
        )

        print("Status:", response.status_code)
        print("Body:", response.text[:1000])

    except Exception as exc:
        print("Error:", str(exc).replace(key, "[REDACTED]"))

    for name, client in [
        ("HTTPX", httpx),
        ("HTTPX2", httpx2),
    ]:
        print("\n" + "=" * 60)
        print(name)
        print("=" * 60)

        try:
            response = client.post(
                f"{base_url}/v1/systemone",
                headers=headers,
                content=body,
                timeout=30.0,
            )

            print("Status:", response.status_code)
            print("HTTP version:", response.http_version)
            print("CF-Ray:", response.headers.get("cf-ray"))
            print("Body:", repr(response.text[:2000]))

        except Exception as exc:
            print(
                "Error:",
                str(exc).replace(key, "[REDACTED]"),
            )


if __name__ == "__main__":
    main()
