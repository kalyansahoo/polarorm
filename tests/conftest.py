"""Shared pytest fixtures."""
from __future__ import annotations

import pytest

from polarorm.registry import registry


@pytest.fixture(autouse=True)
def isolate_registry():
    """
    Clear the model registry before each test, then restore the pre-import
    state afterwards.  This ensures:
    - No name collisions between tests that create same-named local Model classes.
    - Module-level models in other test files don't bleed into unrelated tests.

    Tests that need specific models in the registry should import or define them
    directly in the test function body.
    """
    snapshot = dict(registry._models)
    registry.clear()
    yield
    registry.clear()
    registry._models.update(snapshot)
