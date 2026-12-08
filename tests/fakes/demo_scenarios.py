"""Compatibility re-export: demo scenarios live in application/ so frozen builds (which
exclude tests/) can still run ``--demo``."""

from application.demo_scenarios import *  # noqa: F401,F403
from application.demo_scenarios import SCENARIOS, DemoState, banner_variants, demo_state  # noqa: F401
