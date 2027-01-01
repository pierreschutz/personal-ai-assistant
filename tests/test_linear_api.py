"""Tests for scripts/linear_api.py. The transport is always a fake: no network."""
import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import linear_api  # noqa: E402
from linear_api import Issue, LinearError  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_caches():
    linear_api.reset_caches()
    yield
    linear_api.reset_caches()


class FakePost:
    """Records (query, variables); answers with the first canned reply whose key is in the query."""

    def __init__(self, replies):
        self.replies = replies
        self.calls = []

    def __call__(self, query, variables):
        self.calls.append((query, variables))
        for key, data in self.replies.items():
            if key in query:
                return data
        raise AssertionError(f"unexpected query: {query}")


def node(identifier, created, labels, project_status="Started"):
    return {"id": f"id-{identifier}", "identifier": identifier, "title": f"t {identifier}",
            "createdAt": created, "state": {"name": "Todo"},
            "project": {"status": {"name": project_status}} if project_status else None,
            "labels": {"nodes": [{"name": n} for n in labels]}}


def page(*nodes):
    return {"issues": {"nodes": list(nodes), "pageInfo": {"hasNextPage": False, "endCursor": None}}}


def test_issues_with_label_filters_ps_team():
    post = FakePost({"issues(": page(node("PS-12", "2026-11-01", ["idea", "build"]))})
    issues = linear_api.issues_with_label("idea", post=post)
    _, variables = post.calls[0]
    assert variables["label"] == "idea" and variables["team"] == "PS"
    assert issues == [Issue("PS-12", "id-PS-12", "t PS-12", "Todo", "Started", ["idea", "build"])]


def test_issues_oldest_first_and_null_project():
    post = FakePost({"issues(": page(node("PS-2", "2026-11-02", ["x"]),
                                     node("PS-1", "2026-11-01", ["x"], project_status=None))})
    issues = linear_api.issues_with_label("x", post=post)
    assert [i.identifier for i in issues] == ["PS-1", "PS-2"]
    assert issues[0].project_state is None


def test_issues_in_state_with_and_without_label():
    post = FakePost({"issues(": page()})
    linear_api.issues_in_state("In Review", post=post)
    linear_api.issues_in_state("In Review", label="needs-review", post=post)
    assert post.calls[0][1]["state"] == "In Review" and "label" not in post.calls[0][1] and "$label" not in post.calls[0][0]
    assert post.calls[1][1]["label"] == "needs-review" and post.calls[1][1]["team"] == "PS"


def test_pagination_follows_cursor():
    first = {"issues": {"nodes": [node("PS-1", "2026-11-01", [])],
                        "pageInfo": {"hasNextPage": True, "endCursor": "c1"}}}
    second = page(node("PS-2", "2026-11-02", []))
    answers = iter([first, second])
    calls = []

    def post(query, variables):
        calls.append(variables)
        return next(answers)

    issues = linear_api.issues_with_label("x", post=post)
    assert [i.identifier for i in issues] == ["PS-1", "PS-2"]
    assert calls[1]["after"] == "c1"


STATES = {"workflowStates": {"nodes": [{"id": "s-todo", "name": "Todo"}, {"id": "s-rev", "name": "In Review"}]}}


def test_set_state_resolves_state_id_by_name():
    post = FakePost({"workflowStates": STATES, "issueUpdate": {"issueUpdate": {"success": True}}})
    issue = Issue("PS-12", "id-12", "t", "Todo", None, [])
    linear_api.set_state(issue, "Todo", post=post)
    linear_api.set_state(issue, "In Review", post=post)
    updates = [v for q, v in post.calls if "issueUpdate" in q]
    assert updates[1] == {"id": "id-12", "stateId": "s-rev"}
    assert sum("workflowStates" in q for q, _ in post.calls) == 1  # cached


def test_set_state_unknown_name_raises():
    post = FakePost({"workflowStates": STATES})
    with pytest.raises(LinearError, match="Nope"):
        linear_api.set_state(Issue("PS-1", "i", "t", "Todo", None, []), "Nope", post=post)


def test_update_sends_only_what_changes_in_one_call():
    post = FakePost({"workflowStates": STATES, "issueUpdate": {"issueUpdate": {"success": True}}})
    issue = Issue("PS-12", "id-12", "t", "Todo", None, [])
    linear_api.update(issue, title="Next", due="2027-01-04", post=post)
    linear_api.update(issue, state="In Review", post=post)
    assert [v for q, v in post.calls if "issueUpdate" in q] == [
        {"id": "id-12", "input": {"title": "Next", "dueDate": "2027-01-04"}},
        {"id": "id-12", "input": {"stateId": "s-rev"}}]


def test_update_that_linear_refuses_raises():
    post = FakePost({"issueUpdate": {"issueUpdate": {"success": False}}})
    with pytest.raises(LinearError, match="PS-12"):
        linear_api.update(Issue("PS-12", "id-12", "t", "Todo", None, []), title="Next", post=post)


