from app.migrate import migrate


def test_migrations_apply_once(empty_schema):
    assert migrate(empty_schema)[:2] == ["001_tasks.sql", "010_chat.sql"]
    assert migrate(empty_schema) == []
