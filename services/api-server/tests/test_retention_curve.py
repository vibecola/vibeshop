"""Кривая удержания: какую сетку сервер выбирает и что отдаёт клиенту.

Сетка выбирается по данным, а не по настройке: десятые доли завела миграция 027
сервиса аналитики, а дни до неё и дни старше срока хранения сырья размечены
четвертями миграции 017, и досчётом их уже не закрыть. Ошибка выбора не роняет
ничего — она рисует кривую, лежащую в полу, а это на экране неотличимо от «все
уходят на первой секунде».
"""
from app.models.company_analytics import build_retention_curve


def _deciles(**overrides) -> dict:
    """Метрики дня, размеченного десятыми долями. Корзины накопительные."""
    metrics = {
        "reached_10": 900, "reached_20": 780, "reached_25": 730,
        "reached_30": 660, "reached_40": 540, "reached_50": 450,
        "reached_60": 360, "reached_70": 280, "reached_75": 240,
        "reached_80": 190, "reached_90": 120, "reached_100": 80,
    }
    metrics.update(overrides)
    return metrics


def _quarters() -> dict:
    """День до миграции 027: десятых долей не существует, четверти есть."""
    return {
        "reached_10": 0, "reached_20": 0, "reached_25": 730,
        "reached_30": 0, "reached_40": 0, "reached_50": 450,
        "reached_60": 0, "reached_70": 0, "reached_75": 240,
        "reached_80": 0, "reached_90": 0, "reached_100": 80,
    }


def test_deciles_are_used_when_they_exist():
    curve = build_retention_curve(_deciles(), base=1000)

    assert [p.share for p in curve.points] == [
        0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0
    ]
    assert [p.sessions for p in curve.points] == [
        900, 780, 660, 540, 450, 360, 280, 190, 120, 80
    ]
    # Четверти едут рядом и остаются собой: 25% и 75% не кратны десяти и из
    # десятых долей не выводятся.
    assert curve.reached_25 == 730
    assert curve.reached_75 == 240


def test_old_days_fall_back_to_quarters():
    """Ноль в reached_10 при непустых четвертях — это день до миграции 027.

    Корзины накопительные, поэтому reached_10 — самая большая из них: она
    положительна всегда, когда десятые доли вообще считались.
    """
    curve = build_retention_curve(_quarters(), base=1000)

    assert [p.share for p in curve.points] == [0.25, 0.5, 0.75, 1.0]
    assert [p.sessions for p in curve.points] == [730, 450, 240, 80]


def test_curve_never_grows_along_the_way():
    """Накопительные корзины обязаны убывать: дошедший до 80% дошёл и до 10%."""
    curve = build_retention_curve(_deciles(), base=1000)
    sessions = [p.sessions for p in curve.points]
    assert sessions == sorted(sessions, reverse=True)


def test_period_across_the_migration_falls_back_to_quarters():
    """Период с обеих сторон миграции 027 рисуется четвертями, а не долями.

    Десятые доли посчитаны только за часть дней периода, четверти — за все,
    поэтому `reached_10` оказывается МЕНЬШЕ `reached_25`. Нарисовав такой набор
    десятыми долями, экран показал бы кривую, идущую вверх: до половины объекта
    дошло бы больше людей, чем до его десятой доли. Досчёт по истории разрыв
    закрывает, но до него отчёт обязан оставаться правдой.
    """
    mixed = _deciles(
        reached_10=300, reached_20=260, reached_30=220, reached_40=180,
        reached_60=120, reached_70=90, reached_80=60, reached_90=40,
    )

    curve = build_retention_curve(mixed, base=1000)

    assert [p.share for p in curve.points] == [0.25, 0.5, 0.75, 1.0]
    sessions = [p.sessions for p in curve.points]
    assert sessions == sorted(sessions, reverse=True)


def test_empty_denominator_gives_no_points():
    """Знаменателя нет — кривой нет.

    Десять нулей на экране читаются как «никто не дошёл», хотя доходить было
    некому. Пустой список рисуется пустым состоянием, а не полом графика.
    """
    curve = build_retention_curve(_deciles(), base=0)
    assert curve.points == []
    assert curve.base == 0


def test_missing_buckets_read_as_zero_not_as_error():
    """Метрик может не быть вовсе: объект за период не открывали ни разу."""
    curve = build_retention_curve({}, base=5)
    assert [p.sessions for p in curve.points] == [0] * 10
    assert curve.reached_100 == 0
