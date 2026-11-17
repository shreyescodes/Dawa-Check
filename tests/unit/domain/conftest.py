"""Hypothesis settings for the domain tests.

No deadline: timing varies between a laptop and CI and is not what these tests check.
"""

from __future__ import annotations

from hypothesis import HealthCheck, settings

settings.register_profile(
    "dawacheck",
    deadline=None,
    max_examples=300,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile("dawacheck")
