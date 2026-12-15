import re
from typing import Any

import pywintypes
from opsi.logging import get_logger
from opsi.opsi.service.model.object import AuditHardwareOnHost
from opsi.opsi.service.model.type import to_hardware_device_id, to_hardware_vendor_id, to_int, to_list
from opsi_legacy.System import hardwarePredefinedInventory

from hwaudit.common import HardwareConfig, to_audit_hardware_on_hosts
from hwaudit.windows_values import VALUE_MAPPING

logger = get_logger("hwaudit")

DEFAULT_NAMESPACE = r"root\cimv2"
OPERATION_REGEX = re.compile(r"^(\w+)([\*\/\+\-\%]\d.*)$")
VARCHAR_REGEX = re.compile(r"^varchar\s*\(\s*(\d+)\s*\)", re.IGNORECASE)
REGISTRY_QUERY_REGEX = re.compile(r"^\[\s*([^\]]+)\s*\]\s*(\S+.*)\s*$")


def _wmi_classes(conf: HardwareConfig):
	"""Yield the hardware classes of the config which can be queried via WMI."""
	for one_class in conf:
		if one_class.get("Class") is None or one_class["Class"].get("Opsi") is None or one_class["Class"].get("WMI") is None:
			continue
		yield one_class


def split_namespace(wmi_query: str) -> tuple[str, str]:
	"""
	Split an optional namespace prefix from a WMI query.

	A query can be prefixed with "namespace=<namespace>:".

	:returns: Tuple of namespace and query.
	"""
	if not wmi_query.startswith("namespace="):
		return DEFAULT_NAMESPACE, wmi_query
	prefix, separator, query = wmi_query.partition(":")
	if not separator:
		raise ValueError(f"Invalid WMI query '{wmi_query}': ':' missing after namespace")
	return prefix.split("=", 1)[1].strip().lower(), query


def make_wmi_objects(conf: HardwareConfig) -> dict[str, Any]:
	namespaces = [DEFAULT_NAMESPACE]
	for one_class in _wmi_classes(conf):
		# A class can consist of multiple queries, each with its own namespace
		for wmi_query in one_class["Class"]["WMI"].split(";"):
			try:
				namespace = split_namespace(wmi_query)[0]
			except ValueError:
				# Reported when the query is executed
				continue
			if namespace not in namespaces:
				namespaces.append(namespace)

	# Import wmi only when needed
	# Import on module level can lead to problems during system startup
	import wmi  # ty: ignore[unresolved-import]

	wmis = {}
	for namespace in namespaces:
		try:
			wmis[namespace] = wmi.WMI(namespace=namespace)
		except pywintypes.com_error as error:
			logger.error("Failed to connect to WMI namespace '%s': %s", namespace, error)
	return wmis


def _query_wmi(wmis: dict[str, Any], wmi_query: str) -> tuple[Any, str]:
	"""
	Execute a WMI query.

	:param wmi_query: Query with optional namespace prefix and optional "&<associated class>" suffix.

	:returns: Tuple of the found objects and the associated class (empty if there is none).
	"""
	map_class = ""
	parts = wmi_query.split("&")
	if len(parts) == 2:
		wmi_query, map_class = parts

	namespace, wmi_query = split_namespace(wmi_query)
	if namespace not in wmis:
		raise ValueError(f"WMI namespace '{namespace}' is not available")
	logger.info("Query: %s for namespace %s", wmi_query, namespace)
	return wmis[namespace].query(wmi_query), map_class


def _apply_method(value: Any, method: str) -> Any:
	try:
		return eval(f"value.{method}", {}, {"value": value})
	except Exception as error:  # noqa
		logger.debug("Method '%s' on function value '%s' failed: '%s'", method, value, error)
		logger.warning("Method '%s' failed on value '%s'", method, value)
		return value


def _apply_operation(value: Any, operation: str) -> Any:
	try:
		return eval(f"value{operation}", {}, {"value": value})
	except Exception as error:  # noqa
		logger.debug("Operation '%s' on function value '%s' failed: '%s'", operation, value, error)
		logger.warning("Operation '%s' failed on value '%s'", operation, value)
		return value


def _force_hardware_id(opsi_name: str, value: Any) -> Any:
	"""Convert vendor and device ids to their canonical form. Returns None if the value is not valid."""
	if opsi_name in ("vendorId", "subsystemVendorId"):
		converter = to_hardware_vendor_id
		description = "vendor"
	elif opsi_name in ("deviceId", "subsystemDeviceId"):
		converter = to_hardware_device_id
		description = "device"
	else:
		return value

	try:
		return converter(value)
	except ValueError as error:
		logger.debug("Forcing hardware %s id on '%s' failed: %s", description, value, error)
		return None


