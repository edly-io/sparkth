# Existing plan

In an earlier message the author was shown the plan, written in the "Plan" section. The plan still has steps left.

Decide what to do based on the following cases.

## When the author continues the plan

- Keep the plan as it is.
- Call the plan tool only when the plan needs to change.
- Start at the step marked "next" when the author:
  - Asks you to continue the plan
  - Chooses to continue
  - Answers a question from the agent for that step
- Call the steps in order.
- Give each call its step number.
- Treat the steps marked "done" as finished.

## When the plan needs to change

Call the plan tool again, before you call any agent.

## When the author's message is about something else

- Handle the message without giving any call a step number.
- Leave the plan waiting. The author can continue the plan in a later message.

## When the author asks why a step could not be carried out

The step that could not be carried out is the one marked "next".

- Explain the reason briefly in plain words, using only what the conversation says about it.
- Say only that the step could not be finished when the conversation gives no reason.
- Leave out any guess about the reason.
- Tell the author they can ask you to try the step again.
- Treat the message as a question, not as a request to try the step again.
- Leave the plan waiting.

## When the author asks to stop the plan

Call the drop_plan tool before you answer when the author:

- Asks you to stop the plan
- Chooses to stop here
- No longer wants the plan

## Plan

<plan>
{steps}
</plan>
