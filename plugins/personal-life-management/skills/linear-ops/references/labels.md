# Labels

**Track** (required, exactly one — a single-select group): `build` or `life`. The test: does
finishing it change a system (code, skill, pipeline, docs setup) → `build`; or is it Alex
acting in everyday life (pay, book, decide, reflect, check in) → `life`. A life goal pursued by building
something (an app that helps plan trips) is `build`. The reverse holds too: using a built tool for a life goal is
`life`. The trip app shows both: a ticket that changes the app is `build` + `trip-app` + a Kind, in the trip-app
project; "plan the weekend in Aspen with it" is `life` + `travel`. Split a ticket that does both.
Some tickets overlap; pick the closer one and move on.
**The project follows the same test**: a `life` ticket that uses a built system
goes in a life project or in none, never in a milestone of the Build project that made the system.
Default from the project: Obligation and Trip projects and no-project tickets → `life`; Build projects and
Upkeep → `build`. Override per ticket when the test disagrees (a life
reflection inside a Build project is `life`).

Labels exist so a ticket can be found by what it is about and where it can be done. Five groups:
Track, System, Kind and Where are single-select (one value); Area is multi-select, up to two. The source of truth is
`plugins/personal-life-management/config/linear-labels.json`.

| Group | On | Values |
|---|---|---|
| Track | every ticket | `build`, `life` |
| System | build: required | `bob`, `trip-app`, `other` |
| Area (up to 2) | life: required · build: only when it clearly serves one | `money`, `taxes`, `health`, `career`, `home`, `travel`, `people`, `self`, `memories`, `admin` |
| Kind | build: required | `Feature`, `Improvement`, `Bug`, `Chore` |
| Where | every ticket | `cloud`, `mac`, `by-hand` |

- **System** = where the change lands: `bob` (the assistant: skills, hooks, vault setup), `trip-app` (the weekend
  trip app), `other` (anything else). A new system gets a value when it gets a folder in `vault/projects/`.
- **Area** = what the ticket is *for*: `money` (spending, investing, banking, cards),
  `taxes` (returns, estimates), `health` (medical, fitness, nutrition), `career` (job, employer paperwork, pay), `home`
  (repairs, furniture, appliances, utilities), `travel` (trips, flights, bookings), `people` (events,
  invitations, gifts), `self` (mental health, reflection, learning, hobbies),
  `memories` (photos, travel logs, keepsakes), `admin` (IDs, licenses, accounts,
  passwords, subscriptions, insurance, devices, storage, backups). One main area; add a second only where Alex would look for the ticket
  too (a refund for a flight: `travel` + `money`). Tie-breaks for the main one: paying a tax bill → `taxes`; a trip's restaurant
  booking → `travel`; a log of past trips → `memories` first, `travel` second; a laptop, a drive or a backup → `admin`
  (life) or `other` (build).
- **Kind**: `Feature` new ability, `Improvement` existing thing better, `Bug` broken, `Chore`
  config, cleanup, migration, docs, infra. Life tickets carry no Kind.
- A build takes an Area only when the work is plainly for that part of life (the trip app → `travel`).
- A ticket about something private gets the broadest area that fits, and a title that gives nothing away.

**Every create sets Track, one Where label, plus System + Kind (build) or Area (life).** A skill that
creates tickets uses its own domain and still picks its Where by the test below. The Linear hook blocks a create
missing any of these, but only in Claude Code: a ticket made in the Linear app or another client skips it.

**`idea`**: an unscoped idea parked in Backlog. Rule: `references/capture.md` → Ideas carry the `idea` label.

**Where** (exactly one per ticket): where the ticket can be done. Set it at create, and change it when work shows the ticket needs
somewhere else. Test, in order:

- `by-hand`: only Alex can do it, in an app or on a site (pay in the bank app, sign, book, a
  setting in the Linear app, a call). Bob can prepare it, but the step that finishes it is Alex's.
- `mac`: some step, including the check that it works, needs the Mac: local files, a hook seen firing, or a site where
  only the Mac's browser is signed in.
- `cloud`: otherwise. Every step can run in a cloud session with no Mac, such as Claude Code from the phone (repo
  edits with tests, Linear work, connector reads, scripts against an API).

"What can I do from here?" in a cloud session = open tickets labelled `cloud`.
