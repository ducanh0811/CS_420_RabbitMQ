from unittest.mock import AsyncMock

from ai_task_assistant.adapters.outbound.rabbitmq.topology import (
    FAILED_EXCHANGE,
    FAILED_QUEUE,
    NOTIFICATION_QUEUE,
    TASK_QUEUE,
    declare_topology,
)


async def test_topology_routes_both_features_and_dead_letters():
    channel = AsyncMock()
    queues = {name: AsyncMock() for name in (TASK_QUEUE, NOTIFICATION_QUEUE, FAILED_QUEUE)}
    channel.declare_queue.side_effect = lambda name, **kwargs: queues[name]
    await declare_topology(channel)
    assert {call.kwargs["routing_key"] for call in queues[TASK_QUEUE].bind.await_args_list} == {
        "task.ask.v1",
        "task.summarize.v1",
        "task.news.v1",
    }
    assert queues[NOTIFICATION_QUEUE].bind.await_args.kwargs["routing_key"] == "telegram.send.v1"
    assert queues[FAILED_QUEUE].bind.await_args.kwargs["routing_key"] == "#"
    for call in channel.declare_queue.await_args_list:
        assert call.kwargs["durable"] is True
        if call.args[0] != FAILED_QUEUE:
            assert call.kwargs["arguments"] == {"x-dead-letter-exchange": FAILED_EXCHANGE}
