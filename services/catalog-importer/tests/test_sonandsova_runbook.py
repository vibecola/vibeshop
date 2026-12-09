"""Скрипт перевода компании 41 не расходится с кодом (NEC-547).

`scripts/sonandsova_to_rules.sql` вписывает правила в `feed_sources.rules`
строкой, и строка эта — копия `SONANDSOVA_RULES`. Копия молчаливая: разойдясь
с оригиналом на один символ, скрипт даст другой каталог, и заметить это можно
будет только сверив витрину магазина руками.

Поэтому копию сверяет тест, а не человек в момент выкладки.
"""

import json
import re
from pathlib import Path

from catalog_importer.importers.sonandsova.parser import SONANDSOVA_RULES

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "sonandsova_to_rules.sql"


def _rules_literal() -> dict:
    """JSON из `rules = '...'::jsonb` в UPDATE скрипта."""
    body = _SCRIPT.read_text(encoding="utf-8")
    match = re.search(r"rules\s*=\s*'(\{.*?\})'::jsonb", body, re.DOTALL)
    assert match, "в скрипте нет присваивания rules = '...'::jsonb"
    return json.loads(match.group(1))


def test_the_script_writes_exactly_the_rules_the_fork_is_made_of():
    assert _rules_literal() == SONANDSOVA_RULES


def test_the_script_moves_the_source_onto_the_base_parser():
    """Слаг в скрипте — `tilda`. Ради этого весь перевод и затевается."""
    body = _SCRIPT.read_text(encoding="utf-8")
    assert "importer_slug    = 'tilda'" in body


def test_the_script_resets_the_feed_hash():
    """Без сброса `last_feed_hash` новый разбор не запустится никогда.

    Планировщик сравнивает отпечаток скачанного фида с этим полем и пропускает
    синхронизацию, если они совпали. Фид при переводе не меняется — меняются
    правила, и о них планировщик не знает.
    """
    body = _SCRIPT.read_text(encoding="utf-8")
    update = body.split("UPDATE catalog_import.feed_sources", 1)[1]
    assert "last_feed_hash   = NULL" in update.split("WHERE", 1)[0]
