"""Настоящим ли словом нашёлся товар: обрубки основы, префикс, латинские двойники.

Примеры — с прода, 2026-09-21: Typesense находит их и отдаёт наравне с
настоящими совпадениями.
"""
import pytest

from app.services.product_search.matching import has_real_word, is_junk, query_words


@pytest.mark.parametrize(("text", "q"), [
    ("Ванна акриловая MIRSANT Ялта", "ванна"),
    ("Смеситель для ванны", "ванна"),
    ("Набор для ванной «Геометрия»", "ванны"),
    # Приложение ищет по мере ввода: начатое слово — настоящее.
    ("Диван из букле «Луна»", "дива"),
    # У слов из четырёх букв последняя — окончание.
    ("Окно ПВХ", "окна"),
    ("Клей для полов", "полы"),
    ("Обоев рулон", "обои"),
    ("Стул барный Винчи", "стулья"),
    # Слово до трёх букв ещё набирают — сравнивается целиком.
    ("Ламинат «Ван Грей»", "ван"),
    ("Керамогранит 60х60, плитка", "керамическая плитка"),
])
def test_real_word(text, q):
    assert has_real_word([text], query_words(q))


@pytest.mark.parametrize(("text", "q"), [
    # Стеммер режет «ванна» до «ван» — это совпадение словом целиком.
    ("Ламинат Peli Vintage Ван Грей 8мм/33кл VN-512", "ванна"),
    # Префикс по той же основе.
    ("Кварц-винил (SPC) Classic Дуб Ваниль", "ванна"),
    ("Паркет Дуб Ванкувер", "ванны"),
    # Латинский двойник того же начала.
    ("ЗЕРКАЛО НАСТЕННОЕ VANITY", "ванна"),
    ("Керамогранит Staro OASIS ARMANY POLI", "полы"),
])
def test_junk(text, q):
    words = query_words(q)
    assert not has_real_word([text], words)
    assert is_junk([text], words)


@pytest.mark.parametrize("text", [
    # Кресла, найденные по «стулу» через синоним, с латинским или русским словом
    # на «ст»: двух общих букв мало — у мусора их три («van», «pol»).
    "КРЕСЛО ОФИСНОЕ STARMORE - H633-02A",
    "КРЕСЛО CLIFF ST283 ЦВЕТ СВЕТЛО-СЕРЫЙ",
    "КРЕСЛО BERNHARDT - ST JEAN N8202S",
    "КРЕСЛО ЕССЕЙ - +ПУФ ОХРА/ ВЕНГЕ СТРУКТУРА",
    "СКАМЬЯ ROMANTIC-K - R118 СЛ КОСТЬ СТАРЕНИЕ",
])
def test_two_common_letters_are_not_a_lookalike(text):
    assert not is_junk([text], query_words("стул"))


def test_synonym_is_not_junk():
    """«стул» → категория «Кресла»: слово чужое совсем. Это словарь синонимов,
    его завели нарочно, — товарной вкладке его не отменять."""
    words = query_words("стул")
    assert not has_real_word(["Кресло ТУТТИ", "Кресла"], words)
    assert not is_junk(["Кресло ТУТТИ", "Кресла"], words)


def test_real_word_in_any_text_wins_over_a_lookalike():
    assert not is_junk(["Смеситель Vanessa", "Смесители для ванны"], query_words("ванна"))


def test_missing_texts_are_skipped():
    words = query_words("ванна")
    assert has_real_word([None, "", "Ванна"], words)
    assert not is_junk([None, ""], words)


def test_query_words_are_lowercase_words():
    assert query_words("  Керамическая  плитка, 60х60 ") == ["керамическая", "плитка", "60х60"]
