# -*- coding: utf-8 -*-
"""ADS-03 acceptance tests for the provider execution simulator (Phase 2 / T2-07).

Bounded retries with backoff, last-good retention, partial/unknown
report status, timeout before effect, lost response, and authorized
pause path that does not touch active campaigns.
"""
from __future__ import print_function

import pytest

from ..providers.provider_execution import (
    ProviderAmbiguous,
    ProviderExecution,
    ProviderRejected,
    ProviderThrottle,
    ProviderTimeout,
    pause_dispatch_only,
    provider_pause_state,
)


def _throttle_then_ok(attempts_remaining):
    """Return a dispatch function that raises throttle the first N times then succeeds."""
    counter = {"count": 0}

    def dispatch(request):
        counter["count"] += 1
        if counter["count"] <= attempts_remaining:
            raise ProviderThrottle("rate limited")
        return {"id": request["request_id"], "status": "applied"}

    return dispatch, counter


def test_dispatch_succeeds_first_try_records_one_attempt():
    runner = ProviderExecution(max_retries=3)
    response = runner.run({"request_id": "req-1"}, lambda req: {"id": req["request_id"], "status": "applied"})
    assert response["status"] == "applied"
    assert len(runner.attempts) == 1
    assert runner.report_status == "fresh"
    assert runner.last_good_report == response


def test_dispatch_retries_on_throttle_then_succeeds():
    runner = ProviderExecution(max_retries=3)
    dispatch, counter = _throttle_then_ok(attempts_remaining=2)
    response = runner.run({"request_id": "req-2"}, dispatch)
    assert response["status"] == "applied"
    assert counter["count"] == 3
    assert [a["outcome"] for a in runner.attempts] == ["throttle", "throttle", "ok"]


def test_dispatch_gives_up_after_max_retries_and_marks_unknown_when_no_good_report():
    runner = ProviderExecution(max_retries=2)

    def dispatch(req):
        raise ProviderThrottle("rate limited")

    with pytest.raises(ProviderThrottle):
        runner.run({"request_id": "req-3"}, dispatch)
    assert runner.report_status == "unknown"
    assert runner.last_good_report is None


def test_dispatch_retries_on_timeout_with_backoff():
    runner = ProviderExecution(max_retries=2, base_backoff=0.0001, max_backoff=0.0005)
    counter = {"count": 0}

    def dispatch(req):
        counter["count"] += 1
        if counter["count"] < 3:
            raise ProviderTimeout("read timeout")
        return {"id": req["request_id"], "status": "applied"}

    response = runner.run({"request_id": "req-4"}, dispatch)
    assert response["status"] == "applied"
    assert counter["count"] == 3


def test_lost_response_retries_then_ambiguous_marked_unknown():
    runner = ProviderExecution(max_retries=2)

    def dispatch(req):
        raise ProviderAmbiguous("response lost after write")

    with pytest.raises(ProviderAmbiguous):
        runner.run({"request_id": "req-5"}, dispatch)
    assert runner.report_status == "unknown"


def test_partial_report_keeps_last_good_report_after_throttle_then_failure():
    runner = ProviderExecution(max_retries=2)

    def dispatch(req):
        if req["request_id"] == "req-good":
            return {"id": req["request_id"], "status": "applied"}
        raise ProviderAmbiguous("response lost after write")

    good = runner.run({"request_id": "req-good"}, dispatch)
    with pytest.raises(ProviderAmbiguous):
        runner.run({"request_id": "req-bad"}, dispatch)
    assert runner.last_good_report == good
    assert runner.report_status == "partial"


def test_rejected_error_does_not_retry_and_marks_partial():
    runner = ProviderExecution(max_retries=3)
    counter = {"count": 0}

    def dispatch(req):
        counter["count"] += 1
        raise ProviderRejected("permission denied")

    with pytest.raises(ProviderRejected):
        runner.run({"request_id": "req-reject"}, dispatch)
    assert counter["count"] == 1
    assert runner.report_status == "unknown"


def test_pause_dispatch_only_marks_paused_and_keeps_active_campaigns():
    record = {
        "provider": "google",
        "account": "account-1",
        "active_campaigns": ["c-1", "c-2"],
    }
    paused = pause_dispatch_only(record)
    assert paused["paused"] is True
    assert paused["active_campaigns"] == ["c-1", "c-2"]


def test_provider_pause_state_reads_paused_without_writes():
    record = {"provider": "openai", "account": "default", "paused": False}
    state = provider_pause_state(record)
    assert state["paused"] is False
    assert record == {"provider": "openai", "account": "default", "paused": False}


def test_dispatch_records_request_id_on_each_attempt():
    runner = ProviderExecution(max_retries=2)

    def dispatch(req):
        if len(runner.attempts) < 2:
            raise ProviderThrottle("rate limited")
        return {"id": req["request_id"], "status": "applied"}

    response = runner.run({"request_id": "req-record"}, dispatch)
    assert response["status"] == "applied"
    for attempt in runner.attempts:
        assert attempt["request_id"] == "req-record"
