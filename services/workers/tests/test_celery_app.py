from app.celery_app import app


def test_tasks_and_beat_schedule_are_registered() -> None:
    assert {"oas.relay_outbox", "oas.close_expired_sessions", "oas.score_session"} <= set(app.tasks)
    schedule = {entry["task"] for entry in app.conf.beat_schedule.values()}
    assert schedule == {"oas.relay_outbox", "oas.close_expired_sessions"}
    assert app.conf.task_acks_late is True


def test_every_subscriber_is_a_registered_task() -> None:
    from app.jobs import SUBSCRIBERS

    for tasks in SUBSCRIBERS.values():
        assert set(tasks) <= set(app.tasks)
