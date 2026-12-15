import sys
from types import SimpleNamespace
from typing import Any

import pytest

from hwaudit import hwaudit_windows
from hwaudit.hwaudit_windows import _get_item_value, getDellExpressCode, make_wmi_objects, numstring2Dec, split_namespace


def test_numstring2dec() -> None:
	assert numstring2Dec("zz") == 35 * 36 + 35
	assert numstring2Dec("2y4955j") == numstring2Dec("2Y4955J") == 2 * 36**6 + 34 * 36**5 + 4 * 36**4 + 9 * 36**3 + 5 * 36**2 + 5 * 36 + 19
	assert numstring2Dec("To Be Filled") is None
	assert numstring2Dec("1_0") is None
	assert numstring2Dec("") is None
	assert numstring2Dec(None) is None


def test_split_namespace() -> None:
	assert split_namespace("select * from Win32_Processor") == (r"root\cimv2", "select * from Win32_Processor")
	assert split_namespace(r"namespace=ROOT\WMI:select * from X") == (r"root\wmi", "select * from X")
	with pytest.raises(ValueError):
		split_namespace(r"namespace=root\wmi")


def test_make_wmi_objects_collects_namespaces_of_all_queries(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setitem(sys.modules, "wmi", SimpleNamespace(WMI=lambda namespace: namespace))
	conf = [{"Class": {"Opsi": "A", "WMI": r"select * from A;namespace=root\wmi:select * from B"}}]
	assert make_wmi_objects(conf) == {r"root\cimv2": r"root\cimv2", r"root\wmi": r"root\wmi"}


def _item(opsi: str, wmi: str, type_: str = "varchar(50)") -> dict[str, Any]:
	return {"Opsi": opsi, "WMI": wmi, "Type": type_}


def test_get_item_value_keeps_zero_and_joins_non_strings() -> None:
	obj = SimpleNamespace(Count=0, Values=(1, 2, 3))
	assert _get_item_value(_item("count", "Count", "int"), obj, None, "Win32_X", "X") == 0
	assert _get_item_value(_item("values", "Values"), obj, None, "Win32_X", "X") == "1, 2, 3"


def test_get_item_value_alternatives_and_length_limit() -> None:
	obj = SimpleNamespace(Name="a" * 20)
	assert _get_item_value(_item("name", "Missing||Name"), obj, None, "Win32_X", "X") == "a" * 20
	assert _get_item_value(_item("name", "Name", "varchar(10)"), obj, None, "Win32_X", "X") is None


def test_dell_expresscode(monkeypatch: pytest.MonkeyPatch) -> None:
	properties = {"Manufacturer": "Dell Inc.", "SerialNumber": "ab"}
	monkeypatch.setattr(hwaudit_windows, "getWMIProperty", lambda key, table, condition=None: properties[key])
	conf = [{"Class": {"Opsi": "COMPUTER_SYSTEM"}, "Values": [{"Opsi": "dellexpresscode"}]}]
	assert getDellExpressCode(conf, {"COMPUTER_SYSTEM": [{}]}) == {"COMPUTER_SYSTEM": [{"dellexpresscode": 10 * 36 + 11}]}

	properties["Manufacturer"] = "Other"
	assert getDellExpressCode(conf, {"COMPUTER_SYSTEM": [{}]}) == {"COMPUTER_SYSTEM": [{}]}
