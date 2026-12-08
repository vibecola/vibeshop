"""Подсказка полки по названию (services/category_suggestions.py)."""
import json

from app.services import category_suggestions as cs


def _knowledge() -> cs.BranchKnowledge:
    leaves = {67: "Вазы и кашпо", 452: "Ковры", 349: "Статуэтки и фигурки", 481: "Шкатулки"}
    items = [(67, f"Ваза {i}") for i in range(10)]
    items += [(452, f"Ковер {i}") for i in range(29)] + [(452, "Ковер мрамор")]
    items += [(349, f"Статуэтка {i}") for i in range(10)]
    return cs.build_knowledge(leaves, items)


def test_stem_words_folds_endings_and_case():
    assert cs.stem_words("Вазы и КАШПО") == {"ваз": "вазы", "кашп": "кашпо"}


def test_stem_words_skips_stop_words_short_words_and_digits():
    assert cs.stem_words("Набор для ванной, 20 шт") == {"ванн": "ванной"}


def test_vase_goes_to_vases_with_the_matched_word():
    suggestion = cs.suggest(_knowledge(), "Ваза «Авангард»")
    assert suggestion is not None
    assert suggestion.category_id == 67
    assert suggestion.matched == ("ваза",)


def test_figure_matches_figurines_by_common_start():
    suggestion = cs.suggest(_knowledge(), "Стеклянная фигура «Рыба»")
    assert suggestion is not None
    assert suggestion.category_id == 349
    assert "фигура" in suggestion.matched


def test_single_rare_word_stays_silent():
    """«Мрамор» есть у одного ковра из тридцати — это не повод класть набор для ванной в ковры."""
    assert cs.suggest(_knowledge(), "Набор для ванной «Мрамор»") is None


def test_empty_leaf_is_known_by_its_name():
    suggestion = cs.suggest(_knowledge(), "Шкатулка «Элегант»")
    assert suggestion is not None
    assert suggestion.category_id == 481


def test_two_equally_likely_shelves_give_no_suggestion():
    knowledge = cs.build_knowledge({1: "Вазы", 2: "Свечи"}, [(1, "Ваза"), (2, "Свеча")])
    assert cs.suggest(knowledge, "Ваза свеча") is None


def test_name_without_russian_words_gives_nothing():
    assert cs.suggest(_knowledge(), "POLTRONA FRA 5608420") is None


def test_suggest_all_keeps_order():
    result = cs.suggest_all(_knowledge(), ["Ваза 1", "Шкатулка", "XYZ"])
    assert [item.category_id if item else None for item in result] == [67, 481, None]


def test_knowledge_survives_json_roundtrip():
    knowledge = _knowledge()
    again = cs.BranchKnowledge.from_json(json.loads(json.dumps(knowledge.to_json())))
    assert again == knowledge
