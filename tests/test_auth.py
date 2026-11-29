"""T2.13: API keys (hashed, from API_KEYS) and the web UI's signed session token."""

import pytest

from receipts import auth

SECRET = b"s" * 32
HOUR = 3600.0


def test_new_key_has_prefix_and_is_random() -> None:
    a, b = auth.new_key(), auth.new_key()
    assert a.startswith(auth.KEY_PREFIX)
    assert len(a) >= 40
    assert a != b


def test_hash_key_is_sha256_hex() -> None:
    digest = auth.hash_key("abc")
    assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_parse_keys_keeps_valid_entries_only() -> None:
    good = auth.hash_key("k1")
    other = auth.hash_key("k2")
    setting = (
        f" judges:{good} , ops:{other.upper()},"  # upper-case hex is accepted
        f"nolabel,:{good},bad label:{good},short:abc,,x:{'g' * 64}"
    )
    assert auth.parse_keys(setting) == {good: "judges", other: "ops"}


def test_parse_keys_empty() -> None:
    assert auth.parse_keys("") == {}


def test_key_label() -> None:
    key = auth.new_key()
    keys = {auth.hash_key("other"): "other", auth.hash_key(key): "judges"}
    assert auth.key_label(key, keys) == "judges"
    assert auth.key_label(key + "x", keys) is None
    assert auth.key_label(None, keys) is None
    assert auth.key_label("", keys) is None


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"authorization": "Bearer abc"}, "abc"),
        ({"authorization": "bearer  abc "}, "abc"),
        ({"x-api-key": " abc "}, "abc"),
        ({"authorization": "Basic abc", "x-api-key": "xyz"}, "xyz"),
        ({"authorization": "Bearer "}, None),
        ({"authorization": "Basic abc"}, None),
        ({}, None),
    ],
)
def test_presented_key(headers: dict[str, str], expected: str | None) -> None:
    assert auth.presented_key(headers) == expected


def test_session_round_trip_and_expiry() -> None:
    token = auth.issue_session(SECRET, now=1000.0)
    assert auth.valid_session(token, SECRET, now=1000.0, ttl_s=HOUR)
    assert auth.valid_session(token, SECRET, now=1000.0 + HOUR - 1, ttl_s=HOUR)
    assert not auth.valid_session(token, SECRET, now=1000.0 + HOUR, ttl_s=HOUR)
    assert not auth.valid_session(token, SECRET, now=999.0, ttl_s=HOUR)  # from the future


@pytest.mark.parametrize(
    "token",
    ["", "nodot", "abc.def", "1000.", ".sig", "-5.sig", "\u00b2.sig", "\u0661\u0662.sig"],
)
def test_session_malformed(token: str) -> None:
    assert not auth.valid_session(token, SECRET, now=1000.0, ttl_s=HOUR)


def test_session_signed_non_ascii_digits_is_refused_not_a_crash() -> None:
    issued = "\u00b2"  # str.isdigit() is True, int() raises
    token = f"{issued}.{auth._sign(SECRET, issued)}"
    assert not auth.valid_session(token, SECRET, now=1000.0, ttl_s=HOUR)


def test_session_tampered_or_other_secret() -> None:
    token = auth.issue_session(SECRET, now=1000.0)
    _ts, sig = token.split(".")
    assert not auth.valid_session(f"1001.{sig}", SECRET, now=1001.0, ttl_s=HOUR)
    assert not auth.valid_session(token, b"t" * 32, now=1000.0, ttl_s=HOUR)
    assert not auth.valid_session(None, SECRET, now=1000.0, ttl_s=HOUR)


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"sec-fetch-site": "same-origin"}, True),
        ({"sec-fetch-site": "cross-site", "origin": "https://r.example.org"}, False),
        ({"sec-fetch-site": "same-site"}, False),
        ({"origin": "https://r.example.org"}, True),
        ({"origin": "https://r.example.org/"}, True),
        ({"origin": "https://evil.example.com"}, False),
        ({"origin": "http://r.example.org"}, False),
        ({}, False),
    ],
)
def test_same_origin(headers: dict[str, str], expected: bool) -> None:
    assert auth.same_origin(headers, "https://r.example.org/") is expected


def test_cli_new_prints_key_and_hash_line(capsys: pytest.CaptureFixture[str]) -> None:
    assert auth.main(["new", "judges"]) == 0
    out = capsys.readouterr().out
    key = next(w for w in out.split() if w.startswith(auth.KEY_PREFIX))
    assert f"judges:{auth.hash_key(key)}" in out


@pytest.mark.parametrize("label", ["bad label", "a:b", "a,b", "", "x" * 41])
def test_cli_rejects_bad_labels(label: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert auth.main(["new", label]) == 2
    assert auth.KEY_PREFIX not in capsys.readouterr().out
