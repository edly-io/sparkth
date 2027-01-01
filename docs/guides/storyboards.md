# Storyboards

A storyboard is the author's plan for a course, written in a document such as a Google Doc. Sparkth reads it, plans the
course with the author's approval, and builds the course in an LMS. This page explains how a plugin supplies the source
to read and the LMS to build in, and where the code for each lives.

## Terminology

| Term                  | Meaning                                                                                                                                 |
|-----------------------|-----------------------------------------------------------------------------------------------------------------------------------------|
| **Storyboard**        | A document in which an author lays out a course, such as a Google Doc with a heading for each module.                                   |
| **Attached document** | A document the author picked for a chat. A storyboard is attached by its link, and its source is `storyboard`.                          |
| **Storyboard agent**  | The agent of Compose, Sparkth's chat, that reads the course map of attached storyboards, then each chunk, and builds courses from them. |
| **Storyboard reader** | What a plugin registers to read the storyboards of one source, such as Google Docs.                                                     |
| **Course writer**     | What a plugin registers to create and change courses in one LMS, such as Open edX.                                                      |
| **Element**           | One part of a storyboard in reading order, such as a heading, a paragraph or an image.                                                  |
| **Element id**        | The id of an element, stable for one revision of the storyboard.                                                                        |
| **Course file**       | A file a course carries, such as an image from the storyboard, uploaded to the LMS by the course writer.                                |
| **Hook**              | A list a plugin adds items to from its `__init__`, such as a storyboard reader.                                                         |
| **Course outline**    | The plan of a course that Sparkth composes chunk by chunk, such as its sections and units. It is never shown to the author.             |
| **Attach picker**     | The Compose menu where an author attaches documents to a chat.                                                                          |
| **Change**            | One step of a course outline for a writer to apply, such as creating a section.                                                         |
| **Applied change**    | A writer's answer for one change, with a status: `applied`, `differs` or `failed`.                                                      |
| **Chunk**             | The course settings with the front matter, or one module, planned and written at once.                                                  |
| **Module**            | One chunk of a storyboard that becomes one section of the course.                                                                       |
| **Course plan**       | What the author approves before the course is built: the title, where each module starts and the shared parts.                          |
| **Course map**        | The headings and tables of the storyboards, each with its element id, which the agent plans the course from.                            |
| **Shared part**       | A part of a storyboard that several modules cite, such as an answer key. It is never placed as content.                                 |
| **Course card**       | The card in the chat that shows the course as it is built.                                                                              |

## Where the code lives

| Path                                      | What it holds                                                            |
|-------------------------------------------|--------------------------------------------------------------------------|
| `sparkth/plugins/storyboard/`             | The storyboard plugin: attaching storyboards and the two hooks.          |
| `sparkth/plugins/storyboard/lib/`         | What a reader or a writer imports: the hooks, the types and the schemas. |
| `sparkth/plugins/storyboard/lib/hooks.py` | The two registration functions and the two classes they take.            |
| `sparkth/plugins/googledrive/plugin.py`   | Registers the Google Docs storyboard reader.                             |

## Where to add code

| To add                       | Put it in                                                                                          |
|------------------------------|----------------------------------------------------------------------------------------------------|
| A storyboard reader          | The plugin that owns the source, registered with `register_storyboard_reader` from its `__init__`  |
| A course writer              | The plugin that publishes to the LMS, registered with `register_course_writer` from its `__init__` |
| Tests for a reader or writer | The `tests/` directory of the plugin that registers it                                             |

The storyboard plugin never imports the plugin that owns a reader or a writer. It finds them only through the hooks,
and only the ones the author has switched on and may use.

## How it fits together

A reader recognises the links of its source and reads them into storyboards. When no reader recognises a link, the
attach picker shows the labels of the readers the author can use.

A writer is named after its plugin. It creates a course and applies changes to it, but never publishes: the author
publishes in the LMS. A course is only built with the writer of the LMS the author names.

The author approves the course once, when its plan is saved and before the course is created. After that the agent
writes each chunk to the course as soon as it passes its check, so a stopped build keeps the modules already written
and goes on from the first one that is not.

## Read next

- [Plugin authoring reference](../reference/plugins.md): the contract of each function, the element id format and the
  file placeholders.
- [Giving Context to Compose](compose-context.md): how attached documents reach the agents.
