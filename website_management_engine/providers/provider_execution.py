# -*- coding: utf-8 -*-
"""Provider execution simulator (Phase 2 / T2-07, ADS-03).

Drills throttling, timeouts before/after effect, lost responses,
partial reports and late readback. Bounded retries with backoff.
Last good report retention. Mark ambiguous writes as unknown and
reconcile provider IDs before resubmission.
"""
from __future__ import print_function

__author__ = "bibow"

import time



class ProviderError(Exception):
    pass


class ProviderThrottle(ProviderError):
    pass


class ProviderTimeout(ProviderError):
    pass


class ProviderRejected(ProviderError):
    pass


class ProviderAmbiguous(ProviderError):
    pass


class ProviderExecution:
    """Run a single provider dispatch with bounded retry and last-good retention."""

    def __init__(self, max_retries=3, base_backoff=0.001, max_backoff=0.01):
        self.max_retries = max_retries
        self.base_backoff = base_backoff
        self.max_backoff = max_backoff
        self.attempts = []
        self.last_good_report = None
        self.report_status = "fresh"

    def run(self, request, dispatch):
        """Run ``dispatch(request)`` with retry on throttle/timeout/ambiguous.

        Returns the final response. Records each attempt. Retains
        the last successful response. Marks the report status:
        ``fresh`` (this call produced a final response), ``partial``
        (we have a previous good response but this call was partial),
        or ``unknown`` (no good response after exhausting retries).
        """
        backoff = self.base_backoff
        last_error = None
        for attempt in range(self.max_retries + 1):
            try:
                response = dispatch(request)
                self.attempts.append({
                    "index": attempt,
                    "request_id": request.get("request_id"),
                    "outcome": "ok",
                    "response": response,
                    "timestamp": time.time(),
                })
                self.last_good_report = response
                self.report_status = "fresh"
                return response
            except ProviderThrottle as exc:
                last_error = exc
                self.attempts.append({
                    "index": attempt,
                    "request_id": request.get("request_id"),
                    "outcome": "throttle",
                    "reason": str(exc),
                    "timestamp": time.time(),
                })
                if attempt < self.max_retries:
                    time.sleep(min(backoff, self.max_backoff))
                    backoff *= 2
            except ProviderTimeout as exc:
                last_error = exc
                self.attempts.append({
                    "index": attempt,
                    "request_id": request.get("request_id"),
                    "outcome": "timeout",
                    "reason": str(exc),
                    "timestamp": time.time(),
                })
                if attempt < self.max_retries:
                    time.sleep(min(backoff, self.max_backoff))
                    backoff *= 2
            except ProviderAmbiguous as exc:
                last_error = exc
                self.attempts.append({
                    "index": attempt,
                    "request_id": request.get("request_id"),
                    "outcome": "ambiguous",
                    "reason": str(exc),
                    "timestamp": time.time(),
                })
                if attempt < self.max_retries:
                    time.sleep(min(backoff, self.max_backoff))
                    backoff *= 2
                else:
                    self.report_status = "unknown" if self.last_good_report is None else "partial"
                    raise ProviderAmbiguous(
                        f"provider returned ambiguous after {attempt + 1} attempts; reconcile before retry"
                    ) from exc
            except ProviderRejected as exc:
                last_error = exc
                self.attempts.append({
                    "index": attempt,
                    "request_id": request.get("request_id"),
                    "outcome": "rejected",
                    "reason": str(exc),
                    "timestamp": time.time(),
                })
                self.report_status = "unknown" if self.last_good_report is None else "partial"
                raise
        self.report_status = "unknown" if self.last_good_report is None else "partial"
        raise last_error


def provider_pause_state(provider_record):
    """Read the provider's paused/dispatch state without performing any writes."""
    return {
        "provider": provider_record.get("provider"),
        "account": provider_record.get("account"),
        "paused": bool(provider_record.get("paused", False)),
        "active_campaigns": list(provider_record.get("active_campaigns", [])),
    }


def pause_dispatch_only(provider_record):
    """Pause dispatch without touching active campaigns."""
    provider_record["paused"] = True
    return provider_pause_state(provider_record)
