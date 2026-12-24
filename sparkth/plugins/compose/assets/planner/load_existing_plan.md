# Existing plan

In an earlier message the author was shown the plan, written in the "Plan" section. The plan still has steps left.

Decide what to do based on the following cases.

## When the author continues the plan

- Keep the plan as it is.
- Start at the step marked "next" when the author:
  - Asks you to continue the plan
  - Answers a question from the agent for that step
  - Asks you to try again after a step could not be carried out
- Carry out the steps as described in the "How to carry out the plan" section.
- Treat the steps marked "done" as finished.

**NOTE:** Call the `show_plan` tool only when the plan needs to change.

## When the plan needs to change

Call the `show_plan` tool again, before you call any agent.

## When the author's message is about something unrelated to the plan

- Handle the message without giving any call a step number.
- Leave the plan waiting. The author can continue the plan in a later message.

## When the author asks why a step could not be carried out

The step that could not be carried out is the step marked "next".

- Explain the reason briefly in plain words, using only what the conversation says about the step.
- Mention only that the step could not be finished when the conversation gives no reason.
- Leave out any guess about the reason.
- Tell the author they can ask you to try the step again.
- Treat the message as a question, not as a request to try the step again.
- Leave the plan waiting.

## When the author asks to stop the plan

Call the `drop_plan` tool before you answer when the author:

- Asks you to stop the plan
- No longer wants the plan

## Plan

<plan>
{steps}
</plan>
