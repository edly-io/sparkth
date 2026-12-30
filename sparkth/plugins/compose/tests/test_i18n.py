"""User-facing chat error messages are translated into the active locale."""

from pathlib import Path

import anthropic
import pytest
from httpx import RemoteProtocolError, Request, Response

import sparkth.plugins.compose
from sparkth.core.i18n import locale_context
from sparkth.lib.testing import AddTranslation
from sparkth.plugins.compose.routes.utils.stream_processor import streaming_error_message
from sparkth.plugins.compose.tests.helpers import MODEL_UNAVAILABLE, google_client_error

SPANISH = "La conexión se interrumpió. Inténtalo de nuevo."
MODEL_UNAVAILABLE_SPANISH = (
    "El modelo seleccionado ya no está disponible. Elige otro modelo en AI Keys o en la configuración de Compose."
)


def test_streaming_error_message_translates_with_the_active_locale(translation_catalog: AddTranslation) -> None:
    translation_catalog("The connection was interrupted. Please try again.", SPANISH)
    with locale_context("es"):
        assert streaming_error_message(RemoteProtocolError("connection dropped")) == SPANISH


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(
            anthropic.NotFoundError(
                "model: retired-model",
                response=Response(404, request=Request("POST", "https://api.anthropic.com/")),
                body=None,
            ),
            id="anthropic",
        ),
        pytest.param(google_client_error(404, "NOT_FOUND"), id="google"),
    ],
)
def test_the_model_unavailable_message_translates_with_the_active_locale(
    translation_catalog: AddTranslation, failure: Exception
) -> None:
    translation_catalog(MODEL_UNAVAILABLE, MODEL_UNAVAILABLE_SPANISH)
    with locale_context("es"):
        assert streaming_error_message(failure) == MODEL_UNAVAILABLE_SPANISH


def test_streaming_error_message_defaults_to_english() -> None:
    assert (
        streaming_error_message(RemoteProtocolError("connection dropped"))
        == "The connection was interrupted. Please try again."
    )


def test_the_plugin_locale_dir_is_registered_at_import(shipped_locale_dirs: tuple[Path, ...]) -> None:
    # The suite detaches the shipped catalog dirs for the session; the
    # import-time registration is visible in the detached snapshot.
    assert Path(sparkth.plugins.compose.__file__).parent / "locale" in shipped_locale_dirs
