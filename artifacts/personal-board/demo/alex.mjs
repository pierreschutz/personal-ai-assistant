// Example data for the task board's demo: the projects, tickets, sessions and notes of Alex Moreau, who is fictional.
// Every date and id is worked out from `start`, the moment the demo is set at. Nothing here comes from a real account.
//   createAlex(start) → {projects, issues, updates, comments, labels, pulls, snapshot, files}, in the shapes the
//   Linear and GitHub connectors answer with.
export const START = Date.UTC(2027, 0, 28, 1, 40);   // Wednesday January 27, 2027, 17:40 in Los Angeles, the board's time zone
const DAY = 86400000, HOUR = 3600000, TZ = "America/Los_Angeles", WORKSPACE = "alexmoreau";

// The same name always gives the same hex digits, so links and ids stay put between visits.
export function hex(name, length) {
  let out = "";
  for (let round = 0; out.length < length; round++) {
    let h = 0x811c9dc5;
    for (const c of `${round}:${name}`) h = Math.imul(h ^ c.charCodeAt(0), 0x01000193) >>> 0;
    h = Math.imul(h ^ (h >>> 15), 0x2c1b3c6d) >>> 0;
    out += ((h ^ (h >>> 13)) >>> 0).toString(16).padStart(8, "0");
  }
  return out.slice(0, length);
}
export function uuid(name) {
  const h = hex(name, 32);
  return [h.slice(0, 8), h.slice(8, 12), `4${h.slice(13, 16)}`, `8${h.slice(17, 20)}`, h.slice(20)].join("-");
}

// [key, name, labels, status, started days ago, start in days, target in days, goal, milestones]
const PROJECTS = [
  ["trip", "Trip App", ["Build", "Small"], "In Progress", 25, null, 18, "Alex has planned one real weekend with the app.", ["Plan one weekend", "Use it in the car"]],
  ["bob", "Bob Setup", ["Build", "Big"], "In Progress", 24, null, 46, "Bob starts every session knowing where the last one stopped, for a month, without a reminder.", ["Notes and handoffs", "Weekly routine"]],
  ["photos", "Summer Photos", ["Build", "Small"], "In Progress", 40, null, -6, "One folder per trip, and a backup that isn't on the laptop.", []],
  ["taxes", "Taxes 2026", ["Obligation"], "In Progress", 12, null, 78, "Federal and Colorado returns filed, and the refund or payment settled.", ["Collect", "File"]],
  ["moab", "Moab Weekend", ["Trip"], "In Progress", 9, 23, 26, "Four friends, three days, two rides and everybody home by Monday.", ["Book", "Pack"]],
  ["home", "Home Upkeep", ["Upkeep"], "In Progress", 24, null, null, "Small repairs get done the month they show up.", []],
  ["rack", "Bike Rack Build", ["Build", "Small"], "Planned", null, 40, 75, "Two bikes off the floor.", []],
  ["spanish", "Spanish Before Summer", ["Build", "Small"], "Paused", 60, null, 130, "Order dinner and ask for directions without switching to English.", []],
];

