import pytest

from hwaudit.__main__ import init_audit, normalize_address, strip_quotes


@pytest.mark.parametrize(
	"value, expected",
	[
		("secret", "secret"),
		("'secret'", "secret"),
		('"secret"', "secret"),
		(" '\"secret\"' ", "secret"),
		("pass'word", "pass'word"),
		('pass"', 'pass"'),
		("'", "'"),
	],
)
def test_strip_quotes(value: str, expected: str) -> None:
	assert strip_quotes(value) == expected


@pytest.mark.parametrize(
	"address, expected",
	[
		("https://server:4447", "https://server:4447/rpc"),
		("'https://server:4447/'", "https://server:4447/rpc"),
		("https://server:4447/rpc", "https://server:4447/rpc"),
		("http://server:4447", "http://server:4447/rpc"),
		("server:4447", "server:4447"),
	],
)
def test_normalize_address(address: str, expected: str) -> None:
	assert normalize_address(address) == expected


@pytest.mark.parametrize(
	"args, message",
	[
		(["--hostid", "client.test.local", "--password", "secret"], "Address not set"),
		(["--address", "https://server:4447", "--password", "secret"], "Host id and username not set"),
		(["--address", "https://server:4447", "--hostid", "client.test.local"], "Password not set"),
	],
)
def test_init_audit_missing_arguments(monkeypatch: pytest.MonkeyPatch, args: list[str], message: str) -> None:
	monkeypatch.setattr("sys.argv", ["hwaudit", *args])
	with pytest.raises(RuntimeError, match=message):
		init_audit(None)
