import json
import queue
import threading
import time

import usb.core

from . import macos_activity
from .nt_handler import NTHandler
from .subscriptions import SubscriptionState
from .usb_handler import USBHandler

TOPIC_RESEND_INTERVAL = 10.0
LOOP_SLEEP = 0.005
USB_MAX_PER_TICK = 64
READER_TIMEOUT = 0.25


class NTOverUSBBridge:
    def __init__(
        self, usb=None, nt=None, on_log=None, on_state=None, on_subscription=None
    ):
        self.usb = usb or USBHandler()
        self.on_log = on_log or (lambda _message: None)
        self.nt = nt or NTHandler(on_log=self.on_log)
        self.subscriptions = SubscriptionState()
        self.on_state = on_state or (lambda _name, _state: None)
        self.on_subscription = on_subscription or (lambda _key, _info: None)

        self._stop = threading.Event()
        self._thread = None
        self._next_push_retry = 0.0
        self._last_topic_send = 0.0
        self._last_read_error = 0.0

    def find_options(self):
        return self.usb.find_options()

    def start(self, ip, vidpid):
        """Start a connection. Returns False while a previous one is still stopping.

        The old worker shares this bridge's stop event and handlers, so starting
        a new one before it has fully exited would let its cleanup tear down the
        new connection.
        """
        if self._thread and self._thread.is_alive():
            return False

        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            args=(ip, vidpid),
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self, wait=True):
        self._stop.set()
        if wait and self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        # Keep a reference to a worker that has not exited yet, so start() can
        # refuse to run a second one alongside it.
        if self._thread is not None and not self._thread.is_alive():
            self._thread = None

    def _run(self, ip, vidpid):
        self._state("usb", "connecting")
        self._state("nt", "connecting")

        self._inbound = queue.Queue(maxsize=USB_MAX_PER_TICK)
        reader = threading.Thread(target=self._usb_reader, daemon=True)
        reader.start()

        # Without this, macOS App Nap / timer coalescing throttles the loop below
        # whenever the window is not frontmost, delaying data to the tablet.
        activity = macos_activity.begin()

        try:
            self.usb.connect(vidpid, stop_event=self._stop)
            self._state("usb", "connected")
            self.nt.connect(ip, timeout=10, stop_event=self._stop)
            self._state("nt", "connected")
            self._send_topic_listing()
            self._last_topic_send = time.monotonic()

            while not self._stop.is_set():
                self._drain_inbound()
                self._process_nt_events()
                self._process_initial_values()
                # The server (robot code / sim) is what owns the NT connection; when it goes
                # away we are just a client and lose it. Detect the drop so the app stops
                # showing a stale "connected" indicator and stops listing leftover topics.
                if not self.nt.is_connected():
                    self._log("NetworkTables connection lost")
                    self._state("nt", "disconnected")
                    break
                # The periodic topic listing doubles as the liveness signal the tablet uses
                # to detect a software disconnect, so send it even once subscribed.
                if time.monotonic() - self._last_topic_send >= TOPIC_RESEND_INTERVAL:
                    self._send_topic_listing()
                    self._last_topic_send = time.monotonic()
                time.sleep(LOOP_SLEEP)
        except TimeoutError as error:
            if not self._stop.is_set():
                self._log(f"Connection timed out: {error}")
        except (OSError, RuntimeError, usb.core.USBError) as error:
            if not self._stop.is_set():
                self._log(f"Connection failed: {self.usb.error_hint(error)}")
        except Exception as error:  # noqa: BLE001 - worker boundary must keep the UI alive
            if not self._stop.is_set():
                self._log(f"Connection failed: {error}")
        finally:
            self._stop.set()
            reader.join(timeout=1)
            self._disconnect()
            macos_activity.end(activity)

    def _usb_reader(self):
        while not self._stop.is_set():
            if not self.usb.is_connected():
                self._stop.wait(READER_TIMEOUT)
                continue

            try:
                command = self.usb.receive_message(timeout=READER_TIMEOUT)
            except usb.core.USBTimeoutError:
                continue
            except (OSError, RuntimeError, usb.core.USBError) as error:
                now = time.monotonic()
                if now - self._last_read_error > 3:
                    self._log(f"USB read error: {self.usb.error_hint(error)}")
                    self._last_read_error = now
                if not self._stop.is_set():
                    self._stop.set()
                return
            except (TypeError, ValueError, json.JSONDecodeError) as error:
                self._log(f"Bad USB message: {error}")
                continue

            if command is None:
                continue

            try:
                self._inbound.put_nowait(command)
            except queue.Full:
                self._log(
                    f"USB inbound queue full, dropping message: "
                    f"{command.get('action', '?')}"
                )

    def _drain_inbound(self):
        for _ in range(USB_MAX_PER_TICK):
            try:
                command = self._inbound.get_nowait()
            except queue.Empty:
                return
            self._handle_command(command)

    def _handle_command(self, command):
        action = command["action"]
        if action == "subscribe":
            keys = command["keys"]
            new_keys = self.subscriptions.add(keys)
            self.nt.subscribe_topics(new_keys)
            for key in new_keys:
                self.on_subscription(key, {"value": "", "time": None})
            self._log(f"Subscribed to {len(keys)} topics")
        elif action == "put":
            key = command.get("key", "")
            self._log(f"NT put [{key}]")
            self.nt.put_message(command)
        else:
            self._log(f"Unknown USB action: {action}")

    def _process_nt_events(self):
        outbound = []
        for event in self.nt.read_events():
            try:
                message = self.nt.handle_event(
                    event,
                    subscribed=self.subscriptions.subscribed(),
                )
            except Exception as error:  # noqa: BLE001 - one bad schema must not stop the bridge
                self._log(f"NetworkTables event error: {error}")
                continue

            if not message:
                continue

            try:
                parsed = json.loads(message)
                key = parsed.get("key", "")
                info = self.subscriptions.note_value(key, parsed.get("value"))
                if info is not None:
                    self.on_subscription(key, info)
            except (TypeError, ValueError, json.JSONDecodeError):
                pass

            outbound.append(message.encode("utf-8"))

        if outbound:
            self._send_messages(outbound)

    def _process_initial_values(self):
        now = time.monotonic()
        if now < self._next_push_retry:
            return

        keys = self.subscriptions.take_initial()
        if not keys:
            return

        messages, waiting = self.nt.build_current_value_messages(keys)
        if messages:
            self._send_messages(messages)
        self.subscriptions.requeue_initial(waiting)
        self._next_push_retry = now + 0.5

    def _send_topic_listing(self):
        topics = self.nt.get_topics()
        message = (json.dumps({"topics": topics}) + "\n").encode("utf-8")
        self._send_messages([message])
        self._log(f"Sent {len(topics)} topic names")

    def _send_messages(self, messages):
        try:
            self.usb.send_messages(messages)
        except usb.core.USBTimeoutError:
            return
        except (OSError, RuntimeError, usb.core.USBError) as error:
            self._log(f"USB write error: {self.usb.error_hint(error)}")
            self._stop.set()

    def _disconnect(self):
        # Tell the tablet we are going away before releasing the USB interface, so it can
        # drop the stale accessory handle and reopen it for the next connection.
        try:
            if self.usb.is_connected():
                message = (json.dumps({"disconnect": True}) + "\n").encode("utf-8")
                self.usb.send_messages([message])
        except Exception as error:  # noqa: BLE001 - best-effort notification
            self._log(f"USB disconnect notify failed: {error}")
        try:
            self.usb.disconnect()
        except Exception as error:  # noqa: BLE001 - cleanup must continue
            self._log(f"USB disconnect failed: {error}")
        try:
            self.nt.disconnect()
        except Exception as error:  # noqa: BLE001 - cleanup must continue
            self._log(f"NT disconnect failed: {error}")

        self.subscriptions.clear()
        self.on_subscription(None, None)
        self._state("usb", "disconnected")
        self._state("nt", "disconnected")

    def _log(self, message):
        self.on_log(str(message))

    def _state(self, name, state):
        self.on_state(name, state)
