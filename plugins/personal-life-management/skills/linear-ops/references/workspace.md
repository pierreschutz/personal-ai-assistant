# Workspace: hierarchy, initiatives, tools

## Hierarchy

| Level | What it is | When to use |
|-------|-----------|-------------|
| **Initiative** | Long-lived workstream (a repo or life area) | One per project/domain — set up once, open-ended |
| **Project** | Time-bounded deliverable under an initiative | Has a goal, target date, clear "done" state |
| **Issue (no project)** | One-off standalone task | Life tasks: finance, health, admin, etc. |

Find an initiative's id with `SearchEntities`, `entityType: "Initiative"`.

**Link a project to an initiative** from the project side: `UpdateProject` with `initiative: [{"type": "add", "ids": ["<initiative uuid>"]}]`.

## Tool Quick Reference

Load the ones you need first: `+Linear RetrieveEntities UpdateIssue`, `max_results` = their number.

**Reads take `PS-N`; writes take UUIDs.** `RetrieveEntities` returns the UUID as `id`. State and label names work as
`{"name": …}`; people, projects, project statuses and related issues need the UUID. Always pass `select` /
`selectByType`: without it a search returns whole descriptions.

| Action | Tool | Arguments |
|---|---|---|
| Read tickets (up to 10) | `RetrieveEntities` | `entities: [{"type": "Issue", "id": "PS-N"}]`, `selectByType: {"Issue": {"title": true, "status": true, "description": true, "project": true, "labels": true, "dueDate": true}}` |
| Read comments | `RetrieveEntities` | the same call with `selectByType: {"Issue": {"comments": {"select": {"body": true, "createdAt": true}}}}`. `QueryIssueActivity` cuts each comment short: use it only for the history of changes |
| List tickets | `ListIssues` | `view: {"type": "Team", "teamId": "<team id>", "facet": "all"}` or `{"type": "Project", "projectId": "<uuid>"}`; `filter`, `select`, `limit` (max 50), `skip` |
| Find by words | `SearchEntities` | `queries: ["<1-5 words>"]`, `entityType: "Issue"` or `"Project"`, `selectByType: {"Issue": {"identifier": true, "title": true, "status": true}}` |
| Create a ticket | `CreateIssue` | `title`, `description`, `team: {"key": "PS"}`, `assignee: {"id": "<assignee_id>"}`, `state: {"name": "Todo"}`, `labels: [{"name": "build"}, …]`, `project: {"id": "<uuid>"}`, `dueDate: {"date": "YYYY-MM-DD"}`, `estimate: {"points": 2}` |
| Change a ticket | `UpdateIssue` | `issue: {"id": "<uuid>"}` plus what changes: `state: {"name": "Done"}`, `dueDate: {"date": …}` or `null`, `project`, `description` |
| Labels on a ticket | `UpdateIssue` | `labels: [{"type": "add", "labels": [{"name": "mac"}]}, {"type": "remove", "labels": [{"name": "cloud"}]}]`: only what's listed changes |
| Duplicate, blocked, related | `UpdateIssue` | `issueRelations: [{"isDuplicateOf": "<uuid>"}]` (also `isBlockedBy`, `isBlocking`, `isRelatedTo`) |
| Link a PR | `UpdateIssue` | `links: [{"url": "<pr url>", "title": "PR #N"}]` |
| Same change on many | `BulkUpdateIssue` | `issues: [{"id": "<uuid>"}, …]` plus the change |
| Comment | `PostComment` | `target: {"type": "Issue", "id": "<uuid>"}`, `body`; edit one with `EditComment` |
| Images in a ticket | `ExtractImages`, `ViewImage` | |
| Read a project | `RetrieveEntities` | `entities: [{"type": "Project", "id": "<uuid, slug or P-PS-N>"}]`, `selectByType: {"Project": {"name": true, "status": true, "targetDate": true, "content": true, "milestones": true, "latestUpdate": true}}` |
| List projects | `ListProjects` | `view: {"type": "Team", "teamId": "<team id>"}` or `{"type": "Initiative", "initiativeId": "<uuid>"}`; `select`, `limit` (max 50), `skip` |
| Create a project | `CreateProject` | `name`, `teams: [{"id": "<team id>"}]`, `initiative: {"id": …}`, `description` (one line, 255 max), `content` (Markdown), `labels: [{"id": …}]`, `status: {"id": …}`, `targetDate: {"date": …, "resolution": null}` |
| Change a project | `UpdateProject` | `project: {"id": "<uuid>"}`, `status: {"id": …}`; `content: [{"type": "replace", "value": "…"}]`; `initiative: [{"type": "add", "ids": […]}]` |
| Post a status update | `CreateProjectUpdate` | `projectId`, `body`, `health` (`onTrack`, `atRisk`, `offTrack`; left out means `onTrack`) |
| Read status updates | `ListProjectUpdates` | `parent: {"type": "Project", "id": …}` or `{"type": "Team", "id": …}`, `limit`, `filters: {"createdAt": {"after": "YYYY-MM-DD"}}`, `select: {"body": true, "health": true, "createdAt": true, "project": true}` |
| Milestones | `CreateProjectMilestone`, `UpdateProjectMilestone` | `project: {"id": …}`, `name`, `targetDate`. A new one sorts last and can't be reordered: number names (`M2 …`) and tell Alex to drag it if order matters |
| Initiatives | `RetrieveEntities`, `SearchEntities`, `UpdateInitiative` | type `Initiative` |
| A field you don't know | `DescribeEntityTypes` | `types: ["Issue"]` |

