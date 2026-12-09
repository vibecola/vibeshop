from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from catalog_importer.importers.apphome_commerceml import parse_apphome_commerceml
from catalog_importer.importers.legacy import parse_legacy_xlsx
from catalog_importer.importers.lighttech import parse_lighttech_xlsx
from catalog_importer.importers.mtmltd import parse_mtmltd_txt
from catalog_importer.importers.sonandsova import SONANDSOVA_SLUG, parse_sonandsova
from catalog_importer.importers.source_rules import (
    SourceRuleError,
    commerceml_rule_kwargs,
    tilda_rule_kwargs,
)
from catalog_importer.importers.tilda import parse_tilda
from catalog_importer.importers.transistor import (
    TRANSISTOR_COMPANION_FILES,
    parse_transistor,
)
from catalog_importer.importers.xlsx import ImportValidationError, ProductRow, parse_xlsx
from catalog_importer.importers.xlsx.product_row import ParseIssue
from catalog_importer.importers.yml import parse_yml

ParseFn = Callable[[str | Path], tuple[list[ProductRow], list[ParseIssue]]]


class UnknownImporterError(ImportValidationError):
    pass


# Правила источника → именованные аргументы `parse` (NEC-547).
RuleAdapter = Callable[[Mapping | None], dict]


# Расширения, которые платформа принимает загрузкой файлом (NEC-544).
#
# Это политика, а не возможность парсера: .json от Tilda `parse_tilda` прочтёт
# и из файла, но фид на то и фид, что мы ходим по ссылке сами, а разовый файл
# устареет к вечеру и разойдётся с магазином. Список один на весь сервис, и
# «какие форматы грузятся файлом» из него выводится, а не пишется вторым
# перечнем рядом: два перечня разъедутся, и экран начнёт предлагать то, что
# приёмка отвергнет.
UPLOAD_EXTENSIONS = frozenset({".xlsx", ".txt"})


@dataclass(frozen=True, slots=True)
class ImportParser:
    slug: str
    accepted_extensions: tuple[str, ...]
    parse: ParseFn
    # Чем парсер умеет параметризоваться. None — правил не принимает вовсе, и
    # непустые правила для него ошибка настройки, а не «ничего не произошло».
    rule_adapter: RuleAdapter | None = None
    # Файлы, которые формат требует **рядом** с основным, именами в той же
    # папке. Выгрузка Transistor приезжает пятью файлами: товары несут только
    # коды групп, брендов, серий, единиц и статусов, а названия лежат в
    # справочниках отдельно.
    #
    # Состав объявляет формат, а не источник: он одинаков у всех, кто пришлёт
    # такую выгрузку, тогда как `feed_sources.rules` — про соглашения
    # конкретного магазина. Транспорт от этого остаётся общим: он скачивает
    # `companion_files` рядом с основным файлом, не зная, что это за формат.
    companion_files: tuple[str, ...] = ()

    @property
    def download_suffix(self) -> str:
        """Расширение файла, под которым фид сохраняется при скачивании по URL.

        Скачанный фид всегда проходит через parse_file, а тот сверяет суффикс —
        поэтому имя файла обязано зависеть от парсера, а не быть жёстко .yml.
        """
        return self.accepted_extensions[0]

    @property
    def upload_extensions(self) -> tuple[str, ...]:
        """Что этот парсер примет именно загрузкой файлом.

        Пустой кортеж — формат приезжает только по ссылке, и форму загрузки для
        него показывать нечем. Отвечать «неподдерживаемый файл» на любой выбор
        человека было бы неправдой: файл-то нормальный, это способ доставки не
        тот.
        """
        return tuple(
            ext for ext in self.accepted_extensions if ext.lower() in UPLOAD_EXTENSIONS
        )

    def rule_kwargs(self, rules: Mapping | None) -> dict:
        """Правила источника в аргументы разбора.

        Пустые правила ничего не меняют ни для одного парсера. Непустые для
        парсера без адаптера — громкая ошибка: правило, положенное не тому
        источнику, иначе выглядело бы как беда компании («нет цены») ровно там,
        где его и написали ради цены.
        """
        if not rules:
            return {}
        if self.rule_adapter is None:
            raise SourceRuleError(
                f"парсер {self.slug} не принимает правил источника"
            )
        return self.rule_adapter(rules)

    def parse_file(
        self,
        path: str | Path,
        *,
        rules: Mapping | None = None,
    ) -> tuple[list[ProductRow], list[ParseIssue]]:
        """Разбирает файл, применяя правила источника (`feed_sources.rules`)."""
        file_path = Path(path)
        suffix = file_path.suffix.lower()
        accepted = tuple(ext.lower() for ext in self.accepted_extensions)
        if suffix not in accepted:
            expected = ", ".join(accepted)
            received = suffix or "<none>"
            raise ImportValidationError(
                f"parser {self.slug} accepts {expected}, received {received}"
            )
        return self.parse(file_path, **self.rule_kwargs(rules))