def _get_attribute_value(item: dict[str, Any], obj: Any, associator: Any, wmi_class: str, opsi_name: str, attribute: str) -> Any:
	"""
	Read and convert a single WMI attribute.

	:returns: The converted value or None if the value is not available or not valid.
	"""
	attribute = attribute.strip()
	attr_class = wmi_class

	if "::" in attribute:
		attr_class, attribute = attribute.split("::", 1)

	method = None
	if "." in attribute:
		attribute, method = attribute.split(".", 1)

	operation = None
	match = OPERATION_REGEX.search(attribute)
	if match:
		attribute = match.group(1)
		operation = match.group(2)

	try:
		if attr_class == wmi_class and hasattr(obj, attribute):
			value = getattr(obj, attribute)
		elif associator is not None and hasattr(associator, attribute):
			value = getattr(associator, attribute)
		else:
			if associator is None:
				logger.warning("%s.%s: failed to get attribute '%s' from object '%s'", opsi_name, item["Opsi"], attribute, repr(obj))
			else:
				logger.warning(
					"%s.%s: failed to get attribute '%s' from objects %s",
					opsi_name,
					item["Opsi"],
					attribute,
					[repr(obj), repr(associator)],
				)
			return None
	except pywintypes.com_error as error:
		logger.warning("%s.%s: failed to read attribute '%s': %s", opsi_name, item["Opsi"], attribute, error)
		return None

	if isinstance(value, tuple) and len(value) == 1:
		value = value[0]

	if method and value is not None:
		value = _apply_method(value, method)

	if operation and value is not None:
		value = _apply_operation(value, operation)

	value = _force_hardware_id(item["Opsi"], value)
	if value is None:
		return None

	if isinstance(value, str):
		value = value.strip()

	mapping_key = f"{attr_class}.{attribute}"
	logger.debug("Searching mapping for '%s'", mapping_key)
	if mapping_key in VALUE_MAPPING:
		mapping = VALUE_MAPPING[mapping_key]
		value = [mapping.get(str(val), val) for val in to_list(value)]
		if len(value) == 1:
			value = value[0]
		logger.debug("Mapping applied. Value:'%s'", value)

	if isinstance(value, (list, tuple)):
		value = ", ".join(str(val) for val in value)

	varchar_match = VARCHAR_REGEX.match(item.get("Type", ""))
	if varchar_match:
		value = str(value)
		max_len = to_int(varchar_match.group(1))
		if len(value) > max_len:
			logger.warning("Skipping value '%s': string is too long (maximum length: %d)", value, max_len)
			return None

	return value


def _get_item_value(item: dict[str, Any], obj: Any, associator: Any, wmi_class: str, opsi_name: str) -> Any:
	"""Return the value of the first WMI attribute (alternatives are separated by "||") that is available."""
	if not item.get("WMI"):
		return None
	for attribute in item["WMI"].split("||"):
		value = _get_attribute_value(item, obj, associator, wmi_class, opsi_name, attribute)
		if value is not None:
			return value
	return None


def getHardwareInformationFromWMI(conf: HardwareConfig) -> dict[str, list[dict[str, Any]]]:
	"""
	Extracts hardware information from WMI.

	This method performs a number of WMI queries regarding
	hardware and stores the replies in a dictionary.

	:param conf: Config extracted from the service_client.

	:returns: Dictionary containing the results of the audit.
	"""
	wmis = make_wmi_objects(conf)

	opsi_values: dict[str, list[dict[str, Any]]] = {}

	for one_class in _wmi_classes(conf):
		opsi_name = one_class["Class"]["Opsi"]
		wmi_queries = one_class["Class"]["WMI"].split(";")
		for wmi_query in wmi_queries:
			try:
				objects, map_class = _query_wmi(wmis, wmi_query)
			except (pywintypes.com_error, ValueError) as error:
				logger.error("Query failed: %s", error)
				continue

			# first element? make new array for multiple devices
			devices = opsi_values.setdefault(opsi_name, [])

			for obj in objects:
				try:
					wmi_class = obj.ole_object.GetObjectText_().split()[2]
					associator = None
					if map_class:
						associators = obj.associators(map_class)
						if len(associators) > 0:
							associator = associators[0]
				except (pywintypes.com_error, IndexError) as error:
					logger.warning("%s: failed to inspect object '%s': %s", opsi_name, repr(obj), error)
					continue

				if len(wmi_queries) == 1 or not devices:
					devices.append({})
				device = devices[-1]

				for item in one_class["Values"]:
					value = _get_item_value(item, obj, associator, wmi_class, opsi_name)
					if value is not None and value != "" and device.get(item["Opsi"]) is None:
						device[item["Opsi"]] = value

				logger.debug("Hardware object is now: '%s'", device)
				if not device:
					logger.info("Skipping empty object")
					devices.pop()
	logger.debug(opsi_values)
	return opsi_values


