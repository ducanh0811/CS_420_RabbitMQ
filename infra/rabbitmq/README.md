# Member A: broker configuration

Start the broker with `docker compose up -d --wait` and declare the current topology:

```sh
uv run python -m ai_task_assistant.adapters.outbound.rabbitmq.topology
```

The command declares three durable exchanges and queues, the two task bindings,
notification binding, and failed-message binding. Work queues have an explicit
dead-letter exchange. It neither purges nor consumes existing messages.
Changing queue arguments requires a coordinated migration; redeclaration with
different arguments fails. Persistent publisher/consumer adapters remain future work.
