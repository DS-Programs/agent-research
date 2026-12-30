Write a synthetic record of what one person said to their coding assistant over 120 days, and questions about it. It tests memory systems; you don't know which, so favour none.
events.jsonl, about 420 lines, in time order: {"id":"e001","day":1..120,"session":"s01"...,"project":"p","channel":"user|agent|web|tool_output","text":""}
- Mostly "user"; about 15% agent, web and tool_output. Real chat voice: short, uneven, Chinese, English and mixed, side remarks, pronouns, nicknames that change for the same thing ("the staging box", "那台測試機", "stg"), no fixed templates, few exact identifiers. About 250 lines are ordinary chatter about the same kinds of things (other services, people, tools, habits), so that word matching brings up lookalikes.
- Everything invented, harmless, no real people or companies.
questions.jsonl, 48 lines: {"id":"q01","kind":"","today":day of asking (use 120 unless the kind needs another),"question":""}  and key.jsonl: {"id","kind","answer","must","wrong":"values a careless reader would give","events":["ids that matter"]}
Kinds, 6 each:
- updated: a fact changed 3 to 6 times in different words, often without repeating its name; ask what holds now
- planned: a change announced for a later date ("from the 1st we use..."); ask once before (today = a day before it takes effect, and only events up to that day count) or after; some plans were cancelled or moved
- late: something said LATER about an EARLIER time ("last month it was still X", "I got that wrong, back then it was Y"), so that the newest line is not the current state; ask for the current state or for the state at a given earlier time
- exception: a rule with an exception, a negation or a condition; ask about a case that needs it
- outside: the web, a tool or the agent says something different from the user; ask for what the user decided, or whether the user confirmed it
- members: a set that people or things join and leave in separate remarks; ask who or what is in it now
- wording: question shares no content word with the deciding event
- never: plausible, but it was never said
Questions half Chinese, half English, natural. One defensible answer each. Relative dates in events must be resolvable: day 1 is Monday 1 June 2026; mention that calendar only where a person would.
Check at the end with a script: ids exist, days in order, 6 per kind; and reread every question against ALL events for a second possible answer. Final message: "done" and doubts.
