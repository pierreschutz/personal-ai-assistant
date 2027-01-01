import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sensitive_patterns as sp  # noqa: E402
import vault_sync as vs  # noqa: E402

# Built at runtime so no identifier-shaped literal sits in the repo.
SSN = "-".join(["512", "34", "8765"])
LAST4 = SSN[-4:]
ACCOUNT = "1234567" + "8901"
PASSPORT = "A" + "12345678"


def luhn_complete(prefix15):
    for d in "0123456789":
        if sp._luhn(prefix15 + d):
            return prefix15 + d
    raise AssertionError


CARD = luhn_complete("453914880343646")


def kinds(text):
    return [k for k, _, _ in sp.scan_text(text)]


def test_ssn_found_and_masked():
    [(kind, line, hint)] = sp.scan_text(f"note\nSSN {SSN} here")
    assert (kind, line, hint) == ("ssn", 2, f"…{LAST4}")


@pytest.mark.parametrize("text", [
    "-".join(["123", "45", "6789"]),      # documentation fake
    "-".join(["000", "12", "3456"]),      # invalid area
    "-".join(["912", "34", "5678"]),      # 9xx area (ITIN range, not an SSN)
    "2026-12-04",                          # date
    "303-555-0134",                        # phone
    "x" + SSN + "-1",                      # part of a longer dashed run
])
def test_ssn_ignores_fakes_and_lookalikes(text):
    assert "ssn" not in kinds(text)


def test_undashed_ssn_only_with_label():
    bare = SSN.replace("-", "")
    assert kinds(f"id {bare}") == []
    assert kinds(f"Social Security Number: {bare}") == ["ssn-undashed"]


def test_card_grouped_or_labelled():
    grouped = " ".join(CARD[i:i + 4] for i in range(0, 16, 4))
    assert kinds(grouped) == ["card-number"]
    assert kinds(f"Visa card {CARD}") == ["card-number"]


def test_bare_long_id_is_not_a_card():
    assert kinds(f"fbid={CARD}") == []


def test_iban_is_not_flagged():
    assert kinds("IBAN GB82 WEST 1234 5698 7654 32") == []


def test_account_number_only_with_routing_number():
    assert kinds(f"Account number: {ACCOUNT}") == []
    assert kinds("Routing number 123456789") == []
    assert kinds(f"Routing number 123456789\nAccount number: {ACCOUNT}") == ["account-number"]


def test_passport_number():
    assert kinds(f"Passport No. {PASSPORT}") == ["passport-number"]


def test_blocking_only_ssn_and_card():
    found = sp.scan_text(f"{SSN}\nPassport No. {PASSPORT}")
    assert [k for k, _, _ in sp.blocking(found)] == ["ssn"]


def test_scan_file_skips_binaries(tmp_path):
    img = tmp_path / "a.png"
    img.write_bytes(b"\x89PNG" + SSN.encode())
    assert sp.scan_file(img) == ([], "skipped")


# --- the commit guard ---------------------------------------------------------

def write(repo, rel, text):
    f = repo / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def test_commit_refuses_ssn_and_names_only_the_last_four(clone):
    a = clone()
    write(a, "finance/note.md", f"SSN {SSN}\n")
    with pytest.raises(vs.Refused) as e:
        vs.commit(a, "m", ["finance/note.md"], sleep=lambda _: None)
    assert f"…{LAST4}" in str(e.value) and SSN not in str(e.value)
    assert "vault-playbook" in str(e.value)


def test_commit_allows_masked_and_report_kinds(clone):
    a = clone()
    write(a, "finance/note.md", f"SSN ending {LAST4}\nIBAN GB82 WEST 1234 5698 7654 32\n")
    assert vs.commit(a, "m", ["finance/note.md"], sleep=lambda _: None)["status"] == "pushed"


def test_commit_of_a_deletion_is_not_scanned(clone):
    a = clone()
    write(a, "finance/note.md", "fine\n")
    vs.commit(a, "add", ["finance/note.md"], sleep=lambda _: None)
    (a / "finance/note.md").unlink()
    assert vs.commit(a, "rm", ["finance/note.md"], sleep=lambda _: None)["status"] == "pushed"
