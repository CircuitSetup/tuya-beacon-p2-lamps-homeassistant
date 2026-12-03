FROM python:3.14-alpine
ARG BUILD_VERSION
ARG BUILD_ARCH
LABEL io.hass.type="app" io.hass.version="${BUILD_VERSION}" io.hass.arch="${BUILD_ARCH}"
WORKDIR /app
RUN pip install --no-cache-dir dbus-fast==5.0.22
COPY tuya_beacon_bridge/*.py ./tuya_beacon_bridge/
COPY LICENSE-upstream run.py ./
CMD ["python3", "-u", "run.py"]
