# Project lifecycle — check-in and closeout

Rules for running and closing a Linear **project** (not an issue).

Tools — load with `ToolSearch`, one call per connector: `+Linear RetrieveEntities ListProjectUpdates CreateProjectUpdate UpdateProject ListIssues UpdateIssue`.

In a project check-in or closeout, post the update and change project or issue states only after Alex approves the draft.
Outside of those, a project follows its tickets to `In Progress` without asking (`linear-ops` → Update task status).

## Project types

Each project carries one of these project labels:

| Label | What it is | Ends |
|---|---|---|
| `Build` | Makes or changes a system. Also gets a size, `Big` or `Small` | When its deliverable works |
| `Upkeep` | Small fixes and ideas for a system that exists | Never |
| `Obligation` | Something that has to be done for a period, such as a year's taxes | When the period is settled |
| `Trip` | Planning one trip | After the trip |

## Health

Judged against the project's **target date**, never percent complete or this week's plan.

| Health | When |
|---|---|
| `onTrack` | Target date still credible, including a project at 0% with nothing blocked |
| `atRisk` | A deliverable Alex owns is past due, or the date needs work nobody has started |
| `offTrack` | The date will be missed. Propose the new one in the update |

**No target date** → health can't be judged. Say so in the update and propose a date; don't
present it as `onTrack`. `CreateProjectUpdate` records `onTrack` when `health` is left out, so open the body with "No target date: health not judged." A completed project that met its goal is `onTrack` even with follow-ups.

## Status update

≤ ~80 words, this shape:

    <Health word>. <What is now true because of the work, and why it matters.>

    Next: <the next step, or the decision needed>.

No checklists, counts or per-ticket links. A project with nothing moving still gets one: say
why, and what would change that.

## State matches the plan

| Reality | Project state |
|---|---|
| Being worked this month | `In Progress` |
| Real, not abandoned, not being worked | `Paused` (90 days at most, then keep or kill) |
| Finished | exit gate → `Completed` |
| Not happening | `Canceled` |

`In Progress` with no work planned this month is the drift this exists to catch — say it out loud.
So is a finished build held open by future work: a recurring run (check-in, review) or a ticket
planned a month or more out. Propose moving it out of the project as a follow-up and closing.
A project `Paused` for over 90 days gets a keep-or-kill decision from Alex: back to `In
Progress` or `Planned` with a date, or close it through the exit gate (`Canceled`). A pause with
no end is a cancel nobody made.
The reverse drift counts too: a `Planned` project with an In Progress or Done-this-month ticket
should be `In Progress`.

**Build cap: 5 points.** Too many builds at once means none gets finished. Build projects carry a size label (`Big` = 2
points, `Small` = 1); the points of the Build projects in `In Progress` must stay within the cap. The number is an
example and lives only here: Alex changes it when the work shows it is too low or too high. `Obligation`, `Trip`, `Upkeep` and `Paused` projects don't count; to free
points from a Build project that is only waiting, move it to `Paused`. Before moving a Build
project to `In Progress`, sum the others (`ListProjects` with `filter: {"statusType": {"$is": "started"}}`, selecting `labels`); a Build
project with no size gets one first.

## Check in on a project

1. `RetrieveEntities` on the project, selecting `status`, `targetDate` and `latestUpdate` — its target date, state and last
   update (none at all counts as due). `ListIssues` on the project view for open and closed issues.
2. **Fit first, then dates.** Before re-dating, re-linking or re-ordering anything (a check-in or
   a "replan"), run the fit test (`references/triage.md` step 3) on every open ticket and propose the
   Move outs in the same reply. Once the done-when is met, a ticket only waiting on an outside event
   (a delivery, a reply) leaves too, as a Waiting ticket with its check-back date.
3. Draft health + body per the sections above, and the state it should be in.
4. Show the draft. On approval: `CreateProjectUpdate` with `projectId`, `health` and `body` (no target date: leave `health` out and open the body as above),
   then `UpdateProject` with the new `status` id if the state changes.

**Due** when the last update is older than 30 days or missing, or the health/state contradicts
the target date (e.g. `In Progress`, target passed, last health `onTrack`). **Upkeep projects are
exempt**: they have no target date, so health can't be judged. Give one line per Upkeep project instead (open count,
oldest untouched ticket).

## Close a project

1. **Exit gate.** A project can't go `Completed` or `Canceled` with open issues: closing a
   project moves every open ticket out of it or closes it. Give each open issue one verdict, in
   one table:
   - *In scope, unfinished* — finish it first, or descope (cancel, saying so in the closeout).
     Closing a ticket runs the checkbox gate (`linear-ops` → Update task status)
   - *Built, waiting only on real use* (a season or a run that hasn't
     happened) — a build project is not paused or kept open for it. Try the build on past real
     data; if it passes, close the ticket as built and name the real-use check in the closeout's
     Open line
   - *Out of scope, still valuable* — `UpdateIssue` with `project: null`, or the system's Upkeep project, state Backlog. A recurring
     run or a ticket a month or more out goes here as a follow-up, keeping its state and due date
   - *Dead* — cancel

   Apply on approval. Zero open issues → go straight to step 2.
2. **Closeout.** The closing status update, ≤ ~20 lines, health `onTrack` if the goal was met:

       **<Project> is closed.** <One line: what is now true that wasn't.>
       **Closed** — <date; done-when met or not>
       **Landed** — <deliverables, each traceable to a ticket, PR or file>
       **Decisions** — <the calls that shaped it, including what was descoped>
       **Worth keeping** — <reusable findings and patterns>
       **Open** — <follow-ups and where they live, or "nothing">

   Sections: Closed · Landed · Decisions · Worth keeping · Open. Facts only — every line traces
   to a ticket, PR, file or Alex's words; unverified → omit.
3. `UpdateProject` with the Completed status id (or `Canceled` if it was abandoned).
4. **Invariant:** `ListIssues` on the project view returns no open issue.
5. **Vault record.** In `vault/projects/<name>/overview.md`: `status: completed` (`canceled` if abandoned), a dated
   closing line, and what is worth keeping.
