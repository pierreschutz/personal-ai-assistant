"""A small Linear GraphQL client, for hooks and scripts that run without Claude's Linear connector.

Every function takes an optional `post` transport (query, variables -> `data` dict) so tests never touch
the network. The default transport reads LINEAR_API_KEY from the environment.

The hook linear-save-issue.py uses `default_post`, `open_issues` and `likely_duplicates`. The functions that change a
ticket are for scripts that run unattended.
"""
import difflib
import http.client
import json
import os
import re
import ssl
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable

API_URL = "https://api.linear.app/graphql"
TIMEOUT = 20
TEAM = "PS"

Transport = Callable[[str, dict], dict]


class LinearError(Exception):
    pass


@dataclass
class Issue:
    identifier: str
    id: str
    title: str
    state: str
    project_state: str | None
    labels: list[str]


# CA bundles tried when Python has none of its own: the python.org build ships without one until its
# "Install Certificates" step runs, so urllib failed with CERTIFICATE_VERIFY_FAILED.
CA_FALLBACKS = ("/etc/ssl/cert.pem", "/opt/homebrew/etc/ca-certificates/cert.pem", "/usr/local/etc/ca-certificates/cert.pem",
                "/etc/ssl/certs/ca-certificates.crt")


def ssl_context() -> ssl.SSLContext:
    """A verifying context. SSL_CERT_FILE/SSL_CERT_DIR and Python's own bundle win; else the first system bundle."""
    ctx = ssl.create_default_context()
    paths = ssl.get_default_verify_paths()
    has_own = (os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR")
               or (paths.openssl_cafile and os.path.exists(paths.openssl_cafile))
               or (paths.openssl_capath and os.path.isdir(paths.openssl_capath) and os.listdir(paths.openssl_capath)))
    if not has_own:
        for bundle in CA_FALLBACKS:
            if os.path.exists(bundle):
                ctx.load_verify_locations(cafile=bundle)
                break
    return ctx


