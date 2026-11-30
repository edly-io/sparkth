"""Give the test caller the default role, so key routes are reachable at their own user scope."""

import pytest
from httpx import AsyncClient


@pytest.fixture
def client(client: AsyncClient, default_user_roles: object) -> AsyncClient:
    """Seeds user 1's default roles for every test that makes a request, and returns the shared ``client``."""
    return client
