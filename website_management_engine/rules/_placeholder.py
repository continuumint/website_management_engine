# -*- coding: utf-8 -*-
"""Deterministic engine jobs (S3-2), registered PAUSED by default.

Plan §5 / §6: gates never pass by default and nothing runs
automatically. Each job is a pure code-level function invoked only
explicitly; this module is the *only* scheduler-facing surface and
every entry is created paused.
"""
