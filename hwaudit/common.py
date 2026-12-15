import json
import logging
from typing import Any

from opsi.logging import get_logger
from opsi.opsi.service.model.object import AuditHardwareOnHost, serialize
from opsi.opsi.service.model.type import to_host_id

logger = get_logger("hwaudit")

HardwareConfig = list[dict[str, Any]]


def to_audit_hardware_on_hosts(info: dict[str, list[dict[str, Any]]], host_id: str) -> list[AuditHardwareOnHost]:
	"""
	Convert the collected hardware information to AuditHardwareOnHost objects.

	AuditHardwareOnHost.setHardwareConfig must be called before.

	:param info: Hardware information grouped by hardware class.
	:param host_id: Id of the host the information belongs to.
	"""
	host_id = to_host_id(host_id)

	if logger.isEnabledFor(logging.INFO):
		logger.info("Hardware information:\n%s", json.dumps(serialize(info), indent=4))

	audit_hardware_on_hosts = []
	for hardware_class, devices in info.items():
		if hardware_class == "SCANPROPERTIES":
			continue

		for device in devices:
			data = {str(attribute): value for attribute, value in device.items()}
			data["hardwareClass"] = hardware_class
			data["hostId"] = host_id
			audit_hardware_on_hosts.append(AuditHardwareOnHost.fromHash(data))

	return audit_hardware_on_hosts
