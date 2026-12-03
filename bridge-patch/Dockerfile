FROM python:3.14-alpine AS upstream
WORKDIR /source
RUN wget -qO /tmp/base.tar.gz https://codeload.github.com/FinnGrndl/SunsetLampHATuyaBridge/tar.gz/c8fff89e57ea54d77cfaf5f3c7939848c65570b9 && \
    echo "f9485b3a799241a9149d8433df4b67eb492c24f2e07d5157d2c2d40939663ea5  /tmp/base.tar.gz" | sha256sum -c - && \
    tar -xzf /tmp/base.tar.gz --strip-components=1

FROM python:3.14-alpine
ARG BUILD_VERSION
ARG BUILD_ARCH
LABEL io.hass.type="app" io.hass.version="${BUILD_VERSION}" io.hass.arch="${BUILD_ARCH}"
WORKDIR /app
RUN pip install --no-cache-dir dbus-fast==5.0.22
COPY --from=upstream /source/tuya_beacon_bridge/app/tuya_beacon_bridge/mgmt.py /source/tuya_beacon_bridge/app/tuya_beacon_bridge/protocol.py /source/tuya_beacon_bridge/app/tuya_beacon_bridge/__init__.py ./tuya_beacon_bridge/
COPY bridge.py inventory.py management.py node_discovery.py ./tuya_beacon_bridge/
COPY LICENSE-upstream run.py ./
CMD ["python3", "-u", "run.py"]
