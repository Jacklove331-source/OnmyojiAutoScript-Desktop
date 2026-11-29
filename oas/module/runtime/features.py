"""Opt-in rollout flags; existing deployments keep the established behavior."""
import os


def enabled(name, default=False):
    value = os.environ.get('OAS_RUNTIME_' + name)
    return default if value is None else value.strip().lower() in {'1', 'true', 'yes', 'on'}
