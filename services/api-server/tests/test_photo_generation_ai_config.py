from app.config import Settings


def _settings(**overrides) -> Settings:
    base = {"JWT_SECRET_KEY": "x", "ADMIN_TOKEN": "y", "DB_PASSWORD": "z"}
    base.update(overrides)
    return Settings(**base)


def test_ai_model_default():
    assert _settings().PHOTO_GENERATION_AI_MODEL == "nano-banana-2-1"


def test_ai_allowlist_empty_by_default():
    assert _settings().ai_allowed_account_ids == set()


def test_ai_allowlist_parses_csv_with_spaces():
    s = _settings(PHOTO_GENERATION_AI_ALLOWED_ACCOUNT_IDS=" 42, 7 ,100 ")
    assert s.ai_allowed_account_ids == {42, 7, 100}


def test_ai_allowlist_ignores_blanks():
    s = _settings(PHOTO_GENERATION_AI_ALLOWED_ACCOUNT_IDS="42,,, ,7")
    assert s.ai_allowed_account_ids == {42, 7}
