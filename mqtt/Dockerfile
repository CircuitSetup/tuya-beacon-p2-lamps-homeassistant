FROM python:3.14-alpine
ARG BUILD_VERSION
ARG BUILD_ARCH
LABEL io.hass.type="app" io.hass.version="${BUILD_VERSION}" io.hass.arch="${BUILD_ARCH}"
RUN pip install --no-cache-dir paho-mqtt==2.1.0
COPY beacon_mqtt.py settings.py /app/
COPY LICENSE /app/LICENSE
CMD ["python3", "-u", "/app/beacon_mqtt.py"]
