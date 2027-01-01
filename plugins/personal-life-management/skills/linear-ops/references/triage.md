# Triage a project

"Triage the tickets in <project>":
1. Dump its open tickets in one raw GraphQL call (see `references/workspace.md` → Raw GraphQL): `project(id: "<slug id>")
   { issues(first: 40, filter: {state: {type: {nin: ["completed","canceled","duplicate"]}}}) { … description
   comments(first: 3) attachments … } }`. Without an API key, `ListIssues` on the project view.
2. Before calling a ticket stale, done or unreproducible, run `git -C <repo> log origin/main --oneline
   --grep PS-N` and read `vault/tasks/PS-N.md`: a fix can land without the ticket moving. For each In Review ticket, check its PR with
   `gh pr view` (state, CI, age).
3. **Fit test** each open ticket against the project's `**Deliverable:**` line: stays only if the
   project can't be called done without it. A ticket the project merely caused fails: for the trip app, "save a trip
   and find it after a restart" stays, and "book the cabin it suggested" goes. Propose a failing ticket as **Move
   out**, to the project its own test points to or to no project, labels and dates unchanged. Don't leave "related but
   not needed" in and ask; propose the move.
   A ticket narrowed in an earlier triage gets its System label and project re-checked against what's left.
4. Show one table grouped Close / Move out / Fix state or labels / Needs Alex / Leave, and ask once.
5. Apply: the close and checkbox gates (`references/status.md`) before each close, and a one-line reason comment on each close.
