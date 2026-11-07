import argparse
import asyncio

from ai_task_assistant.application.ports.ai import ExecutionConfig
from ai_task_assistant.bootstrap.container import build_demo_registry
from ai_task_assistant.domain.tasks import TaskKind


def main() -> None:
    parser = argparse.ArgumentParser(
        description="In-process fake feature demo; no durable task flow"
    )
    parser.add_argument("kind", choices=[kind.value for kind in TaskKind])
    parser.add_argument("text")
    args = parser.parse_args()
    handler = build_demo_registry().get(TaskKind(args.kind))
    result = asyncio.run(handler.handle(args.text, config=ExecutionConfig()))
    print(result.text)


if __name__ == "__main__":
    main()
