from sentineliq.config import get_settings
from sentineliq.decision.jev import JevDecisionProvider

settings = get_settings()

api_key = (settings.jev_api_key or "").strip()

if not api_key:
    raise RuntimeError("Jev API key is missing")

provider = JevDecisionProvider(
    api_key=api_key,
    model=settings.jev_model,
    timeout_seconds=settings.jev_timeout_seconds,
)

decision = provider.choose(
    state={
        "query": "Explain the purpose of token prediction."
    },
    instructions="Select the appropriate retrieval route.",
    choices={
        "fast": "Greeting or acknowledgement",
        "normal": "Factual knowledge lookup",
        "deep": "Complex investigation",
    },
)

print("Choice:", decision.choice)
print("Confidence:", decision.confidence)
print("Usage:", decision.usage)