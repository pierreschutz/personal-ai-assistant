#!/usr/bin/env python3
"""PreToolUse + PostToolUse hook on Linear issue writes. Dispatches on `hook_event_name`.

Linear's connector has had two sets of tools: save_issue, which takes names, and CreateIssue / UpdateIssue /
BulkUpdateIssue, which take objects with ids. `normalize` turns the input of the second set into one save_issue-shaped
dict per issue, so every check below reads a single shape. An id it can't name stays an id: it never blocks a save, but
leaves a note that says what wasn't checked. Ids still at their all-zero placeholder in linear-config.json count as
unknown. Every other Linear tool is ignored.

PreToolUse (`pre_tool_use`), four jobs:
  1. Validate labels and states against config/linear-config.json (`validate`).
  2. Refuse to close a ticket while its task file has open items (`pending_block`, scripts/close_gate.py).
  3. Refuse every save after a failure that a retry can't fix, recorded by the PostToolUse half (the circuit breaker).
  4. On a create, block an incomplete ticket (`create_gaps`): the label groups in config/linear-labels.json (Track;
     Where; build needs System + Kind; life needs Area), an assignee, and no due date on a Backlog ticket.
     `hygiene_warn_only: true` in linear-config.json turns this block into a warning. Updates skip this job.
     A create that carries a placeholder id is always refused.

  Whether Alex asked for a ticket is a rule in the linear-ops skill, not a check here. An earlier version blocked real
  requests over their phrasing.

PostToolUse (`post_tool_use`), three jobs:
  1. Trip the circuit breaker. Two failures never go away on a retry, only Alex can fix them:
       * "exceeded free issue limit": the workspace plan is full
       * "Could not find project": the project reference is wrong
     Without this, a session can repeat a call that was never going to succeed.
  2. Record a ticket created or moved In Progress, so that `task-file-pointer.py` can name the session after it on
     Alex's next prompt. A PostToolUse hook can't set the session title itself.
  3. After a successful create, warn (never block) on a likely duplicate of an open ticket and on a description under
     40 characters. The open tickets come from Linear through scripts/linear_api.py, cached 10 minutes in
     .local/linear-open.json; any failure, such as no LINEAR_API_KEY, skips the duplicate check.

Notes between calls are kept per session under $CLAUDE_CONFIG_DIR/tmp/, so nothing carries over to another session.
"""
import json
import os
import re
import sys
import time

TMP_DIR = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "tmp")
CIRCUIT_DIR = os.path.join(TMP_DIR, "linear-save-issue-circuit")
TITLE_DIR = os.path.join(TMP_DIR, "session-title")

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
VAULT_DIR = None  # resolved lazily from the main checkout (close_gate.default_vault); tests set it
ISSUE_TOOLS = ("save_issue", "CreateIssue", "UpdateIssue", "BulkUpdateIssue")
# State names the checks depend on. If yours differ, change them here and in STATE_TYPES below
CLOSING_STATES = ("done", "canceled")
STARTED_STATE = "In Progress"
IDEA_STATE = "Backlog"
TICKET = re.compile(r"PS-\d+", re.IGNORECASE)
OPEN_CACHE = os.path.join(REPO_ROOT, ".local", "linear-open.json")
OPEN_TIMEOUT = 4  # seconds per Linear request in the duplicate check
THIN_DESCRIPTION = 40

# Matched case-insensitively against the flattened tool result text.
FAILURE_SIGNATURES = (
    "exceeded free issue limit",
    "could not find project",
)


# --- Input shapes ---

STATE_TYPES = {"backlog": "Backlog", "unstarted": "Todo", "started": "In Progress", "completed": "Done",
               "canceled": "Canceled", "duplicate": "Duplicate"}
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


def _ref(value, names):
    """The name behind `{"name": …}` or `{"id": …}` (`names`: id -> name). None for an id the config doesn't know."""
    if isinstance(value, dict):
        return value.get("name") or names.get(str(value.get("id") or "").lower())
    return value if isinstance(value, str) else None


def _state_name(value, config):
    if isinstance(value, dict) and value.get("type"):
        return STATE_TYPES.get(value["type"])
    return _ref(value, {v: k for k, v in config.get("state_ids", {}).items()})


