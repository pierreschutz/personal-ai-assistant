// A stand-in for claude.ai's connectors, so the task board runs on a plain web page with Alex's example data.
// On claude.ai a page gets Linear and GitHub through `claude.use("mcp")`. This file gives the same object, with the same
// two methods, and answers from alex.mjs. The board's own code doesn't change and doesn't know.
import { createAlex, START } from "./alex.mjs";

const NUMBERED = /^PS-\d+$/;
const clone = (v) => JSON.parse(JSON.stringify(v));
const fail = (code, message) => { throw Object.assign(new Error(message), {code, retryable: false}); };

// Linear's answers come in pages; this data always fits in one.
const page = (key, list) => ({[key]: list, hasNextPage: false});
const without = ({key: _key, milestones: _milestones, ...project}) => project;
const isProject = (p, ref) => p.id === ref || p.uuid === ref || p.name === ref;
// "-P90D" → the moment 90 days before now.
function since(span, now) {
  const m = /^-P(\d+)D$/.exec(span);
  return m ? now - Number(m[1]) * 86400000 : fail("tool_error", `the demo can't read the time span ${span}`);
}

/** data: createAlex(); now: () → ms. Returns {callTool, watchTool} as the board uses them. */
export function createStandIn(data, now) {
  const project = (ref) => data.projects.find((p) => isProject(p, ref)) ?? fail("tool_error", `Project ${ref} not found`);
  const linear = {
    list_projects: () => page("projects", data.projects.map(without)),
    get_project: ({query}) => without(project(query)),
    list_milestones: ({project: ref}) => page("milestones", project(ref).milestones),
    list_issue_labels: () => page("labels", data.labels),
    list_comments: ({issueId}) => page("comments", data.comments[issueId] ?? []),
    get_issue: ({id}) => data.issues.find((i) => i.id === id) ?? fail("tool_error", `Issue ${id} not found`),
    get_status_updates: ({project: ref, createdAt, limit = 50}) => page("statusUpdates", data.updates
      .filter((u) => (!ref || u.project.id === project(ref).uuid) && (!createdAt || Date.parse(u.createdAt) >= since(createdAt, now())))
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt)).slice(0, limit)),
    list_issues: ({project: ref, state, updatedAt, query, limit = 50}) => {
      const words = (query ?? "").toLowerCase().split(/\s+/).filter(Boolean), id = ref && project(ref).uuid;
      return page("issues", data.issues.filter((i) => (!id || i.projectId === id) && (!state || i.statusType === state)
        && (!updatedAt || Date.parse(i.updatedAt) >= since(updatedAt, now()))
        && words.every((w) => `${i.id} ${i.title} ${i.project ?? ""} ${i.labels.join(" ")}`.toLowerCase().includes(w))).slice(0, limit));
    },
  };
  function file({path}) {
    if (path === "sessions.json") return JSON.stringify(data.snapshot(now()));
    if (Object.hasOwn(data.files, path)) return data.files[path];
    return fail("tool_error", `404 Not Found: ${path}`);
  }
  const github = {
    get_me: () => ({payload: {login: "alexmoreau"}}),
    search_pull_requests: ({query}) => {
      const ids = (query.match(/"(PS-\d+)"/g) ?? []).map((q) => q.slice(1, -1)).filter((id) => NUMBERED.test(id));
      return {payload: {items: data.pulls.filter((p) => ids.some((id) => new RegExp(`\\b${id}\\b`).test(`${p.title} ${p.body}`)))}};
    },
    get_file_contents: ({path}) => {
      if (!path.endsWith("/")) return {content: [{type: "text", text: "successfully downloaded text file"}, {type: "resource", resource: {text: file({path})}}]};
      const names = new Set(Object.keys(data.files).filter((f) => f.startsWith(path)).map((f) => f.slice(path.length).split("/")[0]));
      return names.size ? {payload: [...names].map((name) => ({name, type: /\.\w+$/.test(name) ? "file" : "dir"}))} : fail("tool_error", `404 Not Found: ${path}`);
    },
  };
  const servers = {Linear: Object.fromEntries(Object.entries(linear).map(([name, answer]) => [name, (input) => ({payload: answer(input)})])), github};

  async function callTool(server, tool, input = {}) {
    const answer = Object.hasOwn(servers, server) && Object.hasOwn(servers[server], tool) ? servers[server][tool] : null;
    if (!answer) fail("not_in_manifest", `The demo has no ${server} ${tool}`);
    return clone(answer(input));
  }
  // The real one asks again at an interval and calls back with each answer.
  function watchTool(server, tool, input, handler, {refetchInterval} = {}) {
    let on = true;
    const ask = () => callTool(server, tool, input)
      .then((result) => ({type: "data", result}), (error) => ({type: "error", error})).then((event) => { if (on) handler(event); });
    ask();
    const timer = refetchInterval ? setInterval(ask, refetchInterval) : null;
    return () => { on = false; clearInterval(timer); };
  }
  return {callTool, watchTool};
}