LABELS = {"issueLabels": {"nodes": [{"id": "l-idea", "name": "idea"}, {"id": "l-rev", "name": "needs-review"}]}}


def test_add_and_remove_label_resolve_ids():
    post = FakePost({"issueLabels": LABELS, "issueAddLabel": {"issueAddLabel": {"success": True}},
                     "issueRemoveLabel": {"issueRemoveLabel": {"success": True}}})
    issue = Issue("PS-1", "id-1", "t", "Todo", None, [])
    linear_api.add_label(issue, "needs-review", post=post)
    linear_api.remove_label(issue, "idea", post=post)
    mutations = [(q, v) for q, v in post.calls if "issueAddLabel" in q or "issueRemoveLabel" in q]
    assert mutations[0][1] == {"id": "id-1", "labelId": "l-rev"}
    assert "issueRemoveLabel" in mutations[1][0] and mutations[1][1] == {"id": "id-1", "labelId": "l-idea"}


def test_unknown_label_raises():
    post = FakePost({"issueLabels": LABELS})
    with pytest.raises(LinearError, match="zzz"):
        linear_api.add_label(Issue("PS-1", "i", "t", "Todo", None, []), "zzz", post=post)


def test_comment_and_comments_oldest_first():
    post = FakePost({"commentCreate": {"commentCreate": {"success": True}},
                     "comments": {"issue": {"comments": {"nodes": [
                         {"body": "second", "createdAt": "2026-11-02"},
                         {"body": "first", "createdAt": "2026-11-01"}],
                         "pageInfo": {"hasNextPage": False, "endCursor": None}}}}})
    issue = Issue("PS-1", "id-1", "t", "Todo", None, [])
    linear_api.comment(issue, "hello", post=post)
    assert post.calls[0][1] == {"issueId": "id-1", "body": "hello"}
    assert linear_api.comments(issue, post=post) == ["first", "second"]


def test_errors_raise(monkeypatch):
    monkeypatch.setenv("LINEAR_API_KEY", "k")
    monkeypatch.setattr(linear_api, "_http_post", lambda body, key, timeout=None: {"errors": [{"message": "x"}]})
    with pytest.raises(LinearError, match="x"):
        linear_api.default_post("query { viewer { id } }", {})


def test_http_error_raises(monkeypatch):
    monkeypatch.setenv("LINEAR_API_KEY", "k")

    def boom(body, key, timeout=None):
        raise OSError("down")

    monkeypatch.setattr(linear_api, "_http_post", boom)
    with pytest.raises(LinearError, match="down"):
        linear_api.default_post("query { viewer { id } }", {})


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    with pytest.raises(LinearError, match="LINEAR_API_KEY"):
        linear_api.default_post("query { viewer { id } }", {})


def test_issue_fetches_one_by_identifier():
    post = FakePost({"issue(": {"issue": node("PS-7", "2026-11-01", ["idea"], project_status=None)}})
    assert linear_api.issue("PS-7", post=post) == Issue("PS-7", "id-PS-7", "t PS-7", "Todo", None, ["idea"])
    assert post.calls[0][1] == {"id": "PS-7"}


def test_issue_missing_raises():
    with pytest.raises(LinearError, match="PS-9"):
        linear_api.issue("PS-9", post=FakePost({"issue(": {"issue": None}}))


def test_non_json_body_raises(monkeypatch):
    import json

    def garbled(body, key, timeout=None):
        raise json.JSONDecodeError("Expecting value", "<html>", 0)

    monkeypatch.setenv("LINEAR_API_KEY", "k")
    monkeypatch.setattr(linear_api, "_http_post", garbled)
    with pytest.raises(LinearError):
        linear_api.default_post("query { viewer { id } }", {})


def test_incomplete_read_raises(monkeypatch):
    import http.client

    def cut(body, key, timeout=None):
        raise http.client.IncompleteRead(b"{")

    monkeypatch.setenv("LINEAR_API_KEY", "k")
    monkeypatch.setattr(linear_api, "_http_post", cut)
    with pytest.raises(LinearError):
        linear_api.default_post("query { viewer { id } }", {})


def test_missing_data_raises(monkeypatch):
    monkeypatch.setenv("LINEAR_API_KEY", "k")
    monkeypatch.setattr(linear_api, "_http_post", lambda body, key, timeout=None: {})
    with pytest.raises(LinearError, match="no data"):
        linear_api.default_post("query { viewer { id } }", {})


# ---------- CA bundle, similarity, open issues ----------

import json  # noqa: E402
import ssl  # noqa: E402


def test_ssl_context_falls_back_to_a_system_bundle_when_python_has_none(monkeypatch, tmp_path):
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    monkeypatch.setattr(linear_api.ssl, "get_default_verify_paths",
                        lambda: ssl.DefaultVerifyPaths(None, None, "SSL_CERT_FILE", str(tmp_path / "none.pem"),
                                                       "SSL_CERT_DIR", str(tmp_path / "none")))
    bundle = tmp_path / "bundle.pem"
    bundle.write_text("")  # only its existence matters: the load below is recorded, not run
    loaded = []
    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations",
                        lambda self, cafile=None, **kw: loaded.append(cafile))
    monkeypatch.setattr(linear_api, "CA_FALLBACKS", (str(tmp_path / "nonexistent.pem"), str(bundle)))
    ctx = linear_api.ssl_context()
    assert loaded == [str(bundle)]
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