def _identifier(uuid):
    """PS-N for an issue UUID: the open-issue cache whatever its age (the pair never changes), then Linear. Else None."""
    try:
        with open(OPEN_CACHE) as f:
            for row in json.load(f)["issues"]:
                if row.get("uuid") == uuid:
                    return row["id"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        data = _linear_api().default_post("query($id: String!) { issue(id: $id) { identifier } }", {"id": uuid},
                                          timeout=OPEN_TIMEOUT)
        return data["issue"]["identifier"]
    except Exception:  # noqa: BLE001 - network, auth, import: the close gate then fails open, as before
        return None


def normalize(tool_name, tool_input, config):
    """The call as a list of save_issue-shaped dicts, one per issue."""
    verb = (tool_name or "").split("__")[-1]
    if verb not in ("CreateIssue", "UpdateIssue", "BulkUpdateIssue") or not isinstance(tool_input, dict):
        return [tool_input]
    names = {v: k for k, v in config.get("label_ids", {}).items()}
    out = {k: tool_input[k] for k in ("title", "description", "assignee", "template") if tool_input.get(k)}
    if tool_input.get("dueDate"):
        out["dueDate"] = tool_input["dueDate"]
    if tool_input.get("state"):
        state = _state_name(tool_input["state"], config)
        if state:
            out["state"] = state
        else:
            out["unnamed_state"] = True  # the state checks and the close check can't run
    added = []
    for item in tool_input.get("labels") or []:
        if isinstance(item, dict) and item.get("type") in ("add", "remove"):
            if item["type"] == "add":
                added += [{"id": i} for i in item.get("ids") or []] + list(item.get("labels") or [])
        else:
            added.append(item)
    found = [_ref(i, names) for i in added]
    labels = [name for name in found if name]
    if labels:
        out["labels"] = labels
    if len(labels) < len(found):
        out["unnamed_labels"] = True  # a label newer than the config: completeness can't be judged
    for relation in (tool_input.get("issueRelations") or []) + (tool_input.get("relationships") or []):
        if isinstance(relation, dict) and relation.get("isDuplicateOf"):
            out["duplicateOf"] = relation["isDuplicateOf"]
    if verb == "CreateIssue":
        return [out]
    issues = tool_input.get("issues") if verb == "BulkUpdateIssue" else [tool_input.get("issue")]
    ids = [i.get("id") for i in issues or [] if isinstance(i, dict) and i.get("id")]
    # Only the close gate and the tab title need PS-N, so a plain edit costs no lookup.
    needs_name = out.get("duplicateOf") or (out.get("state") or "").lower() in {s.lower() for s in (*CLOSING_STATES, STARTED_STATE)}
    return [{**out, "id": (_identifier(i) if needs_name and UUID.fullmatch(i) else None) or i} for i in ids]


# --- PreToolUse ---

def _circuit_reason(session_id):
    """Reason string if save_issue already failed deterministically this session."""
    path = os.path.join(CIRCUIT_DIR, f"{session_id or 'global'}.json")
    try:
        with open(path) as f:
            return json.load(f).get("reason") or None
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def _load_config():
    plugin_root = os.environ.get(
        "CLAUDE_PLUGIN_ROOT",
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    )
    config_path = os.path.join(plugin_root, "config", "linear-config.json")
    with open(config_path) as f:
        config = json.load(f)
    config["unfilled"] = [key for key in ("label_ids", "state_ids") if not all(map(_filled_in, config.get(key, {}).values()))]
    for key in ("label_ids", "state_ids"):
        config[key] = {name: i for name, i in config.get(key, {}).items() if _filled_in(i)}
    if not _filled_in(config.get("assignee_id")):
        config["assignee_id"] = None
    return config


def _filled_in(value):
    """False for the all-zero placeholder the config is published with: it would name the wrong label or person."""
    return bool((value or "").strip("0-"))


def placeholder_fields(tool_input):
    """The fields of a call that hold an all-zero id, at any depth."""
    def holds(value):
        if isinstance(value, dict):
            return any(map(holds, value.values()))
        if isinstance(value, list):
            return any(map(holds, value))
        return isinstance(value, str) and bool(UUID.fullmatch(value)) and not _filled_in(value)
    return [field for field, value in tool_input.items() if holds(value)]


def _load_taxonomy():
    plugin_root = os.environ.get(
        "CLAUDE_PLUGIN_ROOT",
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    )
    with open(os.path.join(plugin_root, "config", "linear-labels.json")) as f:
        return json.load(f)


def _label_list(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (json.JSONDecodeError, ValueError):
            value = [value] if value else []
    return [v for v in value or [] if isinstance(v, str)]


def is_create(tool_input):
    return isinstance(tool_input, dict) and not tool_input.get("id")


def create_gaps(tool_input, taxonomy):
    """None when a new ticket is complete, else one line naming every fix."""
    gaps = []
    # A template's labels merge in server-side, unseen here; an id the config can't name is unseen too.
    if not tool_input.get("template") and not tool_input.get("unnamed_labels"):
        names = {l.lower() for l in _label_list(tool_input.get("labels")) + _label_list(tool_input.get("addLabels"))}
        groups = {g: {v.lower() for v in spec["values"]} for g, spec in taxonomy["groups"].items()}
        has = {g for g, values in groups.items() if names & values}
        for g, spec in taxonomy["groups"].items():  # Where: one per ticket, whatever the Track
            if g != "Track" and spec.get("required") == "all" and g not in has:
                gaps.append(f"Add one {g} label ({', '.join(spec['values'])}).")
        if "Track" not in has:
            gaps.insert(0, "Add one Track label: build or life.")
        else:
            track = sorted(names & groups["Track"])[0]
            needed = [g for g, spec in taxonomy["groups"].items()
                      if spec.get("required") == track and g not in has]
            for g in needed:
                values = ", ".join(taxonomy["groups"][g]["values"])
                gaps.append(f"A {track} ticket needs a {g} label ({values}).")
    if not tool_input.get("assignee"):
        gaps.append('Add assignee: "me".')
    state = (tool_input.get("state") or "").strip().lower()
    if tool_input.get("dueDate") and state == IDEA_STATE.lower():
        gaps.append("Dated work goes in Todo: set state Todo, or drop the due date.")
    return " ".join(gaps) or None


def validate(tool_input, config):
    """Returns None if valid, or a string reason to block."""
    valid_labels = {l.lower() for l in config.get("valid_labels", [])}
    valid_states = {s.lower() for s in config.get("valid_states", [])}

    labels = _label_list(tool_input.get("labels")) + _label_list(tool_input.get("addLabels"))
    for label in labels:
        if label.lower() not in valid_labels:
            known = ", ".join(sorted(config.get("valid_labels", [])))
            return (f"Unknown label '{label}'. Valid labels: {known}. The list is `valid_labels` in "
                    "plugins/personal-life-management/config/linear-config.json. To add one: create the label in Linear, "
                    "then add it to config/linear-labels.json and to `valid_labels` and `label_ids` there.")

    state = tool_input.get("state")
    if state is not None:
        if state.lower() not in valid_states:
            known = ", ".join(config.get("valid_states", []))
            return f"Unknown state '{state}'. Valid states: {known}."

    return None


def deny(reason):
    json.dump({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}, sys.stdout)


def is_closing(tool_input, closing_states):
    if not isinstance(tool_input, dict):
        return False
    state, duplicate = tool_input.get("state"), tool_input.get("duplicateOf")
    return (isinstance(state, str) and state.strip().lower() in {s.lower() for s in closing_states}
            or isinstance(duplicate, str) and bool(duplicate.strip()))


def unchecked(tool_input, config):
    """One note for each check that an unknown id made impossible, so a gap is never silent."""
    if not isinstance(tool_input, dict):
        return []
    notes = []
    for key, what, flag in (("label_ids", "label", "unnamed_labels"), ("state_ids", "state", "unnamed_state")):
        if tool_input.get(flag):
            why = " still has placeholder ids" if key in config.get("unfilled", []) else " doesn't list it"
            notes.append(f"Not checked: the {what}. `{key}` in config/linear-config.json{why}.")
    if tool_input.get("unnamed_state") and not is_create(tool_input):
        notes.append("If this closes the ticket, its open items weren't checked either: run close_gate.py PS-N.")
    if is_closing(tool_input, CLOSING_STATES) and UUID.fullmatch(str(tool_input.get("id") or "").strip()):
        why = "the hook couldn't tell which ticket it is" if os.environ.get("LINEAR_API_KEY") else "LINEAR_API_KEY is not set"
        notes.append(f"Not checked: open items in the task file of ticket {tool_input['id']} ({why}). "
                     "Run close_gate.py PS-N, and reopen the ticket if something is open.")
    return notes


def pending_block(tool_input, vault, closing_states):
    """Deny text when a move to a closing state (or duplicateOf) leaves open `- [ ]` items in vault/tasks/PS-N.md.

    Fails open: no task file, no Pending section or any read error lets the save through. Only a `PS-N`
    id maps to a task file; a uuid id that couldn't be resolved skips the gate, and `unchecked` says so.
    """
    if not is_closing(tool_input, closing_states):
        return None
    ticket = tool_input.get("id")
    if not isinstance(ticket, str) or not TICKET.fullmatch(ticket.strip()):
        return None
    ticket = ticket.strip().upper()
    try:
        scripts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        import close_gate
        if vault is None:
            vault = close_gate.default_vault()
        with open(os.path.join(str(vault), "tasks", f"{ticket}.md"), encoding="utf-8") as f:
            open_items, _ = close_gate.pending(f.read())
    except Exception:  # noqa: BLE001 - a broken gate never blocks the save
        return None
    if not open_items:
        return None
    listed = "; ".join(open_items)
    return (f"{ticket} has {len(open_items)} open item(s) in ## Pending: {listed}; "
            f"give each a verdict in vault/tasks/{ticket}.md (tick, strike with a reason, or its own ticket), then close.")


def pre_tool_use(data):
    session_id = data.get("session_id")

    circuit = _circuit_reason(session_id)
    if circuit:
        deny(
            f"A Linear save has already failed this session with: {circuit}. "
            "Do not retry — tell Alex once instead."
        )
        return

    config = _load_config()
    notes = []
    for tool_input in normalize(data.get("tool_name"), data.get("tool_input", {}), config):
        reason = validate(tool_input, config) or pending_block(tool_input, VAULT_DIR, set(CLOSING_STATES))
        if reason:
            deny(reason)
            return
        notes += unchecked(tool_input, config)
        if not is_create(tool_input):
            continue
        zeros = placeholder_fields(data["tool_input"])
        if zeros:
            deny(f"This ticket carries an all-zero placeholder id in: {', '.join(zeros)}. Look the real id up in Linear, "
                 "and fill it in in plugins/personal-life-management/config/linear-config.json if it has a field there.")
            return
        try:
            gaps = create_gaps(tool_input, _load_taxonomy())
        except (OSError, ValueError, KeyError):
            gaps = None  # a broken taxonomy file never blocks a create
        if gaps and (data.get("tool_name") or "").endswith("CreateIssue"):
            me = config.get("assignee_id") or "<Alex's user id; assignee_id in config/linear-config.json is not filled in>"
            gaps = gaps.replace('assignee: "me"', f'assignee: {{"id": "{me}"}}')
        if gaps:
            if not config.get("hygiene_warn_only"):
                deny(f"New Linear ticket incomplete. {gaps}")
                return
            notes.append(f"Linear hygiene (warn-only): {gaps}")
    if notes:
        context("PreToolUse", " ".join(dict.fromkeys(notes)))
    # No output leaves the call to the normal permission flow.


def context(event, text):
    json.dump({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}, sys.stdout)


# --- PostToolUse ---

def _flatten(value, out):
    """Collect every string in an arbitrarily nested tool result."""
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            _flatten(item, out)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _flatten(item, out)


def matched_signature(tool_response):
    parts = []
    _flatten(tool_response, parts)
    haystack = " ".join(parts).lower()
    for signature in FAILURE_SIGNATURES:
        if signature in haystack:
            return signature
    return None


def _result_issues(tool_response):
    """Every issue-like dict in the result. CreateIssue and UpdateIssue answer {"issue": {id: <uuid>, title, identifier}};
    `id` becomes the identifier, as save_issue returned it."""
    parts = []
    _flatten(tool_response, parts)
    candidates = [tool_response] if isinstance(tool_response, dict) else []
    for text in parts:
        try:
            candidates.append(json.loads(text))
        except (json.JSONDecodeError, ValueError):
            pass
    for found in candidates:
        if isinstance(found, dict) and isinstance(found.get("issue"), dict):
            found = found["issue"]
        if isinstance(found, dict):
            yield {**found, "id": found["identifier"]} if found.get("identifier") else found


def started_issue(tool_input, tool_response):
    """The issue this call set In Progress, as {ticket, title, project}, else None."""
    if not isinstance(tool_input, dict) or "state" not in tool_input:
        return None
    for issue in _result_issues(tool_response):
        # The new tools leave the status out of their answer: a success means the state asked for.
        issue = {"status": tool_input["state"], **issue} if issue.get("identifier") else issue
        if issue.get("status") == STARTED_STATE and issue.get("id") and issue.get("title"):
            return {"ticket": issue["id"], "title": issue["title"], "project": issue.get("project")}
    return None


def created_issue(tool_response):
    """{id, title} of the issue a successful create returned, else None."""
    for issue in _result_issues(tool_response):
        if re.fullmatch(r"[A-Z]+-\d+", str(issue.get("id") or "")) and issue.get("title"):
            return {"id": issue["id"], "title": issue["title"]}
    return None


def _linear_api():
    scripts = os.path.join(REPO_ROOT, "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import linear_api
    return linear_api


def _open_issues():
    """Open PS tickets, or None on any failure: the duplicate check fails open."""
    try:
        linear_api = _linear_api()
        post = lambda q, v: linear_api.default_post(q, v, timeout=OPEN_TIMEOUT)  # noqa: E731
        return linear_api.open_issues(post=post, cache_path=OPEN_CACHE)
    except Exception:  # noqa: BLE001 - network, auth, import: never let the check break a create
        return None


def hygiene_warnings(tool_input, new):
    """Duplicate and thin-description warnings for a created issue, as one string or None."""
    notes = []
    issues = _open_issues()
    if issues:
        try:
            linear_api = _linear_api()
            labels = _label_list(tool_input.get("labels")) + _label_list(tool_input.get("addLabels"))
            hits = linear_api.likely_duplicates(new["title"], labels, tool_input.get("project"), issues,
                                                exclude=new["id"])
        except Exception:  # noqa: BLE001
            hits = []
        for hit in hits[:3]:
            notes.append(f"Possible duplicate of {hit['id']} '{hit['title']}'. If it is, set isDuplicateOf on "
                         f"{new['id']} and close it; if not, set isRelatedTo, so nobody has to compare them again.")
    if not tool_input.get("template") and len((tool_input.get("description") or "").strip()) < THIN_DESCRIPTION:
        notes.append(f"{new['id']} has a near-empty description. Link where this came from (session or vault doc); "
                     "don't invent detail.")
    return " ".join(notes) or None


def record_title(session_id, issue):
    try:
        os.makedirs(TITLE_DIR, exist_ok=True)
        with open(os.path.join(TITLE_DIR, f"{session_id}.json"), "w") as f:
            json.dump(issue, f)
    except OSError:
        pass


def post_tool_use(data):
    session_id = data.get("session_id") or "global"
    response = data.get("tool_response", data.get("tool_result"))
    try:
        config = _load_config()
    except (OSError, ValueError):
        config = {}
    calls = normalize(data.get("tool_name"), data.get("tool_input"), config)
    tool_input = calls[0] if len(calls) == 1 else {}  # a bulk update names no single ticket
    issue = started_issue(tool_input, response)
    if issue:
        record_title(session_id, issue)

    signature = matched_signature(response)
    if not signature:
        new = created_issue(response) if len(calls) == 1 and is_create(tool_input) else None
        if new:
            note = hygiene_warnings(tool_input or {}, new)
            if note:
                context("PostToolUse", note)
        return

    try:
        os.makedirs(CIRCUIT_DIR, exist_ok=True)
        path = os.path.join(CIRCUIT_DIR, f"{session_id}.json")
        with open(path, "w") as f:
            json.dump({"reason": signature, "ts": time.time()}, f)
    except OSError:
        pass  # never fail a tool call on hook failure


def main():
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return
    tool = data.get("tool_name")
    if tool and tool.split("__")[-1] not in ISSUE_TOOLS:  # such as CreateIssueLabel, which a loose matcher also catches
        return
    event = data.get("hook_event_name")
    if event is None:  # older payloads: only PostToolUse carries the tool's result
        event = "PostToolUse" if ("tool_response" in data or "tool_result" in data) else "PreToolUse"
    if event == "PreToolUse":
        pre_tool_use(data)
    elif event == "PostToolUse":
        post_tool_use(data)


if __name__ == "__main__":
    main()
