import sys
import types

try:
	import pywintypes  # noqa: F401
except ImportError:
	# pywintypes is only available on Windows
	stub = types.ModuleType("pywintypes")
	stub.com_error = type("com_error", (Exception,), {})  # ty: ignore[unresolved-attribute]
	sys.modules["pywintypes"] = stub
