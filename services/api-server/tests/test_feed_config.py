"""Константы ленты: значения из спеки и наличие миграции таблицы признаков."""
import re
from pathlib import Path

from app.config import settings

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "164_feed_object_stats.sql"


def test_feed_settings_defaults_match_spec():
    assert settings.FEED_SNAPSHOT_TTL_SECONDS == 7200
    assert settings.FEED_EXPLORE_MIN_IMPRESSIONS == 100
    assert settings.FEED_EXPLORE_EVERY == 4
    assert settings.FEED_SHUFFLE_WINDOW == 5
    assert settings.FEED_MAX_SAME_AUTHOR_RUN == 2
    assert settings.FEED_FRESHNESS_TAU_DAYS == 45
    assert settings.FEED_STATS_WINDOW_DAYS == 30
    assert settings.FEED_STATS_INTERVAL_SECONDS == 3600
    assert settings.FEED_QUALITY_INTERVAL_SECONDS == 24 * 3600
    assert settings.FEED_DEFAULT_LIMIT == 20
    assert settings.FEED_MAX_LIMIT == 50


def test_migration_creates_feed_object_stats():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS mydb.feed_object_stats" in sql
    assert re.search(r"PRIMARY KEY\s*\(\s*entity_type\s*,\s*entity_id\s*\)", sql)
    for column in ("quality_score", "quality_breakdown", "quality_version",
                   "quality_updated_at", "impressions_30d", "views_30d", "stats_updated_at"):
        assert column in sql, column


def test_product_feed_settings_defaults():
    # products_v3: пула и уценки повторов нет, лента идёт до конца раздела.
    for gone in ("FEED_PRODUCTS_POOL_WARM", "FEED_PRODUCTS_POOL_COLD", "FEED_PRODUCTS_POOL_MIN_PER_COMPANY",
                 "FEED_PRODUCTS_COMPANY_DECAY"):
        assert not hasattr(settings, gone), gone
    assert settings.FEED_PRODUCTS_MAX_ITEMS == 0
    assert settings.FEED_FEATURED_MAX_PER_COMPANY == 3
    # Порог значимости корзины отдельный от CTR: знаменатель здесь открытия.
    assert settings.FEED_CART_MIN_VIEWS == 20
    assert settings.FEED_CART_MIN_VIEWS < settings.ANALYTICS_CTR_MIN_IMPRESSIONS
