# Giving Context to Compose

A user can give Compose material to work from, such as the PDF of a course book. Compose then answers from that
material and not only from what the AI model knows. This page explains which files a user can add, how Compose finds
the right parts of a document, and how a plugin can add documents of its own.

## Terminology

| Term                  | Meaning                                                                                                  |
|-----------------------|----------------------------------------------------------------------------------------------------------|
| **Retrieval**         | Finding the parts of a document that a message needs, so that the model does not have to read all of it. |
| **Attached document** | A document that the user picked for a chat, such as a file from Google Drive.                            |
| **Uploaded file**     | A small file that the user added to a chat directly. Compose uses its text as it is, without retrieval.  |
| **Ingestion**         | Reading a new document once and storing its text in pieces, before anybody can use it.                   |
| **Chunk**             | One stored piece of the text of a document.                                                              |
| **Section**           | The text under one heading of a document. Retrieval selects whole sections.                              |
| **Agent**             | A part of Compose that does one kind of work. The `rag` agent does the retrieval.                        |
| **Planner**           | The part of Compose that reads each message and decides which agents work on it.                         |
| **Context**           | The text that Compose adds to a message for the model, such as the sections it found.                    |

RAG is short for retrieval-augmented generation, the common name for this way of working.

## Allowed file extensions

A user can add a file in two ways, and each one allows different files:

|                     | Uploaded file                      | Attached document                                                                   |
|---------------------|------------------------------------|-------------------------------------------------------------------------------------|
| Where it comes from | The user's computer                | A plugin, such as Google Drive                                                      |
| How Compose uses it | The whole text goes in the context | The `rag` agent selects the sections that are needed                                |
| Size limit          | 100 KB for all files of a chat     | Set by the plugin. Google Drive has `INGESTION_MAX_FILE_SIZE_MB`, 50 MB by default. |
| How long it is kept | 24 hours after the last message    | Until it is deleted                                                                 |

| Extension       | Uploaded file | Attached document |
|-----------------|---------------|-------------------|
| `.pdf`          | Yes           | Yes               |
| `.txt`          | Yes           | Yes               |
| `.md`           | No            | Yes               |
| `.docx`         | No            | Yes               |
| `.html`, `.htm` | No            | Yes               |

- A scanned PDF works in neither way, because it has no text to read.
- Google Docs, Sheets, Slides and Drawings have no extension. The Google Drive plugin turns them into a PDF.

To allow another extension, make these changes:

| For                | Change                                                                                                                                                                                                                                                                                                                                               |
|--------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Uploaded files     | Add the MIME type, such as `text/markdown`, to `ALLOWED_TYPES` in `sparkth/api/v1/file_upload/constants.py`, and the extension, such as `.md`, to `accept` in `frontend/plugins/compose/src/components/ui/input/UploadMenu.tsx`. Then add a function that reads the file, and call it from `upload_text`, in `sparkth/api/v1/file_upload/routes.py`. |
| Attached documents | `_REGISTRY` in `sparkth/rag/ingestion/extraction/__init__.py`, with a class that reads the file in the same folder                                                                                                                                                                                                                                   |

## An example

A user attaches a course book and writes "Write a quiz about chapter 2".

1. The planner sees that the quiz needs the book. It makes a plan with two steps: first `rag`, then the agent that
   writes the quiz.
2. The `rag` agent reads the headings of the book and selects the sections of chapter 2.
3. The agent tells the user that it found them. When its step ends, Compose adds the text of those sections to the
   context.
4. The next agent reads the context and writes the quiz.
5. The user writes "Make it harder". The sections are still in the context, so Compose does not search again.

## Which documents the planner sees

The planner gets the id and the name of every document attached to the chat, but not its text. The status of a document
decides whether it can be used:

| Status       | Meaning                        | Listed for the planner | Can be read |
|--------------|--------------------------------|------------------------|-------------|
| `queued`     | Waiting for ingestion          | Yes                    | No          |
| `processing` | Ingestion is running           | Yes                    | No          |
| `ready`      | Ingestion is done              | Yes                    | Yes         |
| `failed`     | The document could not be read | Yes                    | No          |

