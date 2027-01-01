### How to build each kind of activity

#### How to read answers from formatting

- A choice that formatting singles out is correct: it is highlighted, bold, coloured, underlined or ticked,
  and the other choices are not. The listing marks bold as `**…**`, a highlight as
  `[highlight #rrggbb]…[/highlight]`, a text colour as `[colour #rrggbb]…[/colour]` and an underline as
  `[underlined]…[/underlined]`.
- Highlights of different colours are different marks. A mark counts only when it covers the whole choice.
- The singled-out choices are the correct ones. Cite each choice's own element as the source that marks it
  correct.
- When the question says how many choices to pick, it decides the kind. "Select all that apply" or "choose all
  correct" gives a multiple select problem, even when one choice is singled out. "Choose one" or "pick the best
  answer" gives a single select problem.
- When the question does not say how many to pick, one singled-out choice gives a single select problem and
  several give a multiple select problem.
- Place a ticked choice whole, with its tick, and cite the choice's own element. Sparkth removes the tick from
  the choice and flags it.
- When the question says to choose one but several choices are singled out, or the formatting is not
  consistent, build the problem with no choice marked correct. Build a single select problem when the question
  says to choose one. Sparkth flags it. Never guess.

#### How to build an open response

- Use a short label the storyboard writes for a criterion or an option, such as a heading or a name, because ORA
  accepts only short labels. Place the long text as the criterion's prompt or the option's explanation.
- When the storyboard has no short form for a label, flag the open response as missing with its key in `kept_node_key`
  and the label's element in `references`. Sparkth cuts the label and keeps the full text.
- Flag a line that asks for an open response setting the outline cannot hold, such as learner training or peer
  grading options, as review later with its element in `references`.
- Flag a deadline the storyboard gives for staff grading as review later with its element in `references`. Never set
  it, because a staff step has no dates.

#### How to name a component

- Give a text component the title its screen or slide has in the storyboard, citing that element, when the title
  is not placed as content.
