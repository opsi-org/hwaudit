import argparse
import os
import sys

from opsi.logging import DEFAULT_COLORED_FORMAT, LOG_ERROR, TRACE, get_logger, logging_config, secret_filter
from opsi.opsi.service.client import ServiceClient
from opsi.opsi.service.model.object import to_json
from opsi.opsi.service.model.type import to_host_id

from hwaudit import __version__

logger = get_logger("hwaudit")

PASSWORD_ENV_VAR = "HWAUDIT_PASSWORD"


def strip_quotes(value: str) -> str:
	"""Remove whitespace and quotes that surround the whole value."""
	value = value.strip()
	while len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
		value = value[1:-1].strip()
	return value


def normalize_address(address: str) -> str:
	"""Remove surrounding quotes and append the rpc path to http(s) urls."""
	address = strip_quotes(address)
	if address.startswith(("https://", "http://")) and not address.rstrip("/").endswith("/rpc"):
		address = address.rstrip("/") + "/rpc"
	return address


def init_audit(logFile: str | None) -> tuple[str, ServiceClient]:
	"""
	Initialize hardware audit.

	This method parses command line arguments, configures logging and creates
	the service client. If --help or --version are specified, it reacts accordingly.

	:param logFile: Default logfile that is used if nothing is specified in args.

	:returns: Tuple of host id and service client.
	"""
	parser = argparse.ArgumentParser(
		description="Perform hardware audit on a client and sent the result to an opsi server.", add_help=False
	)
	parser.add_argument("--help", action="store_true", help="Display help.")
	parser.add_argument("--version", action="version", version=__version__)
	parser.add_argument(
		"--log-level",
		"--loglevel",
		"-l",
		default=LOG_ERROR,
		dest="logLevel",
		type=int,
		choices=[0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
		help="Set the desired loglevel.",
	)
	parser.add_argument("--log-file", "-f", dest="logFile", default=logFile, help="Path to file where debug logs will be written.")
	parser.add_argument("--hostid", "-h", help="Hostid that will be used. If nothing is set the value from --username will be used.")
	parser.add_argument(
		"--username", "-u", help="Username to connect to the service. If nothing is set the value from --hostid will be used."
	)
	# Having required=True breaks --help as it exits with exitcode 1
	parser.add_argument(
		"--password",
		"-p",
		help=f"Password for authentication. Prefer the environment variable {PASSWORD_ENV_VAR}, command line arguments are visible to other users.",
	)
	parser.add_argument("--address", "-a", help="Address to connect to. Example: https://server.domain.local:4447")

	opts = parser.parse_args()

	if opts.help:
		parser.print_help()
		sys.exit(0)

	log_file = os.path.expanduser(strip_quotes(opts.logFile)) if opts.logFile else None

	logging_config(stderr_format=DEFAULT_COLORED_FORMAT, stderr_level=opts.logLevel, file_level=opts.logLevel, log_file=log_file)

	logger.notice("Starting hardware audit version %s", __version__)

	if not opts.address or not strip_quotes(opts.address):
		raise RuntimeError("Address not set")
	address = normalize_address(opts.address)

	host_id = opts.hostid or opts.username
	username = opts.username or opts.hostid
	if not (username and host_id):
		raise RuntimeError("Host id and username not set")

	raw_password = opts.password or os.environ.get(PASSWORD_ENV_VAR)
	if not raw_password:
		raise RuntimeError("Password not set")

	username = strip_quotes(username)
	password = strip_quotes(raw_password)
	host_id = to_host_id(strip_quotes(host_id))
	secret_filter.add_secrets(raw_password, password)

	service_client = ServiceClient(
		address=address,
		username=username,
		password=password,
		verify="accept_all",
		user_agent=f"opsi hwaudit {__version__}",
		jsonrpc_create_methods=True,
		jsonrpc_create_objects=True,
	)

	return host_id, service_client


def main() -> int:
	"""
	Main method for hwaudit.

	This method controls the execution flow. Depending on the
	architecture/platform, different methods are important and called
	to perform the Hardware Audit.

	:returns: Exit code, 0 on success.
	"""
	if sys.platform == "win32":
		from .hwaudit_windows import get_hwaudit

		log_dir = r"C:\opsi.org\tmp"
	else:
		from .hwaudit_posix import get_hwaudit

		log_dir = "/var/log/opsi"

	log_file = os.path.join(log_dir, "hwaudit.log")
	try:
		os.makedirs(log_dir, exist_ok=True)
	except Exception as err:
		logger.error("Could not create log directory '%s': %s", log_dir, err, exc_info=True)  # noqa
		log_file = None

	host_id, service_client = init_audit(log_file)
	logger.notice("Connecting to service at '%s' as '%s'", service_client.base_url, service_client.username)
	exit_code = 0
	with service_client.connection():
		try:
			logger.notice("Fetching opsi hw audit configuration")
			config = service_client.auditHardware_getConfig()  # ty: ignore[missing-attribute]

			logger.notice("Running hardware inventory")
			audit_hardware_on_hosts = get_hwaudit(config=config, host_id=host_id)

			logger.notice("Marking hardware information as obsolete")
			service_client.auditHardwareOnHost_setObsolete(host_id)  # ty: ignore[missing-attribute]

			logger.notice("Sending hardware information to service")
			if logger.isEnabledFor(TRACE):
				logger.trace(to_json(audit_hardware_on_hosts))
			service_client.auditHardwareOnHost_createObjects(audit_hardware_on_hosts)  # ty: ignore[missing-attribute]
		except Exception:
			logger.exception("Hardware audit failed")
			exit_code = 1
	logger.notice("Exiting...")
	return exit_code


if __name__ == "__main__":
	sys.exit(main())
