import pytest

from hwaudit.__main__ import PASSWORD_ENV_VAR, init_audit, normalize_address, strip_quotes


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


def test_init_audit_password_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr("sys.argv", ["hwaudit", "--address", "https://server:4447", "--hostid", "client.test.local"])
	monkeypatch.setenv(PASSWORD_ENV_VAR, "'pass'word'")
	host_id, service_client = init_audit(None)
	assert host_id == "client.test.local"
	assert service_client.password == "pass'word"


@pytest.mark.parametrize(
	"args, message",
	[
		(["--hostid", "client.test.local", "--password", "secret"], "Address not set"),
		(["--address", "https://server:4447", "--password", "secret"], "Host id and username not set"),
		(["--address", "https://server:4447", "--hostid", "client.test.local"], "Password not set"),
	],
)
def test_init_audit_missing_arguments(monkeypatch: pytest.MonkeyPatch, args: list[str], message: str) -> None:
	monkeypatch.delenv(PASSWORD_ENV_VAR, raising=False)
	monkeypatch.setattr("sys.argv", ["hwaudit", *args])
	with pytest.raises(RuntimeError, match=message):
		init_audit(None)