def getHardwareInformationFromRegistry(
	conf: HardwareConfig, opsiValues: dict[str, list[dict[str, Any]]]
) -> dict[str, list[dict[str, Any]]]:
	"""
	Extracts hardware information from the registry.

	This method queries the windows registry for hardware specification.
	Results are integrated into a dictionary.

	:param conf: Config extracted from the service_client.
	:param opsiValues: Dictionary containing the results of the audit.

	:returns: Dictionary containing the results of the audit.
	"""
	from opsi_legacy.System.Windows import HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE, getRegistryValue

	root_keys = {
		"HKEY_LOCAL_MACHINE": HKEY_LOCAL_MACHINE,
		"HKLM": HKEY_LOCAL_MACHINE,
		"HKEY_CURRENT_USER": HKEY_CURRENT_USER,
		"HKCU": HKEY_CURRENT_USER,
	}
	for one_class in conf:
		if not one_class.get("Class") or not one_class["Class"].get("Opsi"):
			continue

		opsi_name = one_class["Class"]["Opsi"]
		for item in one_class["Values"]:
			registry_query = item.get("Registry")
			if not registry_query:
				continue

			logger.info("Querying: %s", registry_query)
			match = REGISTRY_QUERY_REGEX.search(registry_query)
			if not match:
				logger.error("Bad registry query '%s'", registry_query)
				continue

			key = match.group(1)
			if "\\" not in key:
				logger.error("Bad registry query '%s'", registry_query)
				continue

			root_key, sub_key = key.split("\\", 1)
			value_name = match.group(2)

			if root_key not in root_keys:
				logger.error("Unhandled registry key '%s'", root_key)
				continue

			try:
				value = getRegistryValue(root_keys[root_key], sub_key, value_name)
			except OSError as error:
				logger.error("Failed to get '%s': %s", registry_query, error)
				continue

			if isinstance(value, bytes):
				value = value.decode("utf-8", errors="replace")

			if opsi_name not in opsiValues:
				opsiValues[opsi_name] = [{}]

			for device in opsiValues[opsi_name]:
				device[item["Opsi"]] = value

	return opsiValues


def numstring2Dec(numstring: str | None, base: int = 36) -> int | None:
	"""
	Computes decimal representation.

	This method takes a number string containing digits and letters
	which is interpreted as a base <something> (default 36) number.
	A decimal representation is computed and returned.

	:param numstring: Input number in base <something> system. e.g. '123xyz'.
	:param base: Base of the number system (default 36).

	:returns: Decimal representation of the input or None if the input is not a valid number.
	"""
	if not numstring or not re.fullmatch(r"[0-9A-Za-z]+", numstring):
		return None
	try:
		return int(numstring, base)
	except ValueError:
		return None


def getWMIProperty(key: str, table: str, condition: str | None = None) -> Any:
	"""
	Retrieves WMI properties.

	This method gets a key which it tries to query from an also given
	table with an optional condition.

	:param key: This key should be retrieved from a table in WMI.
	:param table: The key is queried from this table.
	:param condition: If provided this condition is tested in the query.

	:returns: value containing the reply on the query.
	"""
	import wmi  # ty: ignore[unresolved-import]

	wmi_query = f"Select {key} from {table}"
	if condition is not None:
		wmi_query = f"{wmi_query} where {condition}"
	logger.info("performing query: %s", wmi_query)
	reply = wmi.WMI().query(wmi_query)
	if len(reply) == 0:
		return None
	for prop in reply[0].Properties_:
		if prop.Name == key:
			return prop.Value
	return None


# TODO: deprecated
def getDellExpressCode(conf: HardwareConfig, opsiValues: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
	"""
	Extracts the DELL expresscode.

	This method queries WMI for the Manufacturer. If it is DELL,
	the DELL expresscode is queried, converted to decimal and stored.

	:param conf: Config extracted from the service_client.
	:param opsiValues: Dictionary containing the results of the audit.

	:returns: Dictionary containing the results of the audit.
	"""
	try:
		manufacturer = getWMIProperty("Manufacturer", "Win32_ComputerSystem")
		if not manufacturer or "dell" not in str(manufacturer).lower():
			logger.notice("Manufacturer is not DELL, no dellexpresscode stored.")
			return opsiValues

		serial_number = getWMIProperty("SerialNumber", "Win32_SystemEnclosure")
	except Exception:
		logger.exception("Failed to query dellexpresscode")
		return opsiValues

	value = numstring2Dec(serial_number)
	if value is None:
		logger.warning("Invalid serial number '%s', no dellexpresscode stored.", serial_number)
		return opsiValues

	for one_class in conf:
		if one_class.get("Class") is None or one_class["Class"].get("Opsi") is None:
			continue
		opsi_name = one_class["Class"]["Opsi"]
		if opsi_name not in opsiValues:
			continue
		for item in one_class["Values"]:
			if item["Opsi"] == "dellexpresscode":
				for device in opsiValues[opsi_name]:
					device[item["Opsi"]] = value
				logger.notice("stored dellexpresscode %s", value)
	return opsiValues


def get_hwaudit(config: HardwareConfig, host_id: str) -> list[AuditHardwareOnHost]:
	AuditHardwareOnHost.setHardwareConfig(config)

	logger.notice("Fetching hardware information from WMI")
	info = getHardwareInformationFromWMI(config)

	logger.notice("Fetching hardware information from Registry")
	info = getHardwareInformationFromRegistry(config, info)

	logger.notice("Extracting dellexpresscode (if any)")
	info = getDellExpressCode(config, info)

	logger.notice("Fetching predefined hardware information")
	info = hardwarePredefinedInventory(config, info)

	return to_audit_hardware_on_hosts(info, host_id)
