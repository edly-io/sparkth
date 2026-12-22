# Document retrieval in Compose

When an author attaches documents to a conversation, Compose can answer from their content rather than from the
model's own knowledge. Retrieval is a step of the planner's, done by the `rag` agent, and it runs only when the
author's message needs the documents.

## Which documents the planner sees

Every turn lists the conversation's attached documents for the planner and its agents, each with its id and name
(`ComposeService.list_conversation_attachments`). The list holds the documents that are ready and the ones that can't
be read: still being ingested or failed. A deleted document is not listed.

## When retrieval runs

The planner decides from the `rag` agent's description, as it does for every other agent. It gives `rag` a step
before any step that draws on what the attached documents say: a question about them, a summary, or a course,
lesson or assessment built from them. It gives `rag` no step when the context already has the sections that step
needs, so a follow-up about the same sections runs no search. It never gives `rag` a step when no documents are
attached, or for chit-chat, confirmations, phrasing tweaks or anything unrelated to the documents.

## What `rag` returns

`rag` checks each document the request draws on, reads its structure and picks the sections the request needs. It
picks only sections that are not in the context yet, and none when the context already covers the request. Its
reply is data, never shown to the author. It lists the selected sections and says why any document couldn't be
read. A document that is still being ingested, failed, or is missing is explained in the conversation, not turned
into an error.

## What Compose does with the selected sections

Compose fetches the text of the selected sections and adds it to the conversation's context, which the planner and
every agent read with each model call for the rest of the turn. A section already in the context is not fetched
again. The context and the list of attached documents reach a model inside `<conversation_context>` tags, and
the planner's prompt says the author did not write what the tags hold. Without the tags, a short message such as
"thanks" reads as if the author had just attached a document.

The planner reads a short summary as the step's result. The summary lists each selected section's document
and headings, or says that no new section was added. The sections are pruned to `COMPOSE_CONTEXT_TOKEN_CAP` tokens,
oldest first. Uploaded files have their own cap of the same size.

Each reply is saved with the id and name of each document in the context and the headings of its sections, not
their text. The next message fetches the text of those sections again, so they are in its context before any step runs.
The sections of a document that is no longer attached, ready or readable are left out. An error message saves no
context, so the next message reads the reply before it. The API returns the saved documents with each reply, as
`context_documents` on a stored message and on the final message of a streamed reply.

The list under a finished reply shows every section in that reply's context, which includes the sections earlier
messages added. A reply saved before `context_documents` existed shows the sections saved in its `rag_sections`,
which new replies no longer save.

## What `rag` may read

Only documents that are attached to the conversation the turn belongs to and that the requesting user owns. The route
binds the attached documents' ids for the turn, and the document tools treat any other document as missing.
