FROM python:3.14-alpine
RUN pip install --no-cache-dir paho-mqtt==2.1.0
COPY beacon_mqtt.py /app/beacon_mqtt.py
CMD ["python3", "-u", "/app/beacon_mqtt.py"]