// [number, project, title, state, labels, updated days ago, due in days, priority, milestone]
// A closed ticket was completed when it was last updated.
const TICKETS = [
  [41, "trip", "Warn when a pass is closed for the winter", "In Progress", "build trip-app Feature mac", 0.05, 4, 2, 1],
  [34, "trip", "Print a saved trip on one page", "Todo", "build trip-app Feature mac", 2, 11, 3, 1],
  [43, "trip", "Places within an hour never show up", "Todo", "build trip-app Bug mac", 1, null, 2, 0],
  [33, "trip", "Show saved trips at the top of the first page", "Done", "build trip-app Improvement mac", 2.1, null, 3, 0],
  [12, "trip", "Plan a weekend trip from a list of places", "Done", "build trip-app Feature mac", 9, null, 2, 0],
  [45, "trip", "Add ten places west of Glenwood Springs", "Backlog", "build trip-app Improvement mac idea", 1, null, 0, 1],
  [38, "trip", "Remember the longest drive I picked last time", "Canceled", "build trip-app Improvement mac", 6, null, 0, 0],

  [40, "bob", "Plan the week every Sunday in ten minutes", "In Review", "build bob Feature mac", 0.9, 2, 2, 1],
  [36, "bob", "Handoff is missing when the laptop goes to sleep", "Todo", "build bob Bug mac", 3, 6, 2, 0],
  [44, "bob", "One page that lists which notes are out of date", "Todo", "build bob Improvement cloud", 1.2, null, 4, 1],
  [39, "bob", "Turn the packing list into a template", "Done", "build bob Chore cloud", 1.1, null, 4, 1],
  [31, "bob", "Journal entry after every session", "Done", "build bob Feature mac", 8, null, 3, 0],
  [18, "bob", "Move old notes into the vault", "Done", "build bob Chore mac", 20, null, 3, 0],
  [17, "bob", "Labels and states in Linear", "Done", "build bob Chore cloud", 23, null, 3, 0],

  [9, "photos", "Sort July and August into one folder per trip", "Todo", "life memories mac", 19, -3, 3, null],
  [8, "photos", "Choose where the second copy lives", "Waiting", "life memories admin by-hand", 15, 5, 3, null],
  [7, "photos", "Copy everything off the old phone", "Done", "life memories by-hand", 34, null, 3, null],

  [27, "taxes", "Download the W-2 from Northwind Robotics", "Waiting", "life taxes by-hand", 5, 4, 2, 0],
  [28, "taxes", "Find the receipt for the December donation", "Todo", "life taxes mac", 5, 9, 3, 0],
  [26, "taxes", "List every form that should arrive", "Done", "life taxes cloud", 2.2, null, 2, 0],
  [29, "taxes", "File both returns", "Backlog", "life taxes by-hand", 12, 72, 2, 1],

  [30, "moab", "Book the campsite for three nights", "Done", "life travel by-hand", 1.3, null, 1, 0],
  [32, "moab", "Ask Sam and Priya who drives", "Waiting", "life travel people by-hand", 3, 1, 3, 0],
  [35, "moab", "Reserve two bikes for Saturday", "Todo", "life travel by-hand", 4, -1, 1, 0],
  [37, "moab", "Packing list for cold nights", "Todo", "life travel cloud", 2, 20, 4, 1],

  [22, "home", "Replace the furnace filter", "Done", "life home by-hand", 2.3, null, 3, null],
  [24, "home", "Kitchen tap drips at night", "Todo", "life home by-hand", 6, 3, 3, null],
  [25, "home", "Compare two quotes for the front window", "In Progress", "life home money by-hand", 1.5, 8, 3, null],
  [6, "home", "Smoke detector batteries", "Done", "life home by-hand", 37, null, 2, null],

  [42, null, "Renew the library card", "Todo", "life admin by-hand", 1.4, 16, 4, null],
  [21, null, "Book the yearly eye exam", "Done", "life health by-hand", 7, null, 3, null],
  [5, null, "Cancel the second music subscription", "Done", "life admin money by-hand", 41, null, 4, null],
  [4, null, "Birthday present for Sam", "Done", "life people by-hand", 45, null, 2, null],
  [46, null, "Learn to wax skis", "Backlog", "life self by-hand idea", 0.8, null, 0, null],
];
const STATES = {"In Progress": "started", "In Review": "started", Todo: "unstarted", Waiting: "unstarted", Backlog: "backlog",
  Done: "completed", Canceled: "canceled", Planned: "planned", Paused: "paused"};
const PRIORITY = ["None", "Urgent", "High", "Medium", "Low"];
const LABEL_GROUPS = {Track: ["build", "life"], System: ["bob", "trip-app", "other"],
  Area: ["money", "taxes", "health", "career", "home", "travel", "people", "self", "memories", "admin"],
  Kind: ["Feature", "Improvement", "Bug", "Chore"], Where: ["cloud", "mac", "by-hand"]};

// [project, days ago, health, text]
const UPDATES = [
  ["trip", 2, "onTrack", "Saved trips survive a restart, and they show up first. Alex planned the **Crested Butte** weekend with it.\n\n- Next: a warning for passes that close in winter\n- Found on the way: places within an hour never show up (PS-43)"],
  ["bob", 4, "onTrack", "Almost every session leaves a handoff now. One goes missing when the laptop sleeps (PS-36).\n\n- Next: the Sunday planning routine, which Alex is trying now"],
  ["taxes", 6, "onTrack", "The list of forms is done. Two are still to come, and one receipt is missing."],
  ["moab", 1, "atRisk", "The campsite is booked. The bikes aren't, and Saturday is filling up."],
  ["photos", 34, "offTrack", "The phone is copied. Sorting hasn't started."],
];

