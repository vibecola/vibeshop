"""Разбор файлов магазинов: что считается установкой и когда разбор отказывает.

Без сети и без БД: проверяются чистые функции разбора. Это единственное место,
где формат файлов вообще можно закрепить — сами файлы приезжают раз в сутки из
чужих аккаунтов, и в тесте их не получить.

**Заголовки в примерах — настоящей формы.** У Apple это «длинный» TSV: одна
строка на сочетание измерений, число в колонке Counts. Отчётов два: загрузки
(установки и первые загрузки) и установки/удаления (только удаления). У
Google — «широкий» CSV в UTF-16: строка на сутки, счётчики по колонкам,
удаления отрицательные.

Главное, что здесь стережётся, — отказ на незнакомом заголовке. Разбор по
позициям колонок однажды записал бы в «установки» чужое число, и заметить это
было бы неоткуда: график остался бы правдоподобным.
"""

from datetime import date

import pytest

from app.services.store_installs import (
    UnknownReportFormat,
    parse_apple_deletions,
    parse_apple_downloads,
    parse_play_report,
)

# Заголовки настоящих файлов: срез 2026-09-26 подписок приложения 6761910488.
DOWNLOADS_HEADER = "\t".join(
    [
        "Date", "App Name", "App Apple Identifier", "Download Type", "App Version",
        "Device", "Platform Version", "Source Type", "Page Type", "Pre-Order",
        "Territory", "Counts",
    ]
)
DELETIONS_HEADER = "\t".join(
    [
        "Date", "App Name", "App Apple Identifier", "Event", "Download Type",
        "App Version", "Device", "Platform Version", "Source Type", "Page Type",
        "App Download Date", "Territory", "Counts", "Unique Devices",
    ]
)


def download_row(day: str, kind: str, counts: str) -> str:
    return "\t".join(
        [day, "Благоустрой", "6761910488", kind, "2.6.64", "iPhone", "iOS 18.6",
         "App Store search", "", "", "RU", counts]
    )


def deletion_row(day: str, event: str, kind: str, counts: str) -> str:
    return "\t".join(
        [day, "Благоустрой", "6761910488", event, kind, "2.6.64", "iPhone",
         "iOS 18.6", "App Store search", "", "", "RU", counts, counts]
    )


def downloads_file(*rows: str) -> str:
    return "\n".join([DOWNLOADS_HEADER, *rows])


def deletions_file(*rows: str) -> str:
    return "\n".join([DELETIONS_HEADER, *rows])


class TestAppleDownloads:
    def test_складывает_строки_одних_суток(self):
        text = downloads_file(
            download_row("2026-09-15", "First-time download", "12"),
            download_row("2026-09-15", "First-time download", "3"),
        )
        assert parse_apple_downloads(text) == {
            date(2026, 9, 15): {"installs": 15, "first_downloads": 15}
        }

    def test_обновление_не_установка(self):
        # В живом файле обновлений 95%: 1030 Auto-update против 142 первых.
        text = downloads_file(
            download_row("2026-09-14", "First-time download", "1"),
            download_row("2026-09-14", "Manual update", "17"),
            download_row("2026-09-14", "Auto-update", "5"),
        )
        assert parse_apple_downloads(text) == {
            date(2026, 9, 14): {"installs": 1, "first_downloads": 1}
        }

    def test_повторная_и_восстановление_установки_но_не_первые(self):
        text = downloads_file(
            download_row("2026-09-15", "Redownload", "4"),
            download_row("2026-09-15", "Restore", "2"),
        )
        assert parse_apple_downloads(text)[date(2026, 9, 15)] == {
            "installs": 6,
            "first_downloads": 0,
        }

    def test_сутки_из_одних_обновлений_есть_с_нулём(self):
        # Файл за день пришёл — значит, установок в этот день ноль, а не
        # «данных нет». Дыра в графике здесь была бы враньём.
        text = downloads_file(download_row("2026-09-13", "Auto-update", "13"))
        assert parse_apple_downloads(text) == {
            date(2026, 9, 13): {"installs": 0, "first_downloads": 0}
        }

    def test_разделяет_сутки(self):
        text = downloads_file(
            download_row("2026-09-15", "First-time download", "12"),
            download_row("2026-09-16", "First-time download", "7"),
        )
        parsed = parse_apple_downloads(text)
        assert parsed[date(2026, 9, 15)]["installs"] == 12
        assert parsed[date(2026, 9, 16)]["installs"] == 7

    def test_разделители_тысяч(self):
        text = downloads_file(download_row("2026-09-15", "First-time download", "1,204"))
        assert parse_apple_downloads(text)[date(2026, 9, 15)]["first_downloads"] == 1204

    def test_чужой_заголовок_отказ(self):
        with pytest.raises(UnknownReportFormat):
            parse_apple_downloads("Something\tElse\n2026-09-15\t12")

    def test_без_типа_загрузки_отказ(self):
        # Без Download Type обновления неотличимы от установок — та ошибка,
        # что однажды показала 42 вместо 2.
        text = "Date\tApp Name\tCounts\n2026-09-15\tБ\t12"
        with pytest.raises(UnknownReportFormat, match="нет колонок: download type"):
            parse_apple_downloads(text)

    def test_пустой_файл(self):
        assert parse_apple_downloads("") == {}