The planner also sees documents that cannot be read, so that Compose can tell the user why. A deleted document is not
listed.

## When retrieval runs

The planner decides for each message, from the description of the `rag` agent:

| The message                                                        | Does `rag` run?                            |
|--------------------------------------------------------------------|--------------------------------------------|
| Asks about a document, or needs its content for a lesson or a quiz | Yes, before the step that uses the content |
| Needs only sections that are already in the context                | No                                         |
| Has nothing to do with the documents, such as "thanks"             | No                                         |
| Is in a chat without attached documents                            | No                                         |

## What `rag` returns

The `rag` agent selects sections with its tool `select_document_sections`. It then ends with one sentence for the user
that says how the search went. It never answers the message.

| How the search went                    | Is the search recorded? | Does the next step run? | What the user reads, for example                                        |
|----------------------------------------|-------------------------|-------------------------|-------------------------------------------------------------------------|
| Sections selected                      | Yes                     | Yes                     | I found the relevant sections in your documents.                        |
| The context already covers the message | No                      | Yes                     | I already have the parts of your documents I need for this.             |
| Nothing fits                           | Yes, as empty           | Yes                     | I couldn't find anything about photosynthesis in your documents.        |
| No document can be read                | No                      | No                      | I couldn't search your documents because notes.pdf is still processing. |
| Selecting failed                       | No                      | No                      | Something went wrong while searching your documents.                    |

- When nothing fits, the agent calls the tool with the documents it searched and no sections. The search is then
  recorded as one that found nothing.
- When only some documents can be read, the agent selects from those and names the others in the same sentence.

The agent finds sections by their headings, and it does not search the text below them. Clear headings in a document
give better results.

## What Compose does with the selected sections

1. **It adds their text to the context.** This happens when the step of the agent that selected them ends. The planner
   and the agents of the next steps then read them until the reply is finished.
2. **It keeps the context small.** `COMPOSE_CONTEXT_TOKEN_CAP` sets how many tokens the sections can take. A token is a
   piece of a word, the unit that AI models count text in. When there is too much, the oldest sections are removed
   first. Uploaded files have a separate limit of the same size.
3. **It saves the list of sections with the reply.** Only the headings are saved. The next message loads the text
   again, and leaves out documents that the user has removed since then.

The API returns the list as `context_documents` with each reply, and the chat shows it above the reply.

## What `rag` may read

A document has to pass both checks:

- It belongs to the user who sent the message.
- It is attached to this chat.

To the agent, any other document looks as if it does not exist. The model can therefore not reach a document of
somebody else, even if it sends the right id.

## Use the documents in an agent

An agent that only uses the documents needs no code for this. When its step starts, the sections are already in its
context. Do not add tools that search the documents, and do not ask for the content of a document in the prompt.

