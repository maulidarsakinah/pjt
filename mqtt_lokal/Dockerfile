FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
  && apt-get install -y --no-install-recommends mosquitto \
  && mkdir -p /etc/mosquitto/conf.d /var/run/mosquitto \
  && printf "listener 1883 0.0.0.0\nallow_anonymous true\n" > /etc/mosquitto/conf.d/local.conf \
  && rm -rf /var/lib/apt/lists/*

COPY mqtt_lokal/requirements.txt /tmp/publisher_requirements.txt
COPY subscriber/requirements.txt /tmp/subscriber_requirements.txt
RUN pip install --no-cache-dir -r /tmp/publisher_requirements.txt -r /tmp/subscriber_requirements.txt \
  && rm -f /tmp/publisher_requirements.txt /tmp/subscriber_requirements.txt

COPY mqtt_lokal /app/mqtt_lokal
COPY subscriber /app/subscriber
COPY mqtt_lokal/entrypoint.sh /app/entrypoint.sh

RUN sed -i 's/\r$//' /app/entrypoint.sh && chmod +x /app/entrypoint.sh

EXPOSE 1883

ENTRYPOINT ["/app/entrypoint.sh"]
