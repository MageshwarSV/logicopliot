"""Executive Dashboard TAT counts only jobs that went into the ERP by themselves, first time."""
from datetime import datetime, timezone
from types import SimpleNamespace as NS

from app.core.dashboard_metrics import straight_through

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)


def test_auto_and_never_failed_counts():
    assert straight_through(NS(auto_erp_submitted=True, erp_failed_at=None, events=[NS(status="completed")]))


def test_submitted_by_a_person_does_not_count():
    assert not straight_through(NS(auto_erp_submitted=False, erp_failed_at=None, events=[]))


def test_failed_once_then_retried_does_not_count():
    assert not straight_through(NS(auto_erp_submitted=True, erp_failed_at=NOW, events=[]))
    assert not straight_through(NS(auto_erp_submitted=True, erp_failed_at=None, events=[NS(status="failed")]))
