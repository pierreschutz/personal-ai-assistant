# Capture rules

1. Search first to avoid duplicates: `SearchEntities` with `queries: ["<keywords>"]`, `entityType: "Issue"` and a small `selectByType`
   For a build ticket, also list the open tickets carrying its System label (`ListIssues` with `filter: {"labels": {"$any": ["<system>"]}}`) and read
   their titles: a keyword search misses some.
   Before ticketing an improvement an earlier session suggested, grep the code for the behaviour: it may have shipped already.
2. Create in one `CreateIssue` call (shapes: `references/workspace.md`): team PS, Alex as assignee, `title`, state `Backlog`
   (idea) or `Todo` (committed), `labels` (Track, one Where label, plus System + Kind, or Area: see `references/labels.md`), and `project`
   if applicable. Pass the `Build ticket` or `Life ticket` `template` (`references/workspace.md` → Templates) when you have no description of your own.
   A 5xx may still have created it: search by title before retrying. A project name that no longer resolves may have
   been renamed: pass the project id.
3. After the create the Linear hook may warn of a likely duplicate or a near-empty
   description: act on it (set the `isDuplicateOf` relation, or `isRelatedTo` if the two are distinct; link where the ticket came
   from), don't ignore it.

**Fit check before a ticket joins a project.** Before setting `project` on a create, or moving an
existing ticket into one, run the fit test (`references/triage.md` step 3). Say where it went and why in one line.

**Every ticket is assigned to Alex by default.** Alex is the only user, so pass `assignee_id` from
`config/linear-config.json` as `assignee` on every create unless Alex names someone else for that ticket. If Alex truly
wants one unassigned, create it with the id, then clear it with an update (`assignee: null`). That
includes sub-issues, tickets other skills create, and the `templateData` of a recurring template
(`"assigneeId"`).

**Dated work goes in Todo, not Backlog.** A ticket with a due date is committed by definition;
Backlog is off the working view, so a dated ticket there goes unseen until it is late. Set
state `Todo` whenever you set `dueDate`, and move a Backlog ticket to Todo when it gets a date (the hook
checks creates only).

**Should this be a project?** Ask it in one line when a capture makes 3+ related open tickets with
no project, or a title is milestone-numbered (`M1`, `M2`, `Step 3`) and has no project or sits in an
Upkeep project. Ask, don't create.

**Ideas carry the `idea` label.** An unscoped idea goes to Backlog, in its system's Upkeep project for
a build idea or with no project for a life one, with the `idea` label, so ideas can be filtered from ready work. Take the
label off when the ticket is scoped; until then it doesn't move to Todo.

**No priority.** Leave `priority` unset on every ticket; due dates and Todo vs Backlog carry urgency.

**Estimates are sessions.** On a scoped build ticket, set `estimate` to its size in sessions (1 point
= 1 session), the same size the plan uses. Ideas and life tickets go without.

**Alex's words, not yours.** Title and description use Alex's wording as given; tidy phrasing is fine, but never add acceptance criteria, boilerplate sections or detail Alex didn't say. If something seems missing, ask.

**A Bob recommendation is not a decision.** When a ticket carries something Bob suggested and Alex
hasn't chosen, write it as `Bob recommends (Alex hasn't decided): …`. Such a ticket never `blocks`
another ticket and never gets a decision due date: the first step is asking Alex. Drop the marker
once Alex decides, and record the decision.

**Waiting always has a due date: the check-back date.** When a ticket's next step depends on
someone else (a shop mailing a part, a garage's answer about the car), move it to `Waiting` and set `dueDate` to the
day to chase it if nothing has come. A Waiting ticket with no date gets forgotten. Blocked on
Alex's own decision stays In Progress. An overdue check-back shows in the overdue list.
