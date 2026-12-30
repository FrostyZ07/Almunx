"""Run the API with a local Postgres and scripted replies: no key, no quota, nothing real.

python tests/dev_server.py [port]
"""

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


def answer(request: dict) -> dict | int:
    time.sleep(1)
    question = request["input"][-1]["content"][0]["text"].lower()
    if "fail" in question:
        return 503
    for word, reply in ANSWERS.items():
        if word in question:
            return text_reply(reply)
    return text_reply(f"[Offline test reply] You said: {question}")


def main() -> None:
    from app.config import get_settings
    from app.llm import gateway
    from app.migrate import migrate

    server = pgserver.get_server(BACKEND / ".pgdata-dev", cleanup_mode="stop")
    settings = get_settings()
    settings.environment = "local"
    settings.database_url = type(settings.database_url)(server.get_uri())
    migrate(server.get_uri())
    fake = FakeGemini(default=answer)
    gateway.create_client = lambda key: fake.client()

    from app.main import app

    uvicorn.run(app, port=int(sys.argv[1]) if len(sys.argv) > 1 else 8077)


if __name__ == "__main__":
    main()
