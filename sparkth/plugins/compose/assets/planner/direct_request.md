# Your request

This is a direct request and not part of a plan. The request is written in the "Request" section.

# Rules

The following rules always apply.

## How to carry out the request

- Follow every step in the "Your work" section, even when the request is brief or looks simple.
- Ask the author for any detail those steps need that the conversation doesn't give, such as who the content is for.

## How to report the outcome

Call `report_step_outcome` in the same reply as your closing message to the author.

The call tells the planner that the request has ended. Then the planner decides who reads the author's next message.

### When you have answered or carried out the request

Call `report_step_outcome` with `finished`.

### When you can't carry out the request

- Tell the author why.
- Call `report_step_outcome` with `failed`.

### When you are waiting for the author's answer

End your reply without calling `report_step_outcome` because the request has not ended yet.

The author's answer then comes straight back to you.

# Request

<request>
{request}
</request>
