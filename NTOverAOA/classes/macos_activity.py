"""Keep macOS from throttling the bridge while it is running.

When the NTOverAOA window is in the background (or hidden behind the Driver
Station / dashboard), macOS App Nap and timer coalescing stretch short sleeps
and delay thread wakeups, which shows up as lag in the data sent to the tablet.
Declaring a latency-critical, user-initiated activity through NSProcessInfo
opts the process out of that for as long as the activity is held.

This talks to the Objective-C runtime through ctypes so no extra dependency is
needed. Every failure is swallowed: on other platforms, or if anything about the
runtime lookup goes wrong, begin() returns None and end() does nothing.
"""

import contextlib
import ctypes
import ctypes.util
import sys

# NSActivityOptions (Foundation/NSProcessInfo.h)
_NS_ACTIVITY_IDLE_SYSTEM_SLEEP_DISABLED = 1 << 20
_NS_ACTIVITY_USER_INITIATED = 0x00FFFFFF | _NS_ACTIVITY_IDLE_SYSTEM_SLEEP_DISABLED
_NS_ACTIVITY_LATENCY_CRITICAL = 0xFF00000000

_OPTIONS = _NS_ACTIVITY_USER_INITIATED | _NS_ACTIVITY_LATENCY_CRITICAL

_runtime = None


def _load_runtime():
    global _runtime
    if _runtime is not None:
        return _runtime

    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    ctypes.cdll.LoadLibrary(
        "/System/Library/Frameworks/Foundation.framework/Foundation"
    )

    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]

    # objc_msgSend must be called through a prototype matching each message
    # (variadic calls are not ABI-compatible on arm64).
    address = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
    vp = ctypes.c_void_p

    _runtime = {
        "cls": objc.objc_getClass,
        "sel": objc.sel_registerName,
        "send": ctypes.CFUNCTYPE(vp, vp, vp)(address),
        "send_str": ctypes.CFUNCTYPE(vp, vp, vp, ctypes.c_char_p)(address),
        "send_begin": ctypes.CFUNCTYPE(vp, vp, vp, ctypes.c_uint64, vp)(address),
        "send_obj": ctypes.CFUNCTYPE(None, vp, vp, vp)(address),
    }
    return _runtime


def begin(reason="Bridging NetworkTables to the tablet"):
    """Start a latency-critical activity. Returns a token for end(), or None."""
    if sys.platform != "darwin":
        return None

    try:
        rt = _load_runtime()
        sel = rt["sel"]

        process_info = rt["send"](rt["cls"](b"NSProcessInfo"), sel(b"processInfo"))
        ns_reason = rt["send_str"](
            rt["cls"](b"NSString"),
            sel(b"stringWithUTF8String:"),
            reason.encode("utf-8"),
        )
        token = rt["send_begin"](
            process_info,
            sel(b"beginActivityWithOptions:reason:"),
            _OPTIONS,
            ns_reason,
        )
        if not token:
            return None

        # The returned activity is autoreleased; keep it alive until end().
        rt["send"](token, sel(b"retain"))
        return token
    except Exception:  # noqa: BLE001 - best effort; the bridge still works without it
        return None


def end(token):
    """End an activity started by begin()."""
    if not token or sys.platform != "darwin":
        return

    with contextlib.suppress(Exception):
        rt = _load_runtime()
        sel = rt["sel"]
        process_info = rt["send"](rt["cls"](b"NSProcessInfo"), sel(b"processInfo"))
        rt["send_obj"](process_info, sel(b"endActivity:"), token)
        rt["send"](token, sel(b"release"))
