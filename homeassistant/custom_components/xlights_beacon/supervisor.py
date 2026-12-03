"""Use the installed local app's credentials for its own loopback listener."""
from urllib.parse import urlsplit


async def _app_options(hass):
    if "hassio" not in hass.config.components:
        return {}
    from aiohasupervisor import SupervisorError
    from homeassistant.components.hassio import get_supervisor_client

    try:
        app = await get_supervisor_client(hass).addons.addon_info("local_tuya_beacon_p2_lamps")
    except (SupervisorError, TimeoutError, KeyError):
        return {}
    return app.options or {}


async def async_local_app_token(hass, origin, get_options=_app_options):
    """The caller normalizes the origin first. Only the exact app socket qualifies."""
    parsed = urlsplit(origin)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1":
        return None
    options = await get_options(hass)
    try:
        port = int(options.get("listen_port", 8099))
    except (TypeError, ValueError):
        return None
    if origin == f"http://127.0.0.1:{port}":
        return options.get("api_token") or None
    return None
