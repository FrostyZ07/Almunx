from app.config import Settings


def test_secrets_do_not_print():
    settings = Settings(_env_file=None, gemini_api_key="made-up-secret")
    assert "made-up-secret" not in repr(settings)
