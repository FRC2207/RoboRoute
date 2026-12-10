import base64
import json
import threading
import time

import ntcore

from StructDataStuff import SchemaRegistry, _extract_nested, _strip_wrapper, struct_name


def _schema_body(schema):
    """Convert `struct Name { ... }` to the WPILib schema body for /.schema.

    Inline nested structs are replaced with references; each nested struct is
    registered and published under its own name.
    """
    text, _nested = _extract_nested(_strip_wrapper(schema))
    return text.strip()


def value_to_json(v):
    value_type = v.type()
    value = v.value()

    if value_type == ntcore.NetworkTableType.kRaw or isinstance(
        value, (bytes, bytearray, memoryview)
    ):
        return base64.b64encode(bytes(value)).decode("ascii")

    try:
        json.dumps(value)
    except TypeError:
        return str(value)
    return value


_FLOAT_TYPES = ("double", "float")
_FLOAT_ARRAY_TYPES = ("double[]", "float[]")


def _coerce_for_type(value, type_str):
    """Match a JSON value to an existing topic's type.

    JSON has no int/float distinction, so a whole-number value for a double
    topic arrives as an int and ntcore rejects it as a type mismatch.
    """
    if (
        type_str in _FLOAT_TYPES
        and isinstance(value, int)
        and not isinstance(value, bool)
    ):
        return float(value)

    if type_str in _FLOAT_ARRAY_TYPES and isinstance(value, list):
        return [
            float(item)
            if isinstance(item, int) and not isinstance(item, bool)
            else item
            for item in value
        ]

    return value


