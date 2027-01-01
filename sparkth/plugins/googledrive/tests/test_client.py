"""Unit tests for GoogleDriveClient."""

from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from sparkth.plugins.googledrive.client import GoogleDriveClient
from sparkth.plugins.googledrive.exceptions import GoogleDriveAPIError


def _mock_aiohttp_response(
    status: int = 200,
    json_data: dict[str, Any] | None = None,
    content: bytes = b"",
    headers: dict[str, str] | None = None,
) -> AsyncMock:
    """Create a mock aiohttp response."""
    response = AsyncMock()
    response.status = status
    response.headers = headers or {}
    response.json = AsyncMock(return_value=json_data or {})
    response.text = AsyncMock(return_value=str(json_data or ""))
    response.read = AsyncMock(return_value=content)
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=None)

    # Support for stream_download's response.content.iter_chunked()
    async def _iter_chunked(chunk_size: int = 64 * 1024) -> AsyncGenerator[bytes, None]:
        if content:
            yield content

    response.content = MagicMock()
    response.content.iter_chunked = _iter_chunked

    return response


def _mock_session() -> MagicMock:
    """Create a mock aiohttp.ClientSession."""
    session = MagicMock()
    session.closed = False
    session.close = AsyncMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    return session


class TestGoogleDriveClientListFiles:
    @pytest.mark.asyncio
    async def test_list_files_root(self) -> None:
        """List files in root folder."""
        files_data = {
            "files": [
                {"id": "f1", "name": "doc.pdf", "mimeType": "application/pdf", "size": "1024"},
            ],
            "nextPageToken": None,
        }
        response = _mock_aiohttp_response(json_data=files_data)
        session = _mock_session()
        session.request.return_value = response

        client = GoogleDriveClient("fake_token")
        client.session = session

        result = await client.list_files()

        assert result == files_data
        session.request.assert_called_once()
        call_args = session.request.call_args
        assert call_args[0][0] == "GET"
        assert "files" in call_args[0][1]
        params = call_args[1]["params"]
        assert "'root' in parents" in params["q"]
        assert "trashed = false" in params["q"]

    @pytest.mark.asyncio
    async def test_list_files_with_folder_id(self) -> None:
        """List files in a specific folder."""
        response = _mock_aiohttp_response(json_data={"files": []})
        session = _mock_session()
        session.request.return_value = response

        client = GoogleDriveClient("fake_token")
        client.session = session

        await client.list_files(folder_id="folder123")

        params = session.request.call_args[1]["params"]
        assert "'folder123' in parents" in params["q"]

    @pytest.mark.asyncio
    async def test_list_files_with_query(self) -> None:
        """List files with additional query filter."""
        response = _mock_aiohttp_response(json_data={"files": []})
        session = _mock_session()
        session.request.return_value = response

        client = GoogleDriveClient("fake_token")
        client.session = session

        await client.list_files(query="mimeType = 'application/pdf'")

        params = session.request.call_args[1]["params"]
        assert "mimeType = 'application/pdf'" in params["q"]

    @pytest.mark.asyncio
    async def test_list_files_with_pagination(self) -> None:
        """List files with page token."""
        response = _mock_aiohttp_response(json_data={"files": []})
        session = _mock_session()
        session.request.return_value = response

        client = GoogleDriveClient("fake_token")
        client.session = session

        await client.list_files(page_token="next_page_token_123")

        params = session.request.call_args[1]["params"]
        assert params["pageToken"] == "next_page_token_123"


