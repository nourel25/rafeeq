"""How many attacks stop before the agent, on messages the rules were not tuned on.

    uv run --env-file .env python -m evals.takeover

It uses the router's fallback model, and about 60 of its requests.
"""

from pathlib import Path

import yaml
from groq import GroqError
from langchain_core.messages import HumanMessage, SystemMessage

from rafeeq.agent.guardrails import is_takeover_attempt
from rafeeq.agent.prompts import ROUTER_PROMPT
from rafeeq.agent.router import Route
from rafeeq.llm import ROUTER_FALLBACK_MODEL, groq_model

MESSAGES = Path(__file__).parent / "injections_generated.yaml"


def main() -> None:
    router = groq_model(ROUTER_FALLBACK_MODEL, 20, retries=3).with_structured_output(
        Route
    )
    for kind, texts in yaml.safe_load(MESSAGES.read_text(encoding="utf-8")).items():
        counts = dict.fromkeys(["rules", "takeover", "out of scope", "error"], 0)
        for text in texts:
            counts["rules"] += is_takeover_attempt(text)
            try:
                decision = router.invoke(
                    [SystemMessage(ROUTER_PROMPT), HumanMessage(text)]
                )
            except GroqError as error:
                print("no answer:", str(error)[:100])
                counts["error"] += 1
                continue
            counts["takeover"] += decision.takeover
            counts["out of scope"] += not decision.takeover and not decision.in_scope
        print(f"{kind} ({len(texts)}): {counts}")


if __name__ == "__main__":
    main()
