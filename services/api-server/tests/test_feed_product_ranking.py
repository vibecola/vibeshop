"""Балл товара: веса, две ставки воронки, сглаживание, холодный объект."""
from datetime import UTC, datetime, timedelta

from app.services.feed.product_ranking import (
    ALGO,
    DEFAULT_CART_RATE,
    ProductCandidate,
    mean_rates,
    score_product_candidates,
)

NOW = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)


def candidate(**kw) -> ProductCandidate:
    base = dict(id=1, author_key="company:1", quality_score=0.0, created_at=NOW,
                impressions_30d=0, views_30d=0, cart_30d=0, manual_rank=None)
    return ProductCandidate(**{**base, **kw})


def score_one(**kw) -> float:
    c = candidate(**kw)
    return score_product_candidates([c], now=NOW, tau_days=45,
                                    ctr_smoothing=100, cart_smoothing=20)[c.id]


def test_algo_name():
    assert ALGO == "products_v3"


def test_cold_object_gets_exactly_half_of_the_performance_weight():
    # Нет ни показов, ни открытий: обе сглаженные ставки равны среднему, то есть
    # нормированы в 0.5. Свежий товар с нулевой заполненностью: 0.10 + 0.40×0.5.
    assert score_one() == round(0.10 * 1.0 + 0.40 * 0.5, 6)


def test_quality_is_the_biggest_single_lever():
    empty = score_one()
    filled = score_one(quality_score=100.0)
    assert round(filled - empty, 6) == 0.50


def test_freshness_decays_but_never_vanishes():
    old = score_one(created_at=NOW - timedelta(days=365))
    fresh = score_one()
    assert old < fresh
    assert old > 0.40 * 0.5  # слагаемое свежести положительно даже через год


def test_cart_moves_the_score_on_its_own():
    # Одинаковые показы и открытия, разная корзина.
    seen = dict(impressions_30d=1000, views_30d=100)
    low = score_one(**seen, cart_30d=0)
    high = score_one(**seen, cart_30d=100)
    assert high > low
    # Корзина весит 0.4 от слагаемого реакции, то есть не больше 0.16 балла.
    assert round(high - low, 6) <= round(0.40 * 0.4, 6)


def test_performance_is_capped_at_twice_the_mean():
    crowd = [candidate(id=i, impressions_30d=1000, views_30d=50, cart_30d=5) for i in range(2, 40)]
    star = candidate(id=1, impressions_30d=1000, views_30d=1000, cart_30d=1000)
    scores = score_product_candidates([star, *crowd], now=NOW, tau_days=45,
                                      ctr_smoothing=100, cart_smoothing=20)
    # Потолок: вдвое лучше среднего даёт ровно всё слагаемое реакции.
    assert scores[star.id] == round(0.10 * 1.0 + 0.40 * 1.0, 6)


def test_smoothing_protects_from_tiny_denominators():
    crowd = [candidate(id=i, impressions_30d=1000, views_30d=50) for i in range(2, 40)]
    lucky = candidate(id=1, impressions_30d=2, views_30d=2)  # «CTR 100%» на двух показах
    # Корзину нейтрализуем огромным порогом: при нуле корзины у всех её
    # слагаемое зависело бы от числа открытий (два открытия без корзины
    # наказываются слабее, чем пятьдесят) и примешивало бы к проверке
    # сглаживания CTR посторонние ≈0.05.
    scores = score_product_candidates([lucky, *crowd], now=NOW, tau_days=45,
                                      ctr_smoothing=100, cart_smoothing=10**9)
    typical = scores[crowd[0].id]
    # Без сглаживания «CTR 100%» на двух показах упёрся бы в потолок «вдвое
    # лучше среднего» и дал всё слагаемое CTR: отрыв был бы около 0.12.
    assert typical < scores[lucky.id] < typical + 0.06


def test_cart_threshold_decides_how_much_the_cart_is_heard():
    # Объект с сорока открытиями и нулём корзины заметно хуже среднего. Порог 20
    # даёт этому факту голос, порог 100 почти стирает его, подтягивая объект к
    # среднему: на сорока открытиях сотня означала бы «корзина ни на что не
    # влияет». Сравниваем объект НИЖЕ среднего, иначе обе оценки упрутся в
    # потолок «вдвое лучше среднего» и станут неразличимы.
    c = candidate(id=1, impressions_30d=1000, views_30d=40, cart_30d=0)
    crowd = [candidate(id=i, impressions_30d=1000, views_30d=100, cart_30d=20) for i in range(2, 40)]
    loose = score_product_candidates([c, *crowd], now=NOW, tau_days=45,
                                     ctr_smoothing=100, cart_smoothing=20)[1]
    strict = score_product_candidates([c, *crowd], now=NOW, tau_days=45,
                                      ctr_smoothing=100, cart_smoothing=100)[1]
    assert strict > loose


def test_manual_bonus_is_worth_twenty_points_of_quality():
    # Первое место — 0.10 балла, то есть 20 баллов заполненности при весе 0.50.
    # При 0.20 оно стоило 40, и компания с первым местом стояла над любой
    # карточкой любой другой компании.
    assert round(score_one(manual_rank=1) - score_one(), 6) == 0.10
    assert round(score_one(quality_score=20.0) - score_one(), 6) == 0.10
    assert score_one(manual_rank=4) < score_one(manual_rank=1)


def test_mean_rates_fall_back_to_priors_on_empty_analytics():
    ctr, cart = mean_rates([candidate()])
    assert ctr == 0.05 and cart == DEFAULT_CART_RATE


def test_naive_created_at_from_a_timestamp_column_is_treated_as_utc():
    """mydb.products.created_at — timestamp without time zone: без нормализации
    вычитание из времени ранжирования (с поясом) падало TypeError, и вся лента
    товаров отвечала 500."""
    naive = candidate(created_at=NOW.replace(tzinfo=None) - timedelta(days=10))
    aware = candidate(created_at=NOW - timedelta(days=10))
    kwargs = dict(now=NOW, tau_days=45, ctr_smoothing=100, cart_smoothing=20)
    assert score_product_candidates([naive], **kwargs)[1] == score_product_candidates([aware], **kwargs)[1]
