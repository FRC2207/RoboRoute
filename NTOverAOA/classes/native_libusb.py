"""Locate the libusb shared library bundled by the `libusb` Python package.

Windows and macOS have no system libusb by default, so NTOverAOA ships the copy
from the `libusb` package (and PyInstaller bundles it). Linux uses the system
library, so lookups there return None and callers fall back to the default
search.
"""

import os
import platform
import site
import sys

if sys.platform == "win32":
    _PLATFORM_DIR = "windows"
    LIBRARY_NAME = "libusb-1.0.dll"
elif sys.platform == "darwin":
    _PLATFORM_DIR = "macos"
    LIBRARY_NAME = "libusb-1.0.dylib"
else:
    _PLATFORM_DIR = None
    LIBRARY_NAME = None


def _architecture():
    machine = platform.machine().lower()

    if machine in ("arm64", "aarch64"):
        return "arm64"

    if machine in ("x86_64", "amd64"):
        return "x86_64" if sys.maxsize > 2**32 else "x86"

    return "x86"


def _package_library_path():
    try:
        if sys.platform == "win32":
            from libusb._platform.windows import DLL_PATH
        elif sys.platform == "darwin":
            from libusb._platform.macos import DLL_PATH
        else:
            return None
    except Exception:  # noqa: BLE001 - the package raises ImportError/NotImplementedError
        return None

    return str(DLL_PATH)


def find_libusb_library():
    """Return the path of the bundled libusb library, or None on Linux / if missing."""
    if LIBRARY_NAME is None:
        return None

    path = _package_library_path()

    if path and os.path.isfile(path):
        return path

    roots = []

    bundled_root = getattr(sys, "_MEIPASS", None)
    if bundled_root:
        # The bundle can hold libraries for several architectures; only the one
        # matching this process can be loaded, so check its directory first.
        candidate = os.path.join(
            bundled_root,
            "libusb",
            "_platform",
            _PLATFORM_DIR,
            _architecture(),
            LIBRARY_NAME,
        )
        if os.path.isfile(candidate):
            return candidate

        roots.append(bundled_root)

    roots.append(sys.prefix)

    roots += [path for path in site.getsitepackages() if os.path.isdir(path)]

    for root in roots:
        for dirpath, _dirs, files in os.walk(root):
            if LIBRARY_NAME in files:
                return os.path.join(dirpath, LIBRARY_NAME)

    return None