_PARSERS: dict[str, ImportParser] = {
    "apphome_commerceml": ImportParser(
        slug="apphome_commerceml",
        accepted_extensions=(".json",),
        parse=parse_apphome_commerceml,
        # Соглашения выгрузки 1С: какой ТипЦены считать ценой, какой
        # зачёркнутой, какие склады складывать, что считать артикулом. Формат
        # CommerceML один на всех, различаются именно эти четыре выбора.
        rule_adapter=commerceml_rule_kwargs,
    ),
    "legacy": ImportParser(
        slug="legacy",
        accepted_extensions=(".xlsx",),
        parse=parse_legacy_xlsx,
    ),
    "lighttech": ImportParser(
        slug="lighttech",
        accepted_extensions=(".xlsx",),
        parse=parse_lighttech_xlsx,
    ),
    "mtmltd": ImportParser(
        slug="mtmltd",
        accepted_extensions=(".txt",),
        parse=parse_mtmltd_txt,
    ),
    SONANDSOVA_SLUG: ImportParser(
        slug=SONANDSOVA_SLUG,
        accepted_extensions=(".json",),
        parse=parse_sonandsova,
    ),
    "tilda": ImportParser(
        slug="tilda",
        accepted_extensions=(".json",),
        parse=parse_tilda,
        # Единственный парсер, который сегодня умеет соглашения магазина: цена
        # текстом в `descr` и оси варианта из `json_options`. Ими же выражается
        # форк `sonandsova` — см. importers/source_rules.py.
        rule_adapter=tilda_rule_kwargs,
    ),
    "transistor": ImportParser(
        slug="transistor",
        accepted_extensions=(".xml",),
        parse=parse_transistor,
        companion_files=TRANSISTOR_COMPANION_FILES,
    ),
    "xlsx": ImportParser(
        slug="xlsx",
        accepted_extensions=(".xlsx",),
        parse=parse_xlsx,
    ),
    "yml": ImportParser(
        slug="yml",
        accepted_extensions=(".yml", ".xml"),
        parse=parse_yml,
    ),
}


def list_import_parsers() -> list[ImportParser]:
    """Все парсеры реестра, по алфавиту слага.

    Нужен админскому экрану «Парсеры компаний»: назначить компании парсер
    можно только из этого списка, а он живёт в памяти процесса и наружу
    иначе не виден. Список ведётся здесь, а не в справочнике на стороне
    api-server или фронта: разошедшаяся копия означала бы слаг, который
    выбирают в интерфейсе и который потом не проходит `get_import_parser`.
    """
    return [_PARSERS[slug] for slug in sorted(_PARSERS)]


def get_import_parser(slug: str) -> ImportParser:
    normalized = slug.strip()
    parser = _PARSERS.get(normalized)
    if parser is None:
        raise UnknownImporterError(f"unknown importer: {normalized}")
    return parser
