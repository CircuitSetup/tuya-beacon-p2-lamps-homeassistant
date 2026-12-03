"""Read local app options or the broker credentials supplied by Supervisor."""
import json
import os
from urllib.error import URLError
from urllib.request import Request, urlopen


def broker_service():
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise ValueError("Configure MQTT host and login, or enable the Supervisor MQTT service")
    request = Request("http://supervisor/services/mqtt", headers={"Authorization": "Bearer " + token})
    with urlopen(request, timeout=8) as response:
        result = json.load(response)
    data = result.get("data") if isinstance(result, dict) else None
    if not isinstance(data, dict) or not data.get("host") or "port" not in data:
        raise URLError("Supervisor has no MQTT service yet")
    if data.get("ssl"):
        raise ValueError("A local plain MQTT listener is required for this app")
    return data


def read_config(data):
    legacy = data / "mqtt.json"
    if legacy.is_file():
        return json.loads(legacy.read_bytes())
    options = json.loads((data / "options.json").read_bytes())
    if options.get("mqtt_host"):
        host, port = options["mqtt_host"], options.get("mqtt_port", 1883)
        user, password = options.get("mqtt_username"), options.get("mqtt_password")
    else:
        service = broker_service()
        host, port = service["host"], service["port"]
        user, password = service.get("username"), service.get("password")
    return {"host": host, "port": port, "user": user, "password": password,
            "bridge_url": options.get("bridge_url", "http://127.0.0.1:8099/v1/command"),
            "lamps": {}}