def test_ssl_context_respects_ssl_cert_file(monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", "/etc/ssl/cert.pem")
    monkeypatch.setattr(linear_api, "CA_FALLBACKS", ())
    called = []
    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", lambda self, *a, **kw: called.append(a or kw))
    linear_api.ssl_context()
    assert called == []  # create_default_context reads SSL_CERT_FILE itself


def test_http_post_passes_the_context(monkeypatch):
    seen = {}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(request, timeout, context):
        seen["context"], seen["timeout"] = context, timeout
        return Resp(b'{"data": {}}')

    monkeypatch.setattr(linear_api.urllib.request, "urlopen", fake_urlopen)
    linear_api._http_post(b"{}", "k", timeout=3)
    assert isinstance(seen["context"], ssl.SSLContext) and seen["timeout"] == 3


def test_similarity_is_low_when_only_a_place_or_a_date_differs():
    assert linear_api.title_similarity("Show saved trips on the first page", "Show saved trips on the first page") == 1.0
    assert linear_api.title_similarity("Book the Aspen cabin", "Book the Moab cabin") < 0.6
    assert linear_api.title_similarity("Car service: Jan 9, 2027", "Car service: Jun 4, 2027") < 0.6


OPEN_ROWS = [
    {"id": "PS-21", "title": "Show saved trips on the first page", "labels": ["build", "trip-app", "Feature"],
     "project": "trip-app"},
    {"id": "PS-22", "title": "Book the cabin for the long weekend", "labels": ["life", "travel"], "project": "Long weekend"},
]


def test_likely_duplicates_thresholds():
    hits = linear_api.likely_duplicates("Show saved trips on the first page", ["build", "trip-app"], None, OPEN_ROWS)
    assert [h["id"] for h in hits] == ["PS-21"]
    # 0.6 ≤ score < 0.75 only counts with the same System or project
    near = "Show all the saved trips on the first page now"
    score = linear_api.title_similarity(near, OPEN_ROWS[0]["title"])
    assert 0.6 <= score < 0.75
    assert linear_api.likely_duplicates(near, ["build", "trip-app"], None, OPEN_ROWS)
    assert linear_api.likely_duplicates(near, ["life"], "Other", OPEN_ROWS) == []
    assert linear_api.likely_duplicates(near, [], "trip-app", OPEN_ROWS)
    assert linear_api.likely_duplicates("Show saved trips on the first page", [], None, OPEN_ROWS, exclude="PS-21") == []


def open_node(identifier, **over):
    n = {"identifier": identifier, "id": f"id-{identifier}", "title": f"t {identifier}",
         "dueDate": None, "createdAt": "2026-11-01", "state": {"name": "Todo", "type": "unstarted"},
         "assignee": {"id": "u1"}, "project": {"name": "P", "status": {"type": "started"}},
         "labels": {"nodes": [{"name": "life"}]},
         "relations": {"nodes": [{"type": "related", "relatedIssue": {"identifier": "PS-2"}}]},
         "inverseRelations": {"nodes": [{"type": "duplicate", "issue": {"identifier": "PS-3"}}]}}
    n.update(over)
    return n


def test_open_issues_flattens_and_caches(tmp_path):
    post = FakePost({"issues(": page(open_node("PS-1"), open_node("PS-4", assignee=None, project=None))})
    cache = tmp_path / "linear-open.json"
    rows = linear_api.open_issues(post=post, cache_path=cache, now=1000.0)
    assert rows[0] == {"id": "PS-1", "uuid": "id-PS-1", "title": "t PS-1", "dueDate": None,
                       "createdAt": "2026-11-01", "state": "Todo", "stateType": "unstarted", "assigned": True,
                       "project": "P", "projectStatus": "started", "labels": ["life"], "related": ["PS-2"]}
    assert rows[1]["assigned"] is False and rows[1]["project"] is None
    assert all(t in post.calls[0][0] for t in ("completed", "canceled", "duplicate"))  # Duplicate is its own type here
    # within the TTL the cache answers; after it, Linear is asked again
    assert linear_api.open_issues(post=post, cache_path=cache, now=1000.0 + 599) == rows and len(post.calls) == 1
    linear_api.open_issues(post=post, cache_path=cache, now=1000.0 + 601)
    assert len(post.calls) == 2


def test_open_issues_ignores_a_corrupt_cache(tmp_path):
    cache = tmp_path / "linear-open.json"
    cache.write_text("{not json")
    post = FakePost({"issues(": page(open_node("PS-1"))})
    assert linear_api.open_issues(post=post, cache_path=cache, now=5.0)[0]["id"] == "PS-1"
    assert json.loads(cache.read_text())["issues"][0]["id"] == "PS-1"