/** A Date whose present starts at `start` and runs on from there. Dates given explicitly are untouched. */
export function shiftedDate(start, RealDate = Date) {
  const offset = start - RealDate.now();
  return class extends RealDate {
    constructor(...args) { if (args.length) super(...args); else super(RealDate.now() + offset); }
    static now() { return RealDate.now() + offset; }
  };
}

// What a link would have done. Alex's accounts don't exist, and the terminal links need a program on the reader's Mac.
export function linkNote(href) {
  if (href === "bob-resume://live") return "On Alex's laptop, this opens a page that follows every open session.";
  if (/^bob-resume:\/\/(?:inbox|work\/|project\/)/.test(href)) return "On Alex's laptop, this starts a new session in a terminal.";
  if (href.startsWith("bob-resume:")) return "On Alex's laptop, this opens the session in a terminal.";
  const host = /^https:\/\/([^/]+)/.exec(href)?.[1];
  if (host === "linear.app") return "For Alex, this opens the page in Linear.";
  if (href.startsWith("https://github.com/alexmoreau/")) return "For Alex, this opens the pull request on GitHub.";
  return null;
}

/** The GitHub repo that a page on GitHub Pages is made from: someone.github.io/repo/ → github.com/someone/repo. Else null. */
export function repoOf({hostname, pathname}) {
  const owner = /^([\w-]+)\.github\.io$/.exec(hostname)?.[1], repo = pathname.split("/")[1];
  return owner && repo ? `https://github.com/${owner}/${repo}` : null;
}

/** On claude.ai the board replaces the page's address as you move around. On a page of its own, each view gets a step in the
 *  browser's history instead, so the Back button returns to the view before. */
export function keepHistory({history, location}, first = "#dashboard") {
  const replace = history.replaceState.bind(history);
  if (!location.hash) replace(null, "", first);
  history.replaceState = (state, title, url) => url === location.hash ? replace(state, title, url) : history.pushState(state, title, url);
}

/** Makes `window` ready for the board: the clock, the connectors, and a note in place of each link that leads nowhere. */
export function install(window, start = START) {
  window.Date = shiftedDate(start);
  const mcp = createStandIn(createAlex(start), () => window.Date.now());
  window.claude = {use: async (name) => name === "mcp" ? mcp : null};
  keepHistory(window);
  const {document} = window;
  const repo = repoOf(window.location), about = document.getElementById("demo-repo");
  if (repo) { about.href = repo; about.hidden = false; }
  let timer;
  document.addEventListener("click", (event) => {
    const link = event.target.closest?.("a[href]"), note = link && linkNote(link.getAttribute("href"));
    if (!note) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    const box = document.getElementById("demo-note");
    box.textContent = note;
    box.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => { box.hidden = true; }, 4000);
  }, true);
}

if (globalThis.document) install(globalThis.window);
