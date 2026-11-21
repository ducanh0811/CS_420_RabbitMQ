"""Independent AI worker process."""

from ai_task_assistant.entrypoints.bot import main

if __name__ == "__main__":
    main("worker")