class NTHandler:
    def __init__(self, client_name="NTOverAOA", registry=None, on_log=None):
        self.client_name = client_name

        if registry is None:
            self.registry = SchemaRegistry()
        else:
            self.registry = registry

        self.on_log = on_log or (lambda _message: None)

        self.inst = None
        self.poller = None
        self.ip = None
        self.connected = False
        self._subscribers = {}
        self._all_values_sub = None
        self._struct_publishers = {}
        self._heartbeat_ts_pub = None
        self._heartbeat_stop = False
        self._heartbeat_thread = None
        self._heartbeat_base = "RoboRoute/Heartbeat"

    def is_connected(self):
        if not self.connected:
            return False

        if self.inst is None:
            return False

        return self.inst.isConnected()

    def connect(self, ip, timeout=10.0, client_name=None, stop_event=None):
        self.ip = ip

        if client_name is not None:
            self.client_name = client_name

        self.inst = ntcore.NetworkTableInstance.getDefault()
        self.inst.setServer(ip)
        self.inst.startClient4(self.client_name)

        # By default ntcore drops a value equal to the previous one, so a repeated
        # message (e.g. the same Elastic notification sent twice) would never reach
        # the tablet. keepDuplicates forwards every value the robot sets.
        self._all_values_sub = ntcore.MultiSubscriber(
            self.inst,
            [""],
            ntcore.PubSubOptions(keepDuplicates=True, sendAll=True),
        )
        self.poller = ntcore.NetworkTableListenerPoller(self.inst)
        self.poller.addListener(self._all_values_sub, ntcore.EventFlags.kValueRemote)

        start_time = time.monotonic()

        while not self.inst.isConnected():
            if stop_event is not None and stop_event.is_set():
                self.disconnect()
                raise RuntimeError(f"Connection to {ip} cancelled")

            if time.monotonic() - start_time > timeout:
                raise TimeoutError(f"Connection to {ip} timed out")

            time.sleep(0.2)

        self.connected = True
        self._start_heartbeat()

        return self.inst

    def _start_heartbeat(self):
        self._heartbeat_stop = False
        if self._heartbeat_thread is not None and self._heartbeat_thread.is_alive():
            return
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop, daemon=True
        )
        self._heartbeat_thread.start()

    def _heartbeat_loop(self):
        last_publish = 0.0
        heartbeat_topic = self._heartbeat_base
        while self.connected and not self._heartbeat_stop and self.inst is not None:
            now = time.monotonic()
            if now - last_publish >= 0.5:
                try:
                    if self.inst.isConnected():
                        if self._heartbeat_ts_pub is None:
                            topic = self.inst.getTopic(heartbeat_topic)
                            self._heartbeat_ts_pub = topic.genericPublish("double")
                        self._heartbeat_ts_pub.setDouble(time.time())
                except Exception as error:  # noqa: BLE001
                    self.on_log(f"Heartbeat publish failed: {error}")
                last_publish = now
            time.sleep(0.1)

    def _stop_heartbeat(self):
        self._heartbeat_stop = True
        if self._heartbeat_thread is not None:
            self._heartbeat_thread.join(timeout=1.0)
        self._heartbeat_thread = None

    def disconnect(self):
        self.connected = False
        self._stop_heartbeat()

        for subscriber in self._subscribers.values():
            close = getattr(subscriber, "close", None)
            if close is not None:
                close()
        self._subscribers.clear()

        # pyntcore publishers have no close(); dropping the last reference unpublishes.
        self._struct_publishers.clear()

        if self.poller is not None:
            self.poller.close()

            self.poller = None

        if self._all_values_sub is not None:
            self._all_values_sub.close()
            self._all_values_sub = None

        if self.inst is not None:
            self.inst.stopClient()

            self.inst = None

    def read_events(self):
        if self.poller is None:
            return []

        return self.poller.readQueue()

    def put_message(self, msg):
        key = msg.get("key")
        value = msg.get("value")

        if key is None or value is None:
            return False

        if self.inst is None:
            return False

        try:
            schema = msg.get("schema")
            if schema is not None:
                return self._put_struct(key, value, schema)
            entry = self.inst.getEntry(key)
            value = _coerce_for_type(value, entry.getTopic().getTypeString())
            if not entry.setValue(value):
                self.on_log(
                    f"Put failed for {key}: value does not match the topic's "
                    f"type ({entry.getTopic().getTypeString() or 'unknown'})"
                )
                return False
            return True
        except Exception as error:  # noqa: BLE001 - one bad put must not stop the bridge
            self.on_log(f"Put failed for {key}: {error}")
            return False

    def _put_struct(self, key, value, schema):
        if self.inst is None:
            return False

        name = struct_name(schema)
        if name is None:
            raise ValueError("schema must start with 'struct <Name> {'")

        names = self.registry.register(name, schema)
        if not names:
            raise ValueError(f"could not parse schema: {schema}")

        suffix = "[]" if isinstance(value, list) else ""
        data = self.registry.encode_type(f"{name}{suffix}", value)

        # Publish schemas where WPILib tools look for them: /.schema/struct:<Name>.
        for schema_name in names:
            schema_text = self.registry.get_schema(schema_name)
            if schema_text is None:
                continue
            self.inst.addSchema(
                f"struct:{schema_name}", "structschema", _schema_body(schema_text)
            )

        type_str = f"struct:{name}{suffix}"
        cached = self._struct_publishers.get(key)
        if cached is not None and cached[0] == type_str:
            publisher = cached[1]
        else:
            # Release the old publisher (dropping the last reference unpublishes it)
            # before publishing the topic again with the new type.
            cached = None
            self._struct_publishers.pop(key, None)
            publisher = self.inst.getTopic(key).genericPublish(type_str)
            self._struct_publishers[key] = (type_str, publisher)
        publisher.setRaw(data)

        return True

    def subscribe_topics(self, keys):
        if self.inst is None:
            return

        for key in keys:
            if key in self._subscribers:
                continue

            topic = self.inst.getTopic(key)
            if topic is not None:
                self._subscribers[key] = topic.genericSubscribe()

    def build_outgoing(self, event, table_prefix="", subscribed=None):
        data = event.data
        key = data.topic.getName()

        if table_prefix and not key.startswith(table_prefix):
            return None

        if subscribed is not None and key not in subscribed:
            return None

        type_str = data.topic.getTypeString()

        msg = {
            "key": key,
            "time": data.value.time() / 1_000_000.0,
        }

        schema = self.registry.get_schema(type_str)
        if schema is not None:
            msg["schema"] = schema

        try:
            if self.registry.has_type(type_str):
                msg["value"] = self.registry.decode_type(
                    type_str,
                    data.value.value(),
                )
            else:
                msg["value"] = value_to_json(data.value)
        except Exception:  # noqa: BLE001 - fall back when a value cannot be serialized
            msg["value"] = value_to_json(data.value)

        return json.dumps(msg) + "\n"

    def handle_event(self, event, table_prefix="", subscribed=None):
        key = event.data.topic.getName()
        marker = "/.schema/"

        if marker in key:
            name = key.split(marker, 1)[1]

            schema = event.data.value.value()
            if isinstance(schema, bytes):
                schema = schema.decode("utf-8", "replace")
            self.registry.register(name, schema)

            return None

        return self.build_outgoing(event, table_prefix, subscribed)

    def get_topics(self):
        if self.inst is None:
            return []

        topics = self.inst.getTopics()

        return [topic.getName() for topic in topics]

    def topic_exists(self, key):
        if self.inst is None:
            return False

        topic = self.inst.getTopic(key)

        if topic is None:
            return False

        return topic.exists()

    def topic_type(self, key):
        if self.inst is None:
            return ""

        topic = self.inst.getTopic(key)

        if topic is None:
            return ""

        return topic.getTypeString()

    def build_current_value_messages(self, keys, table_prefix=""):
        pending = []
        still_waiting = []

        for key in keys:
            try:
                if table_prefix and not key.startswith(table_prefix):
                    still_waiting.append(key)
                    continue

                if self.inst is None:
                    still_waiting.append(key)
                    continue

                topic = self.inst.getTopic(key)

                if topic is None:
                    still_waiting.append(key)
                    continue

                type_str = topic.getTypeString()
                value = None

                entry = self.inst.getEntry(key)
                current_value = entry.getValue()

                if current_value is not None and current_value.isValid():
                    value = current_value

                if value is None:
                    subscriber = self._subscribers.get(key)
                    if subscriber is None:
                        subscriber = topic.genericSubscribe()
                        self._subscribers[key] = subscriber
                    current_value = subscriber.get()
                    if current_value is not None and current_value.isValid():
                        value = current_value

                if value is None:
                    still_waiting.append(key)
                    continue

                msg = {
                    "key": key,
                    "time": value.time() / 1_000_000.0,
                }

                schema = self.registry.get_schema(type_str)
                if schema is not None:
                    msg["schema"] = schema

                try:
                    if self.registry.has_type(type_str):
                        msg["value"] = self.registry.decode_type(
                            type_str,
                            value.value(),
                        )
                    else:
                        msg["value"] = value_to_json(value)
                except Exception:  # noqa: BLE001 - fall back when a value cannot be serialized
                    msg["value"] = value_to_json(value)

                pending.append((json.dumps(msg) + "\n").encode("utf-8"))

            except Exception:  # noqa: BLE001 - leave unavailable topics for retry
                still_waiting.append(key)

        return pending, still_waiting
