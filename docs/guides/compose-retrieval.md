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
lesson or assessment built from them, unless the sections that step needs are already loaded (see below). It never
gives `rag` a step when no documents are attached, or for chit-chat, confirmations, phrasing tweaks or anything
unrelated to the documents.

## What `rag` returns

`rag` checks each document the request draws on, reads its structure and picks the sections the request needs. Its
reply is data for the planner and later steps, never shown to the author: the picked sections by document id and
headings, without their text, followed by why any document couldn't be read. A document that is still being ingested, failed, or is missing is explained in the
conversation, not turned into an error.

## What the reply keeps

The stored reply keeps the sections `rag` picked from the documents the turn could read, in two forms:
`rag_sections`, the names the author sees under the reply, and `loaded_sections`, each document's id with the
chapter, section and subsection of every picked section, so the sections can be fetched again by key.

## What later messages carry

Every message carries the sections the latest replies drew on, so a follow-up such as "make it shorter" still
knows what the reply it follows was based on. The route reads `loaded_sections` from the latest
`COMPOSE_RAG_CARRYOVER_TURNS` replies that have any, newest first, and lists their headings as one turn after the
attached documents. Sections of a document that has since been removed, or isn't ready, are left out.

`rag` reads the loaded sections too and picks only the sections a request needs that aren't loaded yet, so the
sections listed under a reply are the ones it found new.

## Where the text is read

The planner and `rag` work from headings only. The sections a message has loaded are those it carries and those its
`rag` steps pick, newest first. Before any other agent's step, Compose fetches their text from the document's chunks
by document id and headings, and adds it before the step's request. The text stops at
`COMPOSE_RAG_CARRYOVER_TOKEN_BUDGET` tokens: each section is read whole or not at all, a section loaded more than
once counts once, and the oldest sections drop out first. A document the turn can't read gives no text.

## What `rag` may read

Only documents that are attached to the conversation the turn belongs to and that the requesting user owns. The route
binds the attached documents' ids for the turn, and the document tools treat any other document as missing.
