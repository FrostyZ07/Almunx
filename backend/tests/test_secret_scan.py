from secret_scan import env_secrets, find_secrets

# Built from parts so this file doesn't trip the scanner itself.
GOOGLE_KEY = "AIza" + "x" * 35
MCP_LINK = "https://api.alumnx.com/mcp/" + "abc123def456"


def test_finds_known_shapes():
    text = f"ok\nkey = '{GOOGLE_KEY}'\nurl = {MCP_LINK}\n"
    assert [line for line, _ in find_secrets(text, {})] == [2, 3]


def test_ignores_the_example_link():
    assert find_secrets("https://api.alumnx.com/mcp/xxxx", {}) == []


def test_finds_values_from_env_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text("DASHBOARD_PASSCODE=open-sesame\nENVIRONMENT=production\n", encoding="utf-8")
    known = env_secrets(env)
    assert known == {"DASHBOARD_PASSCODE": "open-sesame"}
    assert find_secrets("passcode is open-sesame", known) == [(1, "value of DASHBOARD_PASSCODE")]