**`ListIssues` filters:** `{"status": {"$is": ["Todo", "Waiting"]}}`, `{"statusType": {"$is": "completed"}}`,
`{"labels": {"$any": ["travel", "home"]}}` (`$all`, `$neither`), `{"project": {"$is": "<uuid>"}}` or `"missing"`,
`{"updatedAt": {"$after": "-P7D"}}`, `{"dueDate": {"$before": "YYYY-MM-DD"}}`. `page.hasMore` true: call again with `skip`.
An unsupported operator answers with the list of valid ones.

**IDs** are in `plugins/personal-life-management/config/linear-config.json`: the team (`team_id`), Alex (`assignee_id`),
and one list each for ticket labels, ticket states, project statuses, project labels and templates. An id of zeros is a
placeholder (`SKILL.md` → Workspace).

**Templates** (pass `template: {"id": …}` on the create; its values apply first, then whatever you pass overrides them).
They are optional and made once in the Linear app:

| Template | On | Sets |
|---|---|---|
| Build ticket | `CreateIssue` | `build`, assignee, "Done when" box |
| Life ticket | `CreateIssue` | `life`, assignee, "Done when" |
| Project | `CreateProject` | lead, the three goal lines |

Still pass every label on a ticket: a template may set only some of them, and the Linear hook can't check a create that
uses one. A project template creates its tickets without due dates: list them right after the create and date them. An
id that no longer resolves: `ListIssueTemplates`, `ListProjectTemplates`.

**Saved views:** read one with `ListIssues`, `view: {"type": "CustomView", "id": …}`; ids from `ListIssueViews`.

## Create a project under an initiative

One `CreateProject` call creates and links it: `name`, `teams`, `initiative`, `targetDate`, `description` (the one-line goal) and
`content` (the full text), shaped as in the table above.

`content` opens with the Goal block, labels spelled exactly `**Deliverable:** done when …`, `**Goal:** so that …`, `**Impact hypothesis:** …` (colon inside the bold). The triage and close steps look for the `**Deliverable:**` line as the project's done-when, so no other spelling (`**Deliverable.**`, `Done when:`). Upkeep projects have no deliverable and lead with `**Goal:**`.

## Raw GraphQL

For what the connector can't do (listing or deleting recurring issues; create those in the Linear app, see `recurring-issues.md`). It needs `jq`, and a personal API key from Linear's settings in the environment as `LINEAR_API_KEY`:

```bash
curl -s https://api.linear.app/graphql -H "Authorization: $LINEAR_API_KEY" -H "Content-Type: application/json" \
  -d "$(jq -n --arg q "$QUERY" --argjson v "${VARS:-null}" '{query:$q,variables:$v}')"
```

Linear rejects a query above complexity 10,000 ("Query too complex"). To dump a project's open issues with
descriptions, use `issues(first: 40, …)` with `comments(first: 10)` and leave out `relations`.
