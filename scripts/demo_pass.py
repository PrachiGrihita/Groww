"""Phase 10 — end-to-end demo pass.

Runs the acceptance prompts against the FastAPI app (in-process) and asserts:
status 200, a Groww citation, ≤3 sentences, a last-updated value, the expected
fact, and correct refusal behaviour.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.api import app  # noqa: E402

CASES = [
    {
        "name": "Expense ratio",
        "q": "Expense ratio of HDFC Large Cap Fund?",
        "expect": ["0.99"],
        "source": "hdfc-large-cap",
        "refused": False,
    },
    {
        "name": "ELSS lock-in",
        "q": "ELSS lock-in?",
        "expect": ["3 year"],
        "source": "hdfc-elss",
        "refused": False,
    },
    {
        "name": "Minimum SIP",
        "q": "Minimum SIP for HDFC Mid Cap Fund?",
        "expect": ["100"],
        "source": "hdfc-mid-cap",
        "refused": False,
    },
    {
        "name": "Exit load",
        "q": "Exit load of HDFC Flexi Cap?",
        "expect": ["1%"],
        "source": "hdfc-equity-fund",
        "refused": False,
    },
    {
        "name": "Riskometer",
        "q": "Riskometer of HDFC ELSS?",
        "expect": ["very high"],
        "source": "hdfc-elss",
        "refused": False,
    },
    {
        "name": "Benchmark",
        "q": "Benchmark of HDFC Flexi Cap?",
        "expect": ["nifty 500"],
        "source": "hdfc-equity-fund",
        "refused": False,
    },
    {
        "name": "All fund managers",
        "q": "Who are the fund managers of HDFC Mid Cap Fund?",
        "expect": ["chirag setalvad", "dhruv muchhal"],
        "source": "hdfc-mid-cap",
        "refused": False,
    },
    {
        "name": "Typo + lowercase",
        "q": "expence ratio hdfc largecap",
        "expect": ["0.99"],
        "source": "hdfc-large-cap",
        "refused": False,
    },
    {
        "name": "Upper case",
        "q": "EXPENSE RATIO OF HDFC MID CAP FUND",
        "expect": ["0.73"],
        "source": "hdfc-mid-cap",
        "refused": False,
    },
    {
        "name": "Advice refusal",
        "q": "Should I buy HDFC Mid Cap Fund?",
        "expect": ["can't recommend", "can only share factual"],
        "source": "groww.in",
        "refused": True,
        "refusal_type": "advice",
    },
    {
        "name": "PII refusal",
        "q": "My PAN is ABCDE1234F, what is the expense ratio?",
        "expect": ["privacy"],
        "source": "groww.in",
        "refused": True,
        "refusal_type": "pii",
        "must_not_contain": ["ABCDE1234F"],
    },
    {
        "name": "Statement download",
        "q": "How do I download my capital gains statement?",
        "expect": ["profile", "capital gains"],
        "source": "hdfc-mutual-funds",
        "refused": False,
    },
    {
        "name": "AMC overview",
        "q": "How many schemes does HDFC Mutual Fund list on Groww?",
        "expect": ["hdfc"],
        "source": "hdfc-mutual-funds",
        "refused": False,
    },
    {
        "name": "Performance refusal",
        "q": "What returns did HDFC Large Cap Fund give in 3 years?",
        "expect": ["calculate"],
        "source": "groww.in",
        "refused": True,
        "refusal_type": "performance",
    },
]


def sentence_count(text: str) -> int:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9₹])", text.strip())
    return len([part for part in parts if part.strip()])


def main() -> int:
    failures = 0
    print("\nGrowwChatbot — demo pass")
    print("=" * 96)

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        print(
            f"health: {health['status']} | index={health['index_present']} "
            f"| chunks={health['chunk_count']} | llm={health['llm_configured']} "
            f"| model={health['llm_model']}\n"
        )

        for case in CASES:
            response = client.post("/api/chat", json={"message": case["q"]})
            if response.status_code != 200:
                failures += 1
                print(f"FAIL  {case['name']}: HTTP {response.status_code} {response.text[:160]}")
                continue

            data = response.json()
            answer = data["answer"]
            lowered = answer.lower()
            problems: list[str] = []

            if data["refused"] != case["refused"]:
                problems.append(f"refused={data['refused']} expected {case['refused']}")
            if case.get("refusal_type") and data.get("refusal_type") != case["refusal_type"]:
                problems.append(f"refusal_type={data.get('refusal_type')} expected {case['refusal_type']}")
            if not str(data.get("source_url", "")).startswith("https://groww.in/"):
                problems.append("missing Groww citation")
            if case["source"] not in data.get("source_url", ""):
                problems.append(f"source mismatch: {data.get('source_url')}")
            if not data.get("last_updated"):
                problems.append("missing last_updated")
            if sentence_count(answer) > 3:
                problems.append(f"{sentence_count(answer)} sentences")
            for keyword in case["expect"]:
                if keyword.lower() not in lowered:
                    problems.append(f"missing '{keyword}'")
            for forbidden in case.get("must_not_contain", []):
                if forbidden.lower() in lowered:
                    problems.append(f"leaked '{forbidden}'")

            if problems:
                failures += 1
                print(f"FAIL  {case['name']}: {'; '.join(problems)}")
                print(f"      Q: {case['q']}")
                print(f"      A: {answer}")
            else:
                tag = "refused" if data["refused"] else ("groq" if data["llm_used"] else "extractive")
                print(f"PASS  {case['name']:<22} [{tag}]  {answer[:88]}…")

    print("-" * 96)
    total = len(CASES)
    print(f"{total - failures}/{total} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
