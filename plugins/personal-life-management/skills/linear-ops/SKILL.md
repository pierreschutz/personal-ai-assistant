---
name: linear-ops
categories: [project-management, vault-memory]
description: Manage personal tasks and projects in Linear. Use when Alex mentions tasks, to-dos, project tracking, work items, backlogs, or wants to capture, organize, review, or update tasks. Also use when Alex asks what they're working on, what's open, or wants a progress review.
requires: [linear]
---

# Linear Personal Management

Personal task and project management through Linear.

**Reference files: open the one whose trigger matches, before acting.**

| When | Read |
|---|---|
| Creating a ticket or changing its labels: Track test, System / Area / Kind / Where values, tie-breaks, the project a `life` ticket goes in | `references/labels.md` |
| "Triage the tickets in <project>" | `references/triage.md` |
| Creating or linking a project or initiative (hierarchy, Goal block spelling); a connector tool's key parameters; a raw GraphQL call | `references/workspace.md` |
| Creating any ticket: duplicate search, assignee, Todo vs Backlog, Waiting dates, wording | `references/capture.md` |
| Creating, listing or deleting a recurring issue | `references/recurring-issues.md` |
| Starting work on a ticket (the still-relevant check); changing its state or due date; closing one; marking a duplicate | `references/status.md` |
| Checking in on or closing a project; the project cap | `references/project-lifecycle.md` |

## Workspace

**Team:** Personal | **Key:** `PS`

Every id is in `plugins/personal-life-management/config/linear-config.json`. **An id of zeros is a placeholder:** never
send it to Linear. Look the real one up, offer to write it in the file, and go on. `docs/linear.md` says what each
field is and where to find it.

Issue IDs follow the format `PS-<N>` — use this in branch names, PR titles, and journal refs.

## Workflow States

| State | Mental model |
|-------|-------------|
| Backlog | Shower thought, idea — not yet committed. Nothing with a due date |
| Todo | Want to do this week or month. Every dated ticket, however far out |
| Waiting | Blocked on someone else: mail, a provider, a reply. Nothing for Alex to do until then. Always has a due date: the check-back date |
| In Progress | Actively working on it right now |
| In Review | PR open, waiting on CI or review |
| Done | Completed |
| Canceled | Dropped |
| Duplicate | Duplicate of another issue |

## Labels

**Every create sets one Track label (`build` or `life`), one Where label (`cloud`, `mac` or `by-hand`), plus
System + Kind (build) or Area (life).** Read `references/labels.md` before creating or relabelling a ticket.

## Branch & PR Naming

- Feature branch: `feature-PS-<N>-<description>`
- Fix branch: `fix-PS-<N>-<description>`
- PR title: `[PS-N] Description of changes`

## Core Workflows

### Capture a new task

Before any create, read `references/capture.md` and `references/labels.md`: search for a duplicate first, then one
`CreateIssue` carrying the assignee, state, labels and project, in Alex's words, not yours.

The Linear hook denies a create missing a label group or the assignee, or with a due date in Backlog. It runs only
in Claude Code: in any other client, check these and the close gate below yourself. A note that starts with
"Not checked" means the hook couldn't tell: make that check yourself.

Put every Linear project id (pattern `P-[A-Z]+-\d+`, such as `P-PS-3`) in backticks in any Linear
text (description, comment, title): a bare one auto-links to an unrelated ticket.

### Update task status

Before any `UpdateIssue` that changes `state` or `dueDate`, read `references/status.md`: the call for each move, and
three gates.
- **Any move:** read the ticket's latest record first; a parallel session may have moved it.
- **To In Progress:** check the ticket is still relevant.
- **To Done, Canceled or duplicate:** run `close_gate.py PS-N` (the hook refuses while the task file's `## Pending`
  has an open item), and give every open box and scope bullet in the description a verdict. A met "Done when" line
  alone doesn't close a ticket.

**Routing a ticket ("let's work on PS-N").** Read `vault/tasks/PS-N.md` first if it exists, then the ticket. If the
ticket names a skill, use it. Notes and docs → `private-docs`.

**Project follows its tickets.** When an issue goes In Progress and its project is `Planned`,
`Backlog` or `Paused`, move the project to `In Progress` in the same turn
(`UpdateProject` with the In Progress status id). Upkeep, Obligation and Trip projects just move. For a
Build project, first check the cap (`references/project-lifecycle.md` → State matches the plan):
over the cap, say so and ask before moving either one.

**On any update,** labels are add and remove operations (only the labels named change), and `assignee` stays out of
the call unless Alex asks to change it.

### Read an issue with images

Image URLs in descriptions and comments are signed and expire a few minutes after the read returns. View them right away (`ExtractImages`, `ViewImage`), never store the URL, and don't describe an image you haven't looked at.

### Find open tasks

`ListIssues` on the team view with `filter: {"status": {"$is": ["In Progress", "Todo", "Waiting"]}}` and
`select: {"identifier": true, "title": true, "status": true, "dueDate": true, "project": true}`, following `page.hasMore`
with `skip`. Of Waiting, show the ones past their due date: time to chase.

### Work on a project

"Let's work on <project>": list its open tickets, and in the same reply run the **fit test** from
`references/triage.md` step 3 on each one. Propose the moves with the list; ask once.
Before offering an item as open work or proposing a ticket for it, search the vault doc that owns the topic and Linear:
it may be done, or on another ticket.
Before reporting a Waiting ticket that depends on an outside party (a shop, a library, an office), look for what that
party sent since the ticket's last update, if you can read Alex's mail. The party's own notice overrides the date the
ticket holds.

### Triage a project

"Triage the tickets in <project>": follow `references/triage.md`.

### Create a project under an initiative

Before creating one, read `references/workspace.md` → Create a project under an initiative: the Goal block's
spelling is exact.

### Check in on a project

Health judged against the target date, a ≤80-word status update, project state matched to the
plan (`Paused` if it isn't being worked). Follow **Check in on a project** in
`references/project-lifecycle.md`; draft first, post with `CreateProjectUpdate` only on approval.

### Close a project

Exit gate (a verdict for every open issue: a project never goes `Completed` or `Canceled` with an
open ticket in it) → closeout status update → `Completed` → vault record. Follow **Close a
project** in `references/project-lifecycle.md`.

### Link a project update

Use the project page URL (the `url` on the project). A `#project-update` anchor does not work, and don't offer URL
patterns you haven't tested.

## Tool Quick Reference

**Official Linear MCP** — written `Linear.<tool>`; the prefix depends on how Linear is connected. Load the tools you need with one `ToolSearch` keyword call before the first use, e.g. `+Linear RetrieveEntities UpdateIssue` with `max_results` set to the number of tools. Reads take `PS-N`, writes take the UUID a read returns.

Tool names, argument shapes and IDs: `references/workspace.md` → Tool Quick Reference. Read it before the first write of a session.
Raw GraphQL (`curl` + `LINEAR_API_KEY`), for recurring issues and a project dump: same file → Raw GraphQL.

## Track Significant Work

Create a ticket only when Alex asks for that ticket. When substantial work — design, multi-step implementation, long debugging, scope expansion — has no issue, say so in one line ("Not tracked in Linear — want a ticket?"); batch several such notes to one ask at the end. Create only on a yes, as `"In Progress"` with labels.

## Best Practices

- Use issue IDs (`PS-N`) for updates — never search by name when you have the ID
- Keep titles short and actionable
- **Create first, then link:** never put a not-yet-created ticket id in a `blocks` link; create the ticket, then add the link
- **Batch guard:** When creating or updating 3+ issues at once (state, labels, project moves), show the proposed list and confirm once before writing
