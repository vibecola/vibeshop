"""Правка проекта ставит в очередь и синхронизацию индекса, и пересчёт заполненности."""
from unittest.mock import MagicMock, patch

from app.services.projects import ProjectService


def test_schedule_sync_also_schedules_quality_recompute():
    repo = MagicMock()
    repo.pool = MagicMock()
    service = ProjectService(repo)
    with patch("app.services.projects.schedule") as schedule, \
         patch("app.services.projects.recompute_project_quality", new_callable=MagicMock) as recompute, \
         patch("app.services.projects.fetch_and_upsert_project", new_callable=MagicMock) as upsert, \
         patch("app.services.projects.fetch_and_upsert_specialist", new_callable=MagicMock, return_value="spec-coro"):
        recompute.return_value = "quality-coro"
        upsert.return_value = "upsert-coro"
        service._schedule_typesense_project_sync(7, [3])
    recompute.assert_called_once_with(repo.pool, 7)
    scheduled = [c.args[0] for c in schedule.call_args_list]
    assert "quality-coro" in scheduled and "upsert-coro" in scheduled
