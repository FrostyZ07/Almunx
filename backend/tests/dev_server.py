"""Run the API with a local Postgres and scripted replies: no key, no quota, nothing real.

python tests/dev_server.py [port]
"""

import json
import subprocess
import sys
import time
from pathlib import Path

import pgserver
import uvicorn
from fake_gemini import FakeGemini, text_reply

BACKEND = Path(__file__).parents[1]
sys.path.insert(0, str(BACKEND))

ANSWERS = {
    "fee": (
        "The AI FDE Accelerator has two plans:\n\n"
        "- **Standard:** ₹20,060 incl. GST\n- **With Placement Support:** ₹25,000 incl. GST\n\n"
        "[KB 3.1]\n\nWould you like to compare them?"
    ),
    "refund": (
        "I don't have any information about refunds. Please ask the team on WhatsApp at "
        "+91 99490 14298 or at support@alumnx.com. [NOT IN KB]"
    ),
}


PROFILE = {
    "headline": "Backend Developer",
    "years_experience": 3,
    "skills": ["Python", "FastAPI", "Django", "PostgreSQL", "Redis", "Docker", "Gemini API"],
    "roles": [
        {"title": "Software Engineer", "years": 2, "summary": "Built payment services."},
        {"title": "Junior Developer", "years": 1, "summary": "Maintained Django applications."},
    ],
    "education": [{"degree": "B.Tech", "field": "Computer Science"}],
}


def labels(message: str) -> dict:
    kinds = {"fee": "fees_and_plans", "refund": "fees_and_plans", "hunt": "talent_hunt"}
    kind = next((kind for word, kind in kinds.items() if word in message), "other")
    feeling = "unhappy" if "useless" in message else "happy" if "thank" in message else "neutral"
    reaction = "none" if feeling == "neutral" else feeling
    return {"question_type": kind, "feeling": feeling, "reaction": reaction}


def answer(request: dict) -> dict | int:
    time.sleep(1)
    if "question_type" in json.dumps(request.get("response_format", {})):
        return text_reply(json.dumps(labels(json.loads(request["input"])["new_message"].lower())))
    if isinstance(request["input"], str):
        return text_reply(json.dumps(PROFILE))
    question = request["input"][-1]["content"][0]["text"].lower()
    if question.startswith("[automatic check"):
        return text_reply("I don't have that information. [NOT IN KB]")
    if "fail" in question:
        return 503
    for word, reply in ANSWERS.items():
        if word in question:
            return text_reply(reply)
    return text_reply(f"[Offline test reply] You said: {question}")


def start_postgres():
    """Retry, because recovering after a killed run can take longer than pgserver waits."""
    for _ in range(4):
        try:
            return pgserver.get_server(BACKEND / ".pgdata-dev", cleanup_mode="stop")
        except subprocess.SubprocessError:
            time.sleep(5)
    sys.exit("Postgres didn't start. Stop it, delete backend/.pgdata-dev and try again.")


def main() -> None:
    from app.config import get_settings
    from app.llm import gateway
    from app.migrate import migrate

    server = start_postgres()
    settings = get_settings()
    settings.environment = "local"
    settings.database_url = type(settings.database_url)(server.get_uri())
    settings.dashboard_passcode = type(settings.database_url)("offline-demo")
    migrate(server.get_uri())
    fake = FakeGemini(default=answer)
    gateway.create_client = lambda key: fake.client()

    from app.main import app

    uvicorn.run(app, port=int(sys.argv[1]) if len(sys.argv) > 1 else 8077)


if __name__ == "__main__":
    main()
