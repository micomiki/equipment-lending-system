"""Publish equipment events via a per-thread reusable RabbitMQ connection.

Pika BlockingConnection is not thread-safe. Each FastAPI worker thread therefore
has its own connection and channel. Broken connections are discarded and a
publish is retried once; a repeated event is possible if acknowledgement was
lost, so consumers should remain idempotent.
"""

import json
import os
import threading

import pika

RABBITMQ_URL = os.getenv(
    "RABBITMQ_URL",
    "amqp://lending:lending_dev_password@localhost:5672/%2F",
)
EXCHANGE = "equipment.events"
_STATE = threading.local()


def _discard_connection():
    conn = getattr(_STATE, "connection", None)
    _STATE.channel = None
    _STATE.connection = None
    if conn is not None and conn.is_open:
        try:
            conn.close()
        except (pika.exceptions.AMQPError, OSError):
            pass


def _get_channel():
    conn = getattr(_STATE, "connection", None)
    channel = getattr(_STATE, "channel", None)
    if conn is not None and conn.is_open and channel is not None and channel.is_open:
        return channel

    _discard_connection()
    conn = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
    try:
        channel = conn.channel()
        channel.exchange_declare(
            exchange=EXCHANGE,
            exchange_type="topic",
            durable=True,
        )
        channel.confirm_delivery()
    except Exception:
        if conn.is_open:
            conn.close()
        raise
    _STATE.connection = conn
    _STATE.channel = channel
    return channel


def publish_event(event_type, equipment):
    message = {
        "event_type": event_type,
        "equipment_id": equipment["id"],
        "name": equipment["name"],
        "description": equipment["description"],
        "status": equipment.get("status", "active"),
    }
    body = json.dumps(message)
    for attempt in range(2):
        try:
            channel = _get_channel()
            channel.basic_publish(
                exchange=EXCHANGE,
                routing_key=event_type,
                body=body,
                properties=pika.BasicProperties(
                    delivery_mode=2,
                    content_type="application/json",
                ),
            )
            return
        except (pika.exceptions.AMQPError, OSError):
            _discard_connection()
            if attempt == 1:
                raise
