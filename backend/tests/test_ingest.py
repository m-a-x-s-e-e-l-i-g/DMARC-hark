import os
import sys


sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.ingest import _parse_mailbox_message_count, _search_unseen_message_ids
from app.ingest import _ingest_parse_worker_count


class FakeMail:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def search(self, charset, *criteria):
        self.calls.append((charset, criteria))
        key = (charset, criteria)
        if key not in self.responses:
            raise AssertionError(f"Unexpected search call: {key}")
        return self.responses[key]


def test_parse_mailbox_message_count_from_select_response():
    assert _parse_mailbox_message_count([b"12345"]) == 12345
    assert _parse_mailbox_message_count([b""]) == 0
    assert _parse_mailbox_message_count([]) is None
    assert _parse_mailbox_message_count([b"not-a-number"]) is None


def test_search_unseen_uses_single_query_for_small_mailbox():
    mail = FakeMail({
        (None, ("UNSEEN",)): ("OK", [b"2 7 11"]),
    })
    logs = []

    message_ids = _search_unseen_message_ids(
        mail,
        total_messages=120,
        log_event=lambda message, **kwargs: logs.append((message, kwargs)),
        batch_size=500,
    )

    assert message_ids == [b"2", b"7", b"11"]
    assert mail.calls == [(None, ("UNSEEN",))]
    assert logs == []


def test_search_unseen_uses_batched_queries_for_large_mailbox():
    mail = FakeMail({
        (None, ("1:500", "UNSEEN")): ("OK", [b"12 55"]),
        (None, ("501:1000", "UNSEEN")): ("OK", [b"777"]),
        (None, ("1001:1200", "UNSEEN")): ("OK", [b""]),
    })
    logs = []

    message_ids = _search_unseen_message_ids(
        mail,
        total_messages=1200,
        log_event=lambda message, **kwargs: logs.append((message, kwargs)),
        batch_size=500,
    )

    assert message_ids == [b"12", b"55", b"777"]
    assert mail.calls == [
        (None, ("1:500", "UNSEEN")),
        (None, ("501:1000", "UNSEEN")),
        (None, ("1001:1200", "UNSEEN")),
    ]
    assert any("Searching unseen mail in 3 batch(es)" in entry[0] for entry in logs)


def test_search_unseen_falls_back_to_single_query_when_mailbox_size_unknown():
    mail = FakeMail({
        (None, ("UNSEEN",)): ("OK", [b"4 5"]),
    })
    logs = []

    message_ids = _search_unseen_message_ids(
        mail,
        total_messages=None,
        log_event=lambda message, **kwargs: logs.append((message, kwargs)),
        batch_size=500,
    )

    assert message_ids == [b"4", b"5"]
    assert mail.calls == [(None, ("UNSEEN",))]
    assert any("Falling back to single UNSEEN search" in entry[0] for entry in logs)


def test_ingest_parse_worker_count_defaults_and_bounds():
    previous = os.environ.get("INGEST_PARSE_WORKERS")
    try:
        os.environ["INGEST_PARSE_WORKERS"] = "not-a-number"
        assert _ingest_parse_worker_count() == 4

        os.environ["INGEST_PARSE_WORKERS"] = "0"
        assert _ingest_parse_worker_count() == 1

        os.environ["INGEST_PARSE_WORKERS"] = "32"
        assert _ingest_parse_worker_count() == 16

        os.environ["INGEST_PARSE_WORKERS"] = "6"
        assert _ingest_parse_worker_count() == 6
    finally:
        if previous is None:
            os.environ.pop("INGEST_PARSE_WORKERS", None)
        else:
            os.environ["INGEST_PARSE_WORKERS"] = previous


if __name__ == "__main__":
    tests = [
        test_parse_mailbox_message_count_from_select_response,
        test_search_unseen_uses_single_query_for_small_mailbox,
        test_search_unseen_uses_batched_queries_for_large_mailbox,
        test_search_unseen_falls_back_to_single_query_when_mailbox_size_unknown,
        test_ingest_parse_worker_count_defaults_and_bounds,
    ]

    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            print(f"  PASS  {test.__name__}")
            passed += 1
        except Exception as exc:
            print(f"  FAIL  {test.__name__}: {exc}")
            failed += 1

    print(f"\n{passed} passed, {failed} failed")
    sys.exit(0 if failed == 0 else 1)
