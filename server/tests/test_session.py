import session


SECRET = "unit-test-secret"


def test_issue_then_verify_roundtrips():
    token = session.issue("acct123", now=1000.0, secret=SECRET, ttl=3600.0)
    assert session.verify(token, now=1500.0, secret=SECRET) == "acct123"


def test_tampered_payload_rejected():
    token = session.issue("acct123", now=1000.0, secret=SECRET, ttl=3600.0)
    payload, sig = token.split(".", 1)
    # Flip a character in the payload; signature no longer matches.
    bad = ("A" if payload[0] != "A" else "B") + payload[1:]
    assert session.verify(bad + "." + sig, now=1500.0, secret=SECRET) is None


def test_wrong_secret_rejected():
    token = session.issue("acct123", now=1000.0, secret=SECRET, ttl=3600.0)
    assert session.verify(token, now=1500.0, secret="other-secret") is None


def test_expired_rejected():
    token = session.issue("acct123", now=1000.0, secret=SECRET, ttl=3600.0)
    assert session.verify(token, now=1000.0 + 3600.0 + 1, secret=SECRET) is None


def test_malformed_token_rejected():
    assert session.verify("no-dot-here", now=1500.0, secret=SECRET) is None
    assert session.verify("not base64.also not", now=1500.0, secret=SECRET) is None
    assert session.verify("", now=1500.0, secret=SECRET) is None