// [key, state, hours ago it was last active, length in hours, tickets, title, extra fields]
const SESSIONS = [
  ["passes", "open", 0.03, 1.4, [41], null, {status: "busy"}],
  ["sunday", "open", 0.3, 0.8, [40], null, {status: "waiting"}],
  ["window", "open", 2.2, 0.4, [], "Compare the two window quotes", {status: "idle"}],
  ["sleep", "no_handoff", 22, 1.1, [36], null, {auto_handoff: {outcome: "failed", detail: "The laptop went to sleep before the handoff was written"}}],
  ["template", "handoff", 26, 0.7, [39, 37], null, {}],
  ["forms", "handoff", 51, 0.9, [26], null, {}],
  ["saved", "handoff", 50, 2.1, [33], null, {}],
  ["forecast", "skipped", 73, 0.1, [], "What time does the sun set in Moab", {skip_reason: "One question, nothing changed"}],
  ["tap", "journal", 97, 0.2, [24], null, {}],
  ["letter", "no_handoff", 120, 0.3, [], null, {private: true}],
  ["journal", "handoff", 147, 1.6, [31], null, {}],
];
// What a session wrote at its end: [title, what happened, next step]
const HANDOFFS = {
  template: ["A packing list that Bob can copy", "The Moab list and the one from last summer had nineteen items in common. Those are the template now, and a trip adds its own. Alex dropped the camp chairs.", "PS-37: fill the template in for nights below freezing."],
  forms: ["Every tax form that should arrive", "Read last year's return and listed what it was made from. Two forms are still to come, and the December donation has no receipt.", "PS-28: look for the receipt in the mail from December."],
  saved: ["Saved trips come first", "The app now opens one fixed file, so a trip is still there after a restart from any folder. Saved trips show at the top of the first page. The new test failed before the fix and passes after it.", "PS-41: find out which passes close, and when."],
  journal: ["An entry after every session", "Bob writes three sentences at the end of each session. The first version repeated the handoff, so the entry now says what happened and leaves the next step out.", "PS-40: use a week of entries for the Sunday plan."],
  tap: ["Kitchen tap", "Alex sent a photo. It is the cartridge, a cheap part, and Alex will buy it on Saturday.", ""],
};

