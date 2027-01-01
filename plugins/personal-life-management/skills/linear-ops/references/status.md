# Update task status: the gates

**Read the ticket's latest record before changing its state.** Run
`git -C vault log -3 --format='%ci %s' -- tasks/PS-N.md` (and read the newest entry) before any
`UpdateIssue` that changes `state` or `dueDate`: a parallel session may have moved it minutes ago.
When it moves to In Progress to start work, also re-read its comments (`RetrieveEntities` selecting `comments`) and
`vault/tasks/PS-N.md`, even if read earlier this session.

**Still relevant? Check before the work starts.** A ticket is a claim from the day it was written, and the
system moves under it. Before building on a ticket that moves to In Progress, or before handing it to a subagent,
check three things and show a verdict for each ticket first:
1. **Shipped already?** `git -C <repo> log origin/main --oneline --grep PS-N`, plus `git log --since=<created>
   -- <files it names>`: other work often fixes half a ticket.
2. **Still true?** Re-measure the problem now (a fresh count, a search, the current code path), not the
   number in the ticket.
3. **Still worth it?** Weigh what's left against its cost. A narrowed ticket can also change System label or project.

Verdict: **still relevant** (go), **narrow** (write what's left into the description, then go) or
**obsolete** (propose Canceled with the evidence; Alex says yes).

Each move is one `UpdateIssue`: `issue: {"id": "<uuid>"}` (from the read of the ticket) plus the argument below.
- "Working on X" → `state: {"name": "In Progress"}`
- "Waiting on X" → `state: {"name": "Waiting"}`, `dueDate: {"date": "<check-back date>"}`
- "PR open" → `state: {"name": "In Review"}`
- "Done" → `state: {"name": "Done"}`, after the checkbox gate below
- "Dropped" → `state: {"name": "Canceled"}`, after the checkbox gate below
- "Duplicate of PS-M" → `issueRelations: [{"isDuplicateOf": "<uuid of PS-M>"}]`: the state moves to Duplicate by itself. State `Duplicate` alone fails ("Issues can only be moved to a duplicate state when a duplicate issue relation exists"). Read both tickets first (a report saying two are duplicates is a claim), and before the move carry anything the copy adds over to PS-M as a comment

**Close gate.** Before any move to Done or Canceled, run `python3 plugins/personal-life-management/scripts/close_gate.py PS-N`
(open `## Pending` items, done count, `## Next step`; exit 1 = items open), `RetrieveEntities` selecting `description` (the done-when
line) and `comments`, and show all three as one block before the save. The `linear-save-issue` hook refuses the
save, and a duplicate one, while an item is open: give each a verdict in `vault/tasks/PS-N.md`, then close. Without
`LINEAR_API_KEY` it can't tell which ticket an id belongs to and only leaves a note, so never skip the script.

**No closing with unchecked boxes.** Before a ticket goes Done or Canceled, retrieve it and read
its description for open `- [ ]` items. Each one gets a verdict: done (check it), its own ticket
(list it and ask, since creation needs Alex's yes), or struck with a reason
(`- [x] ~~item~~ — dropped: <why>`). Write the verdicts into the description, then close. A
ticket with no open boxes closes straight away. Plain `*` scope bullets get the same verdicts, and a
decision to do a part later keeps the ticket open: a met "Done when" line is not enough.
