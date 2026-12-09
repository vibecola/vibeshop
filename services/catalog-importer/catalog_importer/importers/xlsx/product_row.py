from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class ImportValidationError(Exception):
    """Структурная ошибка XLSX-файла (импорт фейлится целиком)."""

    # Код причины для экрана — по тому же правилу, что и у ParseIssue (NEC-548):
    # заводится тогда, когда у него свой набор выходов. У обычной структурной
    # ошибки его нет: она называет конкретную беду конкретного файла, и
    # предложить по ней нечего, кроме «посмотрите на файл».
    code: str | None = None


class FormatNotRecognized(ImportValidationError):
    """Файл не того формата, который мы предположили (NEC-549).

    Отдельный класс, а не текст, потому что у этой беды свой выход, и он
    единственный из всех неприятный: мы такого ещё не умеем. Экран обязан
    предложить заявку на разбор, а не совет поправить файл — править компании
    нечего, её выгрузка в порядке, это мы её не читаем.

    Отличается от «сломанного файла» ровно тем, чей это формат. Корень
    `yml_catalog` без `<shop>` — битый YML, и виноват файл. Корень `catalog` —
    не YML вовсе, и виноваты мы, потому что назвали YML-ом всё, что не Tilda.
    """

    code = "format_unknown"


class IssueCode(StrEnum):
    """Почему строка не разобралась — в виде, по которому экран строит выход.

    Код заводится тогда, когда у него **свой** набор выходов. Поэтому
    `price_missing` и `price_invalid` разные: пустую цену лечит правило
    источника («она у нас в описании»), а «договорную» в поле цены не лечит
    ничто, кроме правки выгрузки. А `priceold` и `quantity` делят один
    `value_invalid`: выход у них общий и звучит одинаково.
    """

    NAME_MISSING = "name_missing"
    PRICE_MISSING = "price_missing"
    PRICE_INVALID = "price_invalid"
    SKU_MISSING = "sku_missing"
    VALUE_INVALID = "value_invalid"
    CATEGORY_PATH_TRUNCATED = "category_path_truncated"
    # Строка не разобралась целиком: не то число полей, пустые сразу артикул и
    # название. Назвать одно виноватое поле нечем, и выход один — правка строки.
    ROW_INVALID = "row_invalid"
    # Значение ссылается на справочник, которого у нас нет. Чинится не строкой,
    # а тем, что поставщик присылает справочник целиком.
    REFERENCE_MISSING = "reference_missing"
    # Два товара с одним артикулом: выход — развести их, а не заполнить поле.
    SKU_DUPLICATE = "sku_duplicate"



@dataclass(frozen=True, slots=True)
class ParseIssue:
    """Одна не разобравшаяся строка: код причины, о чём речь и что случилось.

    До кодов причина считалась по человеческому тексту — `summarize_parse_errors`
    резала «Товар X: цена — цена пуста» по первому «: » и группировала хвост.
    Экран из такого текста не может вывести действие: он не отличает «нет цены»
    от «сломан XML». А правка формулировки в парсере задним числом разбивала
    одну причину на две.

    `__str__` намеренно повторяет прежнюю строку символ в символ: она уезжает в
    `jobs.stats.parse_errors`, и оба фронта читают её как список строк
    (`db-load.js`, `lib/catalog-import.ts`). Код едет рядом, в `parse_reasons`.
    """

    code: str
    text: str
    subject: str = ""
    # Кто именно не разобрался. Заполняется, когда парсер знает: у Tilda в этот
    # момент на руках `title` и артикул, у YML — `name` и `vendorCode`. Без них
    # экран разбора печатал «Товар 178375301304» — внутренний uid выгрузки,
    # которого компания у себя не найдёт: она видит название и артикул.
    sku: str = ""
    name: str = ""
    # Товар из-за этого НЕ попал в каталог. `False` — предупреждение: товар
    # записан, просто без старой цены или с укороченной категорией.
    #
    # Поле, а не вывод из кода: один и тот же код в разных парсерах кончается
    # по-разному. У Tilda кривой `priceold` товар не роняет, у YML любая
    # ошибка предложения роняет его целиком — и знает об этом только тот, кто
    # решает, вернуть строку или нет.
    blocking: bool = True

    def __str__(self) -> str:
        return f"{self.subject}: {self.text}" if self.subject else self.text


@dataclass(frozen=True, slots=True)
class Characteristic:
    name: str
    value: str
    is_axis: bool = False


@dataclass(frozen=True, slots=True)
class ProductRow:
    row_number: int
    sku: str
    name: str
    price: Decimal
    old_price: Decimal | None
    quantity: Decimal | None
    unit: str | None
    group_key: str | None
    category_source: str | None
    brand: str | None
    image_urls: tuple[str, ...]
    about_product: str | None
    equipment: str | None
    warranty: str | None
    extra_info: str | None
    description: str | None
    is_custom: bool
    is_published: bool
    characteristics: tuple[Characteristic, ...]
    # Категория указана в шаблоне пометкой `[#id]` — так её пишет выгрузка
    # каталога. Такой товар идёт прямо в категорию, а не в папку поставщика:
    # `category_source` у него тогда пуст.
    category_id: int | None = None
