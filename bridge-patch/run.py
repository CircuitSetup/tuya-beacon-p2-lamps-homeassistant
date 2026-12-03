"""Start the local management and transmit service for a fresh HA installation."""
import json
import logging
from pathlib import Path

from tuya_beacon_bridge.bridge import BridgeConfig, TuyaBeaconBridge
from tuya_beacon_bridge.management import BridgeHTTPServer


def main():
    logging.basicConfig(level=logging.INFO)
    options = json.loads(Path("/data/options.json").read_bytes())
    config = BridgeConfig.from_options(options)
    with BridgeHTTPServer(("127.0.0.1", config.listen_port), TuyaBeaconBridge(config)) as server:
        logging.info("Local Bluetooth bridge ready on port %d", config.listen_port)
        server.serve_forever()


if __name__ == "__main__":
    main()