export function createAlex(start = START) {
  const at = (daysAgo) => new Date(start - daysAgo * DAY).toISOString();
  const ymd = (ms) => new Intl.DateTimeFormat("en-CA", {timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit"}).format(ms);
  const day = (inDays) => inDays == null ? null : ymd(start + inDays * DAY);
  const long = (inDays) => new Intl.DateTimeFormat("en-US", {timeZone: TZ, month: "short", day: "numeric"}).format(start + inDays * DAY);
  const slug = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-");
  const linear = (path) => ["https://linear.app", WORKSPACE, path].join("/");

  const projects = PROJECTS.map(([key, name, labels, status, started, startIn, target, goal, milestones], i) => ({
    key, id: `P-PS-${i + 1}`, uuid: uuid(`project ${key}`), name, labels, description: `**Goal:** ${goal}`,
    url: linear(`project/${slug(name)}-${hex(`project ${key}`, 12)}`), status: {name: status, type: STATES[status]},
    startedAt: started == null ? null : at(started), startDate: day(startIn), targetDate: day(target),
    milestones: milestones.map((m, n) => ({id: uuid(`milestone ${key} ${n}`), name: m, sortOrder: n})),
  }));
  const byKey = new Map(projects.map((p) => [p.key, p]));

  const issues = TICKETS.map(([number, key, title, status, labels, updated, due, priority, milestone]) => {
    const p = byKey.get(key), m = milestone == null ? null : p.milestones[milestone], id = `PS-${number}`;
    return {id, title, url: linear(`issue/${id}`), status, statusType: STATES[status], project: p?.name ?? null, projectId: p?.uuid ?? null,
      projectMilestone: m ? {id: m.id, name: m.name} : null, labels: labels.split(" "), priority: {value: priority, name: PRIORITY[priority]},
      updatedAt: at(updated), completedAt: status === "Done" ? at(updated) : null, dueDate: day(due)};
  });

  const updates = UPDATES.map(([key, ago, health, body]) => {
    const p = byKey.get(key);
    return {id: uuid(`update ${key}`), project: {id: p.uuid, name: p.name}, health, body, createdAt: at(ago), url: `${p.url}/updates`};
  });

  const files = {}, comments = {};
  const sessions = SESSIONS.map(([key, state, hours, length, tickets, title, extra]) => {
    const id = uuid(`session ${key}`), last = start - hours * HOUR, began = last - length * HOUR, journal = [];
    const ids = tickets.map((n) => `PS-${n}`), wrote = HANDOFFS[key];
    if (wrote) {
      const [heading, text, next] = wrote, date = ymd(last);
      const time = new Intl.DateTimeFormat("en-GB", {timeZone: TZ, hour: "2-digit", minute: "2-digit"}).format(began);
      const path = `notes/journal/${date}/${time.replace(":", "")}-${id.slice(0, 8)}.md`;
      files[path] = `---\ntitle: "${heading}"\ndate: ${date}\nsession: ${id.slice(0, 8)}\ntags: [journal]\n---\n\n### ${time} - ${heading}\n${text}\n`
        + (next ? `\n**Next:** ${next}\n` : "") + `\nTickets: ${ids.join(", ")}\n`;
      journal.push(path);
      if (state === "handoff") for (const t of ids) (comments[t] ||= []).push({id: uuid(`comment ${key} ${t}`), body: `Session: ${id}\n\n${text}`, createdAt: new Date(last).toISOString()});
    }
    return {id, live: state === "open", status: "closed", state, title, private: false, ticket: ids[0] ?? null, tickets: ids,
      handoff_at: state === "handoff" ? new Date(last).toISOString() : null, handoff_stale: false, skip_reason: null, journal, auto_handoff: null,
      started_at: new Date(began).toISOString(), last_activity: new Date(last).toISOString(), ...extra};
  });

  // ---------- the notes ----------
  const task = (n, goal, done, pending, decisions, next) => {
    const i = issues.find((x) => x.id === `PS-${n}`), list = (rows, mark) => rows.map((r) => `- ${mark}${r}`).join("\n");
    files[`tasks/PS-${n}.md`] = `---\ntitle: "PS-${n}: ${i.title}"\nticket: PS-${n}\nas_of: ${i.updatedAt.slice(0, 10)}\ntags: [task]\n---\n\n# PS-${n}: ${i.title}\n\n## Goal\n\n${goal}\n\n`
      + `## Done\n\n${list(done, "")}\n\n## Pending\n\n${list(pending, "[ ] ")}\n\n## Decisions\n\n${list(decisions, "")}\n\n## Next step\n\n${next}\n`;
  };
  task(41, "A place behind a closed pass says so, with the longer drive time.", ["List of the passes that close, and which places are behind them"],
    ["Show the warning next to the place", "Use the longer drive time when the pass is closed"],
    ["Opening dates are typed by hand once a year: they change, and no free service has them. Alex's call", "A closed pass doesn't hide a place. Bob's call"],
    "Write the test first: Aspen in January must show the long way round.");
  task(40, "Every Sunday, Alex has a plan for the week after ten minutes.", ["Bob reads the week's journal and the open tickets", "First try took 25 minutes, the second 12"],
    ["A third Sunday under ten minutes"], ["At most three things for the week: a longer list was ignored by Tuesday. Alex's call"],
    "Alex reads the draft plan and says what's wrong with it.");
  task(36, "No session ends without a handoff, whatever the laptop does.", ["Found the cause: the lid was closed while the handoff was being written"],
    ["Start again after a wake-up", "Say so on the board when it still fails"], ["Keep trying for one day, then ask Alex. Bob's call"],
    "Close the lid in the middle of a trial session and see what's left.");
  task(35, "Two bikes for Saturday, at a shop near the campsite.", ["Three shops compared"], ["Call the first shop when it opens"],
    ["Bob compares, Alex calls and pays. Alex's call"], "Alex calls in the morning.");

  const overview = (key, folder, text) => {
    const p = byKey.get(key), path = `projects/${folder}/overview.md`;
    files[path] = `---\ntitle: ${p.name}\nas_of: ${day(-1)}\nlinear: ${p.url}\n---\n\n# ${p.name}\n\n${text}\n`;
    return [hex(`project ${key}`, 12), path];
  };
  const docs = Object.fromEntries([
    overview("trip", "trip-app", "A small web page that answers one question: where could Alex go this weekend? Alex picks a weekend and a longest drive from Denver. The page suggests three places, with the drive time and the forecast.\n\n## Where it stands\n\nIt works, and trips are saved. Alex used it for one real weekend.\n\n| File | What it does |\n|---|---|\n| `places.csv` | 25 places, with drive times typed by hand |\n| `pick.py` | Chooses three of them |\n| `forecast.py` | Asks the weather service |\n| `store.py` | Saves the trips Alex picked |"),
    overview("bob", "bob", "The assistant itself: its instructions, its notes and its routines.\n\n## Where it stands\n\n- Notes, handoffs and the journal work\n- The Sunday plan is being tried\n- One known problem: a laptop that goes to sleep"),
    overview("moab", "moab-weekend", `Three nights from ${long(23)}, with Sam, Priya and Jo.\n\n- **Booked:** the campsite\n- **Open:** the bikes, and who drives\n- **Rides:** an easy one on Saturday, a longer one on Sunday if it's dry`),
  ]);

  const now = new Date(start), year = now.getUTCFullYear(), quarter = Math.floor(now.getUTCMonth() / 3) + 1;
  const goals = "planning/goals";
  files[`${goals}/${year}-Q${quarter}.md`] = `---
title: ${year} Q${quarter} Goals
period: Q${quarter} ${year}
---

## Area rank

| # | Area |
|---|---|
| 1 | Side projects |
| 2 | Health |
| 3 | Travel |
| — | cutline |
| 4 | Home |
| 5 | Money |

## Above the line

### Side projects

| Goal | Type | Done by | Forcing function |
|---|---|---|---|
| Use the trip app for two real weekends (PS-41) | Finish | One by ${long(-4)}; the second by ${long(13)} | Sam is waiting for a place to go |
| Plan every week on a Sunday (PS-40) | Habit | Four Sundays in a row, by ${long(25)} | A reminder on Sunday at 18:00 |

### Health

| Goal | Type | Done by | Forcing function |
|---|---|---|---|
| Run 6 miles without stopping | Finish | 5 miles by ${long(10)}; 6 miles by ${long(44)} | A run with the Saturday group |

### Travel

| Goal | Type | Done by | Forcing function |
|---|---|---|---|
| Three days in Moab with friends (PS-35) | Finish | Bikes reserved by ${long(2)} | The campsite is paid |

## Below the line

| # | Area | Floor |
|---|---|---|
| 4 | Home | Fix what drips or smells. Nothing else |
| 5 | Money | Taxes on time |
`;
  files[`${goals}/${year}.md`] = `---
title: ${year} Goals
status: active
---

## Goals

| Area | Goal | Status | Q${quarter} hook |
|---|---|---|---|
| Side projects | Finish three small things instead of starting ten | 🟡 | The trip app first |
| Health | Run a 10K in the fall | 🟡 | 6 miles without stopping |
| Travel | Four weekends in places I've never been | 🟡 | Moab |
| Learning | Hold a ten-minute conversation in Spanish | ⬜ | Paused until the trip app is done |
| Home | Two bikes off the floor | ⬜ | |
| Money | Know on any day what I can spend | ⬜ | |
`;
  files[`${goals}/${year - 1}.md`] = `---
title: ${year - 1} Goals
status: reviewed
---

## Goals

| Area | Goal | Status | Note |
|---|---|---|---|
| Work | Arm test program runs every night | 🟢 | Starts by itself since December |
| Health | Run 6 miles without stopping | 🟠 | Longest run: 4 miles |
| Home | Sort the summer photos | 🔴 | Moved to January |
| Learning | Finish the first Spanish course | ↪ | Picked up again after the trip app |
| Travel | See the northern lights | ❌ | Too far for a weekend |
`;

  const pull = (number, title, body, daysAgo, state) => ({number, title, body, state: state === "merged" ? "closed" : "open", draft: false,
    updated_at: at(daysAgo), pull_request: {merged_at: state === "merged" ? at(daysAgo) : null},
    repository_url: `https://api.github.com/repos/${WORKSPACE}/trip-app`, html_url: `https://github.com/${WORKSPACE}/trip-app/pull/${number}`});
  const pulls = [
    pull(6, "Warn when a pass is closed", "PS-41. The list of passes, no page change yet.", 0.1, "open"),
    pull(5, "Show saved trips first", "Closes PS-33", 2.1, "merged"),
    pull(3, "Keep saved trips in one fixed file", "Closes PS-12", 9, "merged"),
  ];

  const labels = Object.entries(LABEL_GROUPS).flatMap(([group, names]) => [{name: group, isGroup: true}, ...names.map((name) => ({name, parent: group}))])
    .concat({name: "idea"});
  const tasks = Object.keys(files).filter((f) => f.startsWith("tasks/")).map((f) => f.slice(6, -3));
  return {projects, issues, updates, comments, labels, pulls, files,
    // The board calls a snapshot stale after 30 minutes, so it is stamped when it is read.
    snapshot: (now) => ({generated_at: new Date(now).toISOString(), host: "alex-laptop", health: {checked_at: new Date(now - HOUR / 4).toISOString(), problems: []}, vault: {tasks, projects: docs}, sessions})};
}