def _http_post(body: bytes, key: str, timeout: float = TIMEOUT) -> dict:
    request = urllib.request.Request(
        API_URL, data=body, method="POST",
        headers={"Authorization": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout, context=ssl_context()) as response:
        return json.load(response)


def default_post(query: str, variables: dict, timeout: float = TIMEOUT) -> dict:
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        raise LinearError("LINEAR_API_KEY is not set in the environment")
    try:
        payload = _http_post(json.dumps({"query": query, "variables": variables}).encode(), key, timeout)
    except (OSError, http.client.HTTPException) as exc:  # URLError/HTTPError are OSErrors; IncompleteRead
        raise LinearError(f"Linear request failed: {exc}") from exc
    except ValueError as exc:  # a non-JSON body (proxy page, truncated reply)
        raise LinearError("Linear response is not JSON") from exc
    if not isinstance(payload, dict):
        raise LinearError("Linear response is not a JSON object")
    if payload.get("errors"):
        raise LinearError("; ".join(e.get("message", "?") for e in payload["errors"]))
    if payload.get("data") is None:
        raise LinearError("Linear response has no data")
    return payload["data"]


# Resolved ids by name, per process
_state_ids: dict[str, str] = {}
_label_ids: dict[str, str] = {}


def reset_caches() -> None:
    _state_ids.clear()
    _label_ids.clear()


ISSUE_FIELDS = """id identifier title createdAt state { name } project { status { name } }
  labels { nodes { name } }"""



def _issues_query(state: str | None, label: str | None) -> str:
    """Only the filters in use: a null comparator would match nothing."""
    params, clauses = ["$team: String!", "$after: String"], ["team: { key: { eq: $team } }"]
    if state is not None:
        params.append("$state: String!")
        clauses.append("state: { name: { eq: $state } }")
    if label is not None:
        params.append("$label: String!")
        clauses.append("labels: { name: { eq: $label } }")
    return (f"query({', '.join(params)}) {{ issues(first: 100, after: $after, filter: {{ {' '.join(clauses)} }}) "
            f"{{ nodes {{ {ISSUE_FIELDS} }} pageInfo {{ hasNextPage endCursor }} }} }}")


def _to_issue(node: dict) -> Issue:
    project = node.get("project")
    return Issue(node["identifier"], node["id"], node["title"], node["state"]["name"],
                 project["status"]["name"] if project else None,
                 [label["name"] for label in node["labels"]["nodes"]])


def _issues(state: str | None, label: str | None, post: Transport | None) -> list[Issue]:
    post = post or default_post
    query = _issues_query(state, label)
    variables = {"team": TEAM, **({"state": state} if state is not None else {}),
                 **({"label": label} if label is not None else {})}
    nodes, after = [], None
    while True:
        data = post(query, {**variables, "after": after})["issues"]
        nodes += data["nodes"]
        if not data["pageInfo"]["hasNextPage"]:
            break
        after = data["pageInfo"]["endCursor"]
    nodes.sort(key=lambda n: n["createdAt"])
    return [_to_issue(n) for n in nodes]


def issues_with_label(label: str, post: Transport | None = None) -> list[Issue]:
    """PS issues carrying `label`, oldest first."""
    return _issues(None, label, post)


def issues_in_state(state: str, label: str | None = None, post: Transport | None = None) -> list[Issue]:
    """PS issues in workflow state `state` (optionally also labelled), oldest first."""
    return _issues(state, label, post)


def issue(identifier: str, post: Transport | None = None) -> Issue:
    """One issue by its identifier (`PS-12`)."""
    post = post or default_post
    node = post(f"query($id: String!) {{ issue(id: $id) {{ {ISSUE_FIELDS} }} }}", {"id": identifier})["issue"]
    if node is None:
        raise LinearError(f"No issue {identifier}")
    return _to_issue(node)


def _resolve(cache: dict, query: str, root: str, name: str, what: str, post: Transport) -> str:
    if not cache:
        nodes = post(query, {"team": TEAM})[root]["nodes"]
        cache.update({n["name"]: n["id"] for n in nodes})
    if name not in cache:
        raise LinearError(f"No {what} named {name!r} on team {TEAM}")
    return cache[name]


def _state_id(name: str, post: Transport) -> str:
    query = """query($team: String!) { workflowStates(first: 100, filter: { team: { key: { eq: $team } } })
      { nodes { id name } } }"""
    return _resolve(_state_ids, query, "workflowStates", name, "workflow state", post)


def _label_id(name: str, post: Transport) -> str:
    query = """query($team: String!) { issueLabels(first: 250, filter: { team: { key: { eq: $team } } })
      { nodes { id name } } }"""
    return _resolve(_label_ids, query, "issueLabels", name, "label", post)


def set_state(issue: Issue, state: str, post: Transport | None = None) -> None:
    post = post or default_post
    state_id = _state_id(state, post)
    post("mutation($id: String!, $stateId: String!) { issueUpdate(id: $id, input: { stateId: $stateId })"
         " { success } }", {"id": issue.id, "stateId": state_id})


def update(issue: Issue, state: str | None = None, title: str | None = None, due: str | None = None,
           post: Transport | None = None) -> None:
    """Change any of an issue's state, title and due date (YYYY-MM-DD) in one call: all of them or none."""
    post = post or default_post
    fields = {"stateId": _state_id(state, post) if state else None, "title": title, "dueDate": due}
    data = post("mutation($id: String!, $input: IssueUpdateInput!) { issueUpdate(id: $id, input: $input) { success } }",
                {"id": issue.id, "input": {k: v for k, v in fields.items() if v is not None}})
    if not data["issueUpdate"]["success"]:
        raise LinearError(f"Linear did not update {issue.identifier}")


def add_label(issue: Issue, name: str, post: Transport | None = None) -> None:
    post = post or default_post
    label_id = _label_id(name, post)
    post("mutation($id: String!, $labelId: String!) { issueAddLabel(id: $id, labelId: $labelId)"
         " { success } }", {"id": issue.id, "labelId": label_id})


def remove_label(issue: Issue, name: str, post: Transport | None = None) -> None:
    post = post or default_post
    label_id = _label_id(name, post)
    post("mutation($id: String!, $labelId: String!) { issueRemoveLabel(id: $id, labelId: $labelId)"
         " { success } }", {"id": issue.id, "labelId": label_id})


def comment(issue: Issue, body: str, post: Transport | None = None) -> None:
    post = post or default_post
    post("mutation($issueId: String!, $body: String!) { commentCreate(input: { issueId: $issueId, body: $body })"
         " { success } }", {"issueId": issue.id, "body": body})


def comments(issue: Issue, post: Transport | None = None) -> list[str]:
    """Comment bodies, oldest first."""
    post = post or default_post
    query = """query($id: String!, $after: String) { issue(id: $id) {
      comments(first: 100, after: $after) { nodes { body createdAt } pageInfo { hasNextPage endCursor } } } }"""
    nodes, after = [], None
    while True:
        data = post(query, {"id": issue.id, "after": after})["issue"]["comments"]
        nodes += data["nodes"]
        if not data["pageInfo"]["hasNextPage"]:
            break
        after = data["pageInfo"]["endCursor"]
    nodes.sort(key=lambda n: n["createdAt"])
    return [n["body"] for n in nodes]


# ---------- open issues and title similarity (the duplicate check) ----------

OPEN_TTL = 600  # seconds the open-issue cache answers before Linear is asked again
OPEN_QUERY = """query($team: String!, $after: String) {
  issues(first: 50, after: $after, filter: { team: { key: { eq: $team } },
         state: { type: { nin: ["completed", "canceled", "duplicate"] } } }) {
    nodes { identifier id title dueDate createdAt state { name type } assignee { id }
      project { name status { type } } labels(first: 20) { nodes { name } }
      relations(first: 20) { nodes { type relatedIssue { identifier } } }
      inverseRelations(first: 20) { nodes { type issue { identifier } } } }
    pageInfo { hasNextPage endCursor } } }"""


def _open_row(n: dict) -> dict:
    project = n.get("project") or {}
    related = [r["relatedIssue"]["identifier"] for r in (n.get("relations") or {}).get("nodes", [])
               if r.get("type") == "related" and r.get("relatedIssue")]
    related += [r["issue"]["identifier"] for r in (n.get("inverseRelations") or {}).get("nodes", [])
                if r.get("type") == "related" and r.get("issue")]
    return {"id": n["identifier"], "uuid": n["id"], "title": n["title"],
            "dueDate": n.get("dueDate"), "createdAt": n.get("createdAt"), "state": n["state"]["name"],
            "stateType": n["state"]["type"], "assigned": bool(n.get("assignee")), "project": project.get("name"),
            "projectStatus": (project.get("status") or {}).get("type"),
            "labels": [label["name"] for label in n["labels"]["nodes"]], "related": related}


def open_issues(post: Transport | None = None, cache_path=None, ttl: float = OPEN_TTL,
                now: float | None = None) -> list[dict]:
    """Open PS issues (any state but completed, canceled or duplicate) as flat dicts. With `cache_path`, a copy younger than
    `ttl` seconds answers instead of Linear; the cache is disposable, never the truth."""
    now = time.time() if now is None else now
    if cache_path:
        try:
            with open(cache_path) as f:
                cached = json.load(f)
            if now - cached["ts"] < ttl:
                return cached["issues"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    post = post or default_post
    nodes, after = [], None
    while True:
        data = post(OPEN_QUERY, {"team": TEAM, "after": after})["issues"]
        nodes += data["nodes"]
        if not data["pageInfo"]["hasNextPage"]:
            break
        after = data["pageInfo"]["endCursor"]
    rows = [_open_row(n) for n in nodes]
    if cache_path:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
            with open(cache_path, "w") as f:
                json.dump({"ts": now, "issues": rows}, f)
        except OSError:
            pass
    return rows


_STOP = {"a", "an", "the", "to", "of", "in", "on", "for", "and", "or", "by", "with", "into", "over", "from", "at",
         "my", "is"}
DUP_THRESHOLD = 0.75       # any two open titles
DUP_THRESHOLD_NEAR = 0.6   # titles sharing a System label or a project


def _norm(title: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (title or "").lower()).split())


def title_similarity(a: str, b: str) -> float:
    """The lower of SequenceMatcher's ratio and the content-word overlap (Jaccard) of the two titles.

    The ratio alone rates titles that differ only in a name or a date as near copies ("Car service: Jan 9, 2027" and
    "Car service: Jun 4, 2027": 0.91); the word overlap brings those under 0.6.
    """
    na, nb = _norm(a), _norm(b)
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    wa, wb = set(na.split()) - _STOP, set(nb.split()) - _STOP
    overlap = len(wa & wb) / len(wa | wb) if wa | wb else 0.0
    return min(ratio, overlap)


def likely_duplicates(title: str, labels, project, issues: list[dict], exclude: str | None = None,
                      systems=None) -> list[dict]:
    """Open issues whose title scores ≥ DUP_THRESHOLD, or ≥ DUP_THRESHOLD_NEAR with the same System or project.
    Best match first, each with its `score`."""
    systems = set(systems) if systems is not None else _system_values()
    mine = {l.lower() for l in labels or []} & systems
    out = []
    for i in issues:
        if i["id"] == exclude:
            continue
        score = title_similarity(title, i["title"])
        near = bool(mine & {l.lower() for l in i.get("labels") or []}) or bool(project and project == i.get("project"))
        if score >= DUP_THRESHOLD or (near and score >= DUP_THRESHOLD_NEAR):
            out.append({**i, "score": round(score, 2)})
    return sorted(out, key=lambda i: -i["score"])


def _system_values() -> set:
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "plugins/personal-life-management/config/linear-labels.json")
    try:
        with open(path) as f:
            return {v.lower() for v in json.load(f)["groups"]["System"]["values"]}
    except (OSError, ValueError, KeyError):
        return set()