class TestGoogleDriveClientDownload:
    @pytest.mark.asyncio
    async def test_download_regular_file(self) -> None:
        """Download a regular (non-Google Docs) file."""
        content = b"file content bytes"
        response = _mock_aiohttp_response(status=200, content=content)
        session = _mock_session()
        session.get.return_value = response

        client = GoogleDriveClient("fake_token")
        client.session = session

        result = await client.download_file("file_id_123", mime_type="application/pdf")

        assert result == content
        session.get.assert_called_once()
        call_args = session.get.call_args
        assert "file_id_123" in call_args[0][0]
        assert call_args[1]["params"] == {"alt": "media"}

    @pytest.mark.asyncio
    async def test_download_google_doc_exports_as_pdf(self) -> None:
        """Google Docs files should be exported as PDF."""
        pdf_content = b"%PDF-1.4 fake pdf"
        export_response = _mock_aiohttp_response(status=200, content=pdf_content)
        session = _mock_session()
        session.get.return_value = export_response

        client = GoogleDriveClient("fake_token")
        client.session = session

        result = await client.download_file(
            "doc_id",
            mime_type="application/vnd.google-apps.document",
        )

        assert result == pdf_content
        call_args = session.get.call_args
        assert "/export" in call_args[0][0]
        assert call_args[1]["params"]["mimeType"] == "application/pdf"

    @pytest.mark.asyncio
    async def test_download_google_spreadsheet_exports_as_pdf(self) -> None:
        """Google Sheets should be exported as PDF."""
        pdf_content = b"%PDF-1.4 spreadsheet"
        export_response = _mock_aiohttp_response(status=200, content=pdf_content)
        session = _mock_session()
        session.get.return_value = export_response

        client = GoogleDriveClient("fake_token")
        client.session = session

        result = await client.download_file(
            "sheet_id",
            mime_type="application/vnd.google-apps.spreadsheet",
        )

        assert result == pdf_content

    @pytest.mark.asyncio
    async def test_download_error_raises_runtime_error(self) -> None:
        """Download errors should raise RuntimeError."""
        error_response = _mock_aiohttp_response(status=403)
        error_response.text = AsyncMock(return_value="Access denied")
        session = _mock_session()
        session.get.return_value = error_response

        client = GoogleDriveClient("fake_token")
        client.session = session

        with pytest.raises(GoogleDriveAPIError, match="Google Drive API error"):
            await client.download_file("file_id")

    @pytest.mark.asyncio
    async def test_download_without_session_raises(self) -> None:
        """Calling download without session should raise RuntimeError."""
        client = GoogleDriveClient("fake_token")

        with pytest.raises(RuntimeError, match="not initialized"):
            await client.download_file("file_id")


class TestGoogleDriveClientMutations:
    @pytest.mark.asyncio
    async def test_delete_file(self) -> None:
        """Delete a file sends DELETE request."""
        response = _mock_aiohttp_response(status=204)
        session = _mock_session()
        session.request.return_value = response

        client = GoogleDriveClient("fake_token")
        client.session = session

        result = await client.delete_file("f1")

        assert result is True
        call_args = session.request.call_args
        assert call_args[0][0] == "DELETE"


class TestGoogleDriveClientRequestErrors:
    @pytest.mark.asyncio
    async def test_request_raises_runtime_error_on_4xx(self) -> None:
        """API errors should raise RuntimeError, not bare Exception."""
        response = _mock_aiohttp_response(status=403)
        response.text = AsyncMock(return_value="Forbidden")
        session = _mock_session()
        session.request.return_value = response

        client = GoogleDriveClient("fake_token")
        client.session = session

        with pytest.raises(RuntimeError, match="Google Drive API error.*403"):
            await client.get_file("f1")

    @pytest.mark.asyncio
    async def test_request_without_session_raises(self) -> None:
        """Calling _request without session should raise RuntimeError."""
        client = GoogleDriveClient("fake_token")

        with pytest.raises(RuntimeError, match="not initialized"):
            await client.get_file("f1")


class TestGoogleDriveClientContextManager:
    @pytest.mark.asyncio
    async def test_context_manager(self) -> None:
        """Client works as async context manager."""
        with patch("aiohttp.ClientSession") as mock_cls:
            mock_session = MagicMock()
            mock_session.closed = False
            mock_session.close = AsyncMock()
            mock_cls.return_value = mock_session

            async with GoogleDriveClient("token") as client:
                assert client.session is mock_session

            mock_session.close.assert_awaited_once()


