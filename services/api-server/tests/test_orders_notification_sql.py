"""Письмо и пуш о заказе читают матрицу уведомлений, а не колонку компании."""

import inspect

from app.repositories.notification_settings import new_order_cell_sql
from app.repositories.orders import OrdersRepository


def test_order_notification_reads_matrix():
    sql = inspect.getsource(OrdersRepository.get_order_notification)
    assert 'new_order_cell_sql("c.user_id", "email")' in sql
    assert 'new_order_cell_sql("c.user_id", "push")' in sql
    assert "c.order_email_notifications" not in sql


def test_matrix_cell_falls_back_to_the_default():
    sql = new_order_cell_sql("c.user_id", "push")
    assert "ns.user_id = c.user_id" in sql and "ns.event = 'new_order'" in sql and "ns.channel = 'push'" in sql
    assert sql.endswith(", true)")