To write an agent, see [Compose agents](backend-plugins.md#compose-agents).

## Select sections from a plugin's tool

Most agents do not need this, because the `rag` agent already finds the sections. Use it only for a tool that selects
sections in its own way. The tool calls `select_sections` with a `SectionSelection`, which names each document by id
and each section by its headings:

```python
# sparkth/plugins/foo/tools.py
from sparkth.lib.rag import SectionRef
from sparkth.plugins.compose.lib.context import DocumentSections, SectionSelection, select_sections


async def select_foo_chapter(document_id: int, chapter: str) -> str:
    """Select the chapter of an attached document that a foo needs."""
    document = DocumentSections(document_id=document_id, sections=[SectionRef(chapter=chapter)])
    return await select_sections(SectionSelection(documents=[document]))
```

- The tool works only while Compose answers a message.
- When the call fails, the agent reads the failure and can select again.
- The agent does not read the text of the sections during the step that selects them. The agents of the next steps do.
- Compose drops the selection when the step fails, or when the agent returns the message to the planner.
- Compose records each selection it adds as a document search for analytics. When sections were selected, it also shows
  the user the updated list. The plugin needs no code for this.

The [reference](../reference/plugins.md#compose-context) says what the function returns and when it fails.

## Add documents from a plugin

A plugin can add documents from a new place, as the Google Drive plugin does. It creates the document, ingests the file
and then marks the document as ready:

```python
# sparkth/plugins/foo/service.py
import zlib
from zipfile import BadZipFile

from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.lib.documents import DocumentStatus, create_document, update_document_status
from sparkth.lib.i18n import _
from sparkth.lib.rag import ScannedPDFError, UnsupportedFileTypeError, ingest_document
from sparkth.plugins.foo.constants import FOO_PLUGIN_NAME

# What the libraries that read PDF and DOCX files raise for a damaged file.
DAMAGED_FILE_ERRORS = (AttributeError, BadZipFile, KeyError, RuntimeError, SyntaxError, ValueError, zlib.error)


async def add_document(session: AsyncSession, user_id: int, filename: str, content: bytes) -> None:
    document = await create_document(session, user_id, filename, None, FOO_PLUGIN_NAME)
    await session.commit()
    assert document.id is not None
    try:
        await ingest_document(filename, content, document.id)
    except (UnsupportedFileTypeError, ScannedPDFError) as error:
        await update_document_status(session, document.id, DocumentStatus.FAILED, str(error))
    except DAMAGED_FILE_ERRORS:
        await update_document_status(session, document.id, DocumentStatus.FAILED, _("This file is damaged"))
    else:
        await update_document_status(session, document.id, DocumentStatus.READY)
    await session.commit()
```

- The file needs one of the [allowed extensions](#allowed-file-extensions).
- A scanned PDF has no text to read, so `ingest_document` raises `ScannedPDFError`.
- A damaged file raises an error of the library that reads it. Catch these too, or the document stays queued forever.
- Ingestion can take long. Run it in a background task, not while the user waits for the response.

To let users pick these documents in the chat, add a
[Compose attachment source](frontend-plugins.md#compose-attachment-sources) in the frontend.

## Where the code lives

| Path                                     | What it holds                                                    |
|------------------------------------------|------------------------------------------------------------------|
| `sparkth/plugins/rag/`                   | The `rag` agent, its prompt and its tools.                       |
| `sparkth/plugins/compose/context/`       | The context: the sections and the uploaded files.                |
| `sparkth/plugins/compose/lib/context.py` | The public library for the context. Plugins import from here.    |
| `sparkth/plugins/compose/planner/`       | The planner.                                                     |
| `sparkth/rag/`                           | Ingestion, storage and search of documents.                      |
| `sparkth/lib/rag.py`                     | The public library for `sparkth/rag/`. Plugins import from here. |
| `sparkth/lib/documents.py`               | The public library for documents and their status.               |

## Where to add code

| To change                   | Edit                                              | Tests                            |
|-----------------------------|---------------------------------------------------|----------------------------------|
| How `rag` selects sections  | `sparkth/plugins/rag/assets/rag_prompt.md`        | `sparkth/plugins/rag/tests/`     |
| When the planner uses `rag` | The description in `sparkth/plugins/rag/agent.py` | `sparkth/plugins/rag/tests/`     |
| What goes in the context    | `sparkth/plugins/compose/context/`                | `sparkth/plugins/compose/tests/` |
| How a file type is read     | `sparkth/rag/ingestion/extraction/`               | `tests/rag/`                     |

## Troubleshooting

| Problem                                  | What to check                                                                     |
|------------------------------------------|-----------------------------------------------------------------------------------|
| Compose ignores a document               | Its status is `ready`, and it is attached to this chat.                           |
| The answer misses a part of the document | The document has headings, and the sections fit in `COMPOSE_CONTEXT_TOKEN_CAP`.   |
| A document has the status `failed`       | It has an [allowed extension](#allowed-file-extensions), and a PDF is not a scan. |

## Read next

- [Backend plugin development](backend-plugins.md): how to write a plugin and its agent.
- [RAG reference](../reference/lib.md#rag): the functions of `sparkth.lib.rag` in detail.
