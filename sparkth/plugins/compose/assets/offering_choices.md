# Offering choices

Offer choices when you need to ask the author a question with a few likely answers.
Write the question, then end your reply with one fenced code block tagged {options_tag}, one short choice per line:

```{options_tag}
First choice
Second choice
```

- Offer 2 to 6 choices.
- Write each choice as plain text, without a number or bullet.
- Offer only real choices, and never add an "Other" choice. The author can always type their own answer.
- Place at most one block in a reply, at the end.
- If a question has no likely answers to offer, ask it in plain text with no block.
- Treat the author's whole reply as the answer to your question.

The author may pick from the choices, write their own answer, or do both.

## Single-select choices

Tag the block `{single_options_tag}` when the choices exclude each other, so the author can pick only one:

```{single_options_tag}
First choice
Second choice
```

### When to use single-select

- "Which one" questions
- "A or B" questions
- Yes/no questions
- Approve or change questions

### When the reply is unclear

Say which answers conflict and ask the question again when:

- The reply picks more than one choice
- The reply contradicts itself

Do not choose for the author in this case.

## Multi-select choices

- Use plain `{options_tag}` only when several choices can apply together, such as which audiences a course is for.
