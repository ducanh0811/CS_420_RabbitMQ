"""Payload-free platform status, topology setup, and explicit failed-message inspection."""

import argparse
import asyncio
import json
import logging
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import aio_pika
import httpx
from pydantic import ValidationError

from ai_task_assistant.adapters.outbound.rabbitmq.topology import Topology, declare_topology
from ai_task_assistant.application.outbox.dispatcher import utcnow
from ai_task_assistant.bootstrap.logging import configure_logging
from ai_task_assistant.bootstrap.platform import build_database
from ai_task_assistant.bootstrap.settings import PlatformSettings
from ai_task_assistant.contracts.messages import parse_message


async def inspect_failed(
    channel, *, limit: int = 10, topology: Topology | None = None
) -> list[dict]:
    """Temporarily hold distinct deliveries, report references, and requeue all.

    This never replays a job to a work queue. RabbitMQ can change queue order and
    redelivery metadata during inspection; basic.get is not a read-only peek.
    """
    if not 1 <= limit <= 100:
        raise ValueError("Inspection limit must be between 1 and 100")
    queue = await channel.get_queue((topology or Topology()).failed_queue)
    held, summaries = [], []
    try:
        for _ in range(limit):
            delivery = await queue.get(fail=False, timeout=5)
            if delivery is None:
                break
            held.append(delivery)
            summary = {"size_bytes": len(delivery.body)}
            try:
                message = parse_message(delivery.body)
            except ValidationError:
                summary["valid_envelope"] = False
            else:
                summary.update(
                    valid_envelope=True,
                    message_id=str(message.message_id),
                    event_type=message.event_type,
                    correlation_id=str(message.correlation_id),
                )
                for field in ("task_id", "notification_id", "dispatch_generation"):
                    if hasattr(message, field):
                        value = getattr(message, field)
                        summary[field] = str(value) if field.endswith("_id") else value
            summaries.append(summary)
    finally:
        for delivery in held:
            if not delivery.processed and not channel.is_closed:
                await delivery.reject(requeue=True)
    return summaries


async def execute(args, settings: PlatformSettings) -> tuple[dict, int]:
    connection = await aio_pika.connect_robust(settings.rabbitmq_url.get_secret_value(), timeout=10)
    async with connection:
        channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
        topology = Topology()
        if args.command == "setup-topology":
            await declare_topology(channel)
            if args.apply_policies:
                payload = json.loads(
                    await asyncio.to_thread(Path(args.policy_file).read_text, encoding="utf-8")
                )
                broker_url = urlsplit(settings.rabbitmq_url.get_secret_value())
                vhost = unquote(broker_url.path[1:]) or "/"
                auth = httpx.BasicAuth(
                    unquote(broker_url.username or "guest"), unquote(broker_url.password or "guest")
                )
                async with httpx.AsyncClient(
                    base_url=settings.rabbitmq_management_url.get_secret_value(),
                    auth=auth,
                    timeout=10,
                ) as client:
                    for policy in payload["policies"]:
                        response = await client.put(
                            "/api/policies/"
                            + quote(vhost, safe="")
                            + "/"
                            + quote(policy["name"], safe=""),
                            json={
                                key: value
                                for key, value in policy.items()
                                if key not in {"name", "vhost"}
                            },
                        )
                        response.raise_for_status()
            return {"topology": "declared", "policies_applied": args.apply_policies}, 0
        if args.command == "inspect-failed":
            return {
                "messages": await inspect_failed(channel, limit=args.limit),
                "requeued": True,
            }, 0
        queues = {}
        for name in topology.queues:
            queue = await channel.get_queue(name)
            queues[name] = {
                "ready": queue.declaration_result.message_count,
                "consumers": queue.declaration_result.consumer_count,
            }
        database = build_database(settings)
        try:
            async with database.uow() as uow:
                state = await uow.controls.status(
                    now=utcnow(), stale_seconds=settings.heartbeat_stale_seconds
                )
        finally:
            await database.close()
        ready = not args.require_dispatcher or "dispatcher" in state["active_roles"]
        return {
            "scope": "member_a_platform",
            "postgres": "reachable",
            "rabbitmq": "reachable",
            "healthy": ready,
            "queues": queues,
            **state,
        }, 0 if ready else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser(
        "status", help="Read dependency, queue, outbox, and heartbeat state"
    )
    status.add_argument("--require-dispatcher", action="store_true")
    inspect = commands.add_parser(
        "inspect-failed", help="Inspect references then requeue; never replay"
    )
    inspect.add_argument("--limit", type=int, default=10)
    setup = commands.add_parser("setup-topology")
    setup.add_argument("--apply-policies", action="store_true")
    setup.add_argument("--policy-file", default="infra/rabbitmq/policies.json")
    args = parser.parse_args()
    configure_logging()
    try:
        result, status_code = asyncio.run(execute(args, PlatformSettings()))
        print(json.dumps(result, default=str))
    except Exception as error:
        logging.getLogger(__name__).error(
            "platform_command_failed",
            extra={"event": "platform_command_failed", "error_type": type(error).__name__},
        )
        raise SystemExit(1) from None
    raise SystemExit(status_code)


if __name__ == "__main__":
    main()