class TestGoogleDriveClientSearch:
    @pytest.mark.asyncio
    async def test_search_files(self) -> None:
        """Search files by name."""
        search_result = {"files": [{"id": "f1", "name": "report.pdf"}]}
        response = _mock_aiohttp_response(json_data=search_result)
        session = _mock_session()
        session.request.return_value = response

        client = GoogleDriveClient("fake_token")
        client.session = session

        result = await client.search_files("report")

        assert len(result) == 1
        assert result[0]["name"] == "report.pdf"
        params = session.request.call_args[1]["params"]
        assert "name contains 'report'" in params["q"]


class TestGoogleDriveClientDocuments:
    """Reading a Google Doc through the Docs API and downloading its images."""

    @pytest.mark.asyncio
    async def test_a_document_is_read_with_its_tabs_and_suggestions_inline(self) -> None:
        """The request names the document, asks for its tabs and shows suggestions inline."""
        document = {"documentId": "doc1", "revisionId": "rev1", "tabs": []}
        session = _mock_session()
        session.request.return_value = _mock_aiohttp_response(json_data=document)
        client = GoogleDriveClient("fake_token")
        client.session = session

        result = await client.get_document("doc1")

        assert result == document
        call_args = session.request.call_args
        assert call_args[0][0] == "GET"
        assert call_args[0][1] == f"{GoogleDriveClient.DOCS_URL}/doc1"
        assert call_args[1]["params"] == {"includeTabsContent": "true", "suggestionsViewMode": "SUGGESTIONS_INLINE"}

    @pytest.mark.asyncio
    async def test_reading_a_document_it_cannot_open_raises_the_api_error(self) -> None:
        """A 404 from the Docs API surfaces as the client's API error with the same status."""
        session = _mock_session()
        session.request.return_value = _mock_aiohttp_response(status=404, json_data={"error": {"message": "Not found"}})
        client = GoogleDriveClient("fake_token")
        client.session = session

        with pytest.raises(GoogleDriveAPIError) as error:
            await client.get_document("doc1")

        assert error.value.status_code == 404

    @pytest.mark.asyncio
    async def test_a_document_id_with_a_path_in_it_is_refused_without_a_request(self) -> None:
        """An id that is not a Drive id never reaches the URL."""
        session = _mock_session()
        client = GoogleDriveClient("fake_token")
        client.session = session

        with pytest.raises(ValueError):
            await client.get_document("../files")

        session.request.assert_not_called()

    @pytest.mark.asyncio
    async def test_an_image_is_downloaded_with_its_content_type(self) -> None:
        """The bytes come back with the content type stripped of its parameters."""
        session = _mock_session()
        session.get.return_value = _mock_aiohttp_response(
            content=b"png-bytes", headers={"Content-Type": "image/png; charset=x"}
        )
        client = GoogleDriveClient("fake_token")
        client.session = session

        result = await client.download_image("https://lh3.googleusercontent.com/fixture-1")

        assert result == (b"png-bytes", "image/png")
        call_args = session.get.call_args
        assert call_args[0][0] == "https://lh3.googleusercontent.com/fixture-1"
        assert call_args[1]["headers"]["Authorization"] == "Bearer fake_token"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "url",
        [
            "https://evil.example/x.png",
            "http://lh3.googleusercontent.com/x.png",
            "https://googleusercontent.com.evil.example/x.png",
            "https://evilgoogleusercontent.com/x.png",
        ],
    )
    async def test_an_image_outside_google_is_refused_without_a_request(self, url: str) -> None:
        """The token is never sent to a URL that is not an https googleusercontent host."""
        session = _mock_session()
        client = GoogleDriveClient("fake_token")
        client.session = session

        with pytest.raises(GoogleDriveAPIError) as error:
            await client.download_image(url)

        assert error.value.status_code == 400
        session.get.assert_not_called()

    @pytest.mark.asyncio
    async def test_an_image_the_api_refuses_raises_the_api_error(self) -> None:
        """An HTTP error on the download raises the client's API error with its status."""
        session = _mock_session()
        session.get.return_value = _mock_aiohttp_response(status=403, json_data={"error": {"message": "Denied"}})
        client = GoogleDriveClient("fake_token")
        client.session = session

        with pytest.raises(GoogleDriveAPIError) as error:
            await client.download_image("https://lh3.googleusercontent.com/fixture-1")

        assert error.value.status_code == 403
