from opsi.logging import get_logger
from opsi.opsi.service.model.object import AuditHardwareOnHost
from opsi_legacy.System import hardwarePredefinedInventory
from opsi_legacy.System.Posix import hardwareExtendedInventory, hardwareInventory

from hwaudit.common import HardwareConfig, to_audit_hardware_on_hosts

logger = get_logger("hwaudit")


def get_hwaudit(config: HardwareConfig, host_id: str) -> list[AuditHardwareOnHost]:
	AuditHardwareOnHost.setHardwareConfig(config)

	logger.notice("Fetching basic hardware information")
	info = hardwareInventory(config)

	logger.notice("Fetching extended hardware information")
	info = hardwareExtendedInventory(config, info)

	logger.notice("Fetching predefined hardware information")
	info = hardwarePredefinedInventory(config, info)

	return to_audit_hardware_on_hosts(info, host_id)