class TestAppleDeletions:
    def test_берёт_только_удаления(self):
        # Установки из этого отчёта не берутся: он собран только с устройств,
        # где разрешили делиться аналитикой, и занижал экран в девять раз.
        text = deletions_file(
            deletion_row("2026-09-14", "Install", "First-time download", "1"),
            deletion_row("2026-09-14", "Install", "Manual update", "17"),
            deletion_row("2026-09-14", "Delete", "", "2"),
            deletion_row("2026-09-14", "Delete", "", "1"),
        )
        assert parse_apple_deletions(text) == {date(2026, 9, 14): {"deletions": 3}}

    def test_сутки_без_удалений_есть_с_нулём(self):
        text = deletions_file(
            deletion_row("2026-09-13", "Install", "Manual update", "13")
        )
        assert parse_apple_deletions(text) == {date(2026, 9, 13): {"deletions": 0}}

    def test_без_колонки_события_отказ(self):
        text = "Date\tDownload Type\tCounts\n2026-09-15\tFirst-time download\t12"
        # Названа колонка файла, а не ключ разбора: по логу видно, чего ждали.
        with pytest.raises(UnknownReportFormat, match="нет колонок: event"):
            parse_apple_deletions(text)


PLAY_HEADER = (
    "Date,Package Name,Daily Device Installs,Daily Device Uninstalls,"
    "Daily Device Upgrades,Active Device Installs"
)


def play_file(*rows: str) -> str:
    return "\n".join([PLAY_HEADER, *rows])


class TestPlayReport:
    def test_строка_на_сутки(self):
        text = play_file(
            "2026-09-15,com.blagoustroy.app,40,-6,12,980",
            "2026-09-16,com.blagoustroy.app,35,-4,10,1011",
        )
        parsed = parse_play_report(text)
        assert parsed[date(2026, 9, 15)] == {
            "installs": 40,
            "deletions": 6,
            "devices": 980,
        }
        assert parsed[date(2026, 9, 16)]["installs"] == 35

    def test_знак_удалений_снимается(self):
        # У Google удаления отрицательные, у Apple положительные. Колонка на
        # экране одна, и значить она обязана одно и то же.
        text = play_file("2026-09-15,com.blagoustroy.app,10,-3,0,100")
        assert parse_play_report(text)[date(2026, 9, 15)]["deletions"] == 3

    def test_чужие_пакеты_отбрасываются(self):
        # В бакете аккаунта лежат отчёты всех приложений разработчика.
        text = play_file(
            "2026-09-15,com.blagoustroy.app,10,-1,0,100",
            "2026-09-15,com.other.app,999,-99,0,9999",
        )
        assert parse_play_report(text)[date(2026, 9, 15)]["installs"] == 10

    def test_нет_колонки_активных_устройств(self):
        # Набор колонок у Google менялся: отсутствие необязательной — не отказ,
        # но и не ноль. Null значит «не посчитано».
        text = "Date,Package Name,Daily Device Installs\n2026-09-15,com.blagoustroy.app,10"
        parsed = parse_play_report(text)
        assert parsed[date(2026, 9, 15)]["devices"] is None
        assert parsed[date(2026, 9, 15)]["deletions"] is None

    def test_удаления_из_колонки_пользователей(self):
        # Заголовок живого файла 2026-10. «Daily Device Uninstalls» там всегда 0,
        # удаления есть только у пользователей — и их нельзя потерять нулём.
        text = (
            "Date,Package name,Daily Device Installs,Daily Device Uninstalls,"
            "Daily Device Upgrades,Total User Installs,Daily User Installs,"
            "Daily User Uninstalls,Active Device Installs,Install events,"
            "Update events,Uninstall events\n"
            "2026-09-27,com.blagoustroy.app,10,0,0,0,9,3,78,10,3,3"
        )
        assert parse_play_report(text)[date(2026, 9, 27)] == {
            "installs": 10,
            "deletions": 3,
            "devices": 78,
        }

    def test_чужой_заголовок_отказ(self):
        with pytest.raises(UnknownReportFormat):
            parse_play_report("Foo,Bar\n2026-09-15,12")

    def test_bom_в_заголовке(self):
        # Файл приезжает в UTF-16 с BOM; после декодирования метка остаётся
        # первым символом заголовка и портила бы имя первой колонки.
        text = "﻿" + play_file("2026-09-15,com.blagoustroy.app,10,-1,0,100")
        assert parse_play_report(text)[date(2026, 9, 15)]["installs"] == 10
