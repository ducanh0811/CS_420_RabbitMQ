"""Read-only RabbitMQ HTTP metrics; no basic.get, acknowledgements, or mutations."""

import asyncio
import math
from urllib.parse import quote, unquote, urlsplit

import httpx

from ai_task_assistant.adapters.outbound.rabbitmq.topology import Topology


def counter(data: dict, key: str) -> int | None:
    value = data.get(key)
    return value if type(value) is int and value >= 0 else None


def rate(data: dict, key: str) -> float | None:
    stats = data.get("message_stats")
    detail = stats.get(key + "_details") if isinstance(stats, dict) else None
    value = detail.get("rate") if isinstance(detail, dict) else None
    return (
        float(value)
        if type(value) in (float, int) and math.isfinite(value) and value >= 0
        else None
    )


class RabbitManagementReader:
    def __init__(
        self,
        client: httpx.AsyncClient,
        management_url: str,
        amqp_url: str,
        *,
        topology: Topology | None = None,
    ) -> None:
        self.client = client
        url = urlsplit(management_url)
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ValueError("Invalid broker management URL")
        broker = urlsplit(amqp_url)
        if broker.scheme not in ("amqp", "amqps") or not broker.hostname:
            raise ValueError("Invalid AMQP URL")
        self.base = management_url.rstrip("/")
        self.vhost = quote(unquote(broker.path[1:]) or "/", safe="")
        self.auth = httpx.BasicAuth(
            unquote(broker.username or "guest"), unquote(broker.password or "guest")
        )
        self.topology = topology or Topology()

    async def _queue(self, name: str) -> dict:
        response = await self.client.get(
            f"{self.base}/api/queues/{self.vhost}/{quote(name, safe='')}",
            auth=self.auth,
            follow_redirects=False,
        )
        if response.status_code != 200:
            raise RuntimeError("Broker management unavailable")
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Invalid broker metrics")
        return {
            "name": name,
            "ready": counter(data, "messages_ready"),
            "unacked": counter(data, "messages_unacknowledged"),
            "consumers": counter(data, "consumers"),
            "publish_rate": rate(data, "publish"),
            "deliver_rate": rate(data, "deliver_get"),
            "ack_rate": rate(data, "ack"),
            "state": data.get("state") if isinstance(data.get("state"), str) else None,
        }

    async def snapshot(self) -> dict:
        return {
            "queues": list(
                await asyncio.gather(*(self._queue(name) for name in self.topology.queues))
            )
        }
