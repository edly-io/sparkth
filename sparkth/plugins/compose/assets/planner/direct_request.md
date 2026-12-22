# Ending the request

This request comes outside a plan, and the planner needs to know when it ends to decide who reads the author's next
message.

- When the request is answered or its work is delivered, call `report_step_outcome` with `finished` in the same reply
  as your closing message to the author.
- When the request can't be done, call `report_step_outcome` with `failed` in the same reply as your closing message,
  which tells the author why.
- When you asked the author something and are waiting for the answer, end your reply without `report_step_outcome`,
  so the answer comes straight back to you.

# The request

<request>
{request}
</request>
