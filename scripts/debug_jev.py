import os

import httpx
from dotenv import load_dotenv

load_dotenv(override=True)

api_key = os.environ["SENTINELIQ_JEV_API_KEY"].strip()

payload = {
    "model": "jev-latest",
    "state": {
        "query": (
            "Investigate whether the production payment "
            "system complies with the MFA policy."
        ),
    },
    "questions": {
        "decision": {
            "type": "choice",
            "instructions": (
                "Select the appropriate enterprise retrieval path. "
                "Choose based on complexity and evidence requirements."
            ),
            "criteria": {
                "fast": "Pure conversational acknowledgement.",
                "normal": "Standard factual knowledge retrieval.",
                "deep": "Complex investigation requiring multiple sources.",
            },
        },
    },
}

response = httpx.post(
    "https://api.typesafe.ai/v1/systemone",
    headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    },
    json=payload,
    timeout=30.0,
)

print("Status:", response.status_code)
print("Response:", repr(response.text))