"""The statuses a failed turn answers with, and the exception each one is raised as."""

import pytest
from fastapi.testclient import TestClient

from sparkth.main import assemble_app
from sparkth.plugins.compose.exceptions import (
    AIKeyDeactivated,
    AIKeyHasNoModel,
    AIKeyNotFound,
    ProviderFailedTurn,
    TurnFailedUnexpectedly,
)

FAILURES: dict[str, tuple[type[Exception], int]] = {
    "not-found": (AIKeyNotFound, 404),
    "no-model": (AIKeyHasNoModel, 422),
    "deactivated": (AIKeyDeactivated, 409),
    "provider": (ProviderFailedTurn, 502),
    "unexpected": (TurnFailedUnexpectedly, 500),
}


async def raise_failure(kind: str) -> None:
    """Raise the exception named by ``kind`` with a sentence for the caller."""
    raise FAILURES[kind][0](f"{kind} sentence")


@pytest.fixture
def failing_client() -> TestClient:
    """A client of the assembled app with one route that raises a chosen turn failure."""
    app = assemble_app()
    app.add_api_route("/failure", raise_failure)
    return TestClient(app)


@pytest.mark.parametrize("kind", FAILURES)
def test_each_turn_failure_is_answered_with_its_own_status(failing_client: TestClient, kind: str) -> None:
    response = failing_client.get("/failure", params={"kind": kind})

    assert response.status_code == FAILURES[kind][1]
    assert response.json() == {"detail": f"{kind} sentence"}
