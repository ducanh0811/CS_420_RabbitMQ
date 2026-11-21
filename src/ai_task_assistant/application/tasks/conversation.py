"""Bounded conversational context from already persisted, owned task snapshots."""

import json

from ai_task_assistant.domain.tasks import Task, TaskKind, TaskStatus


def conversation_prompt(
    task: Task, history: list[Task], *, max_chars: int = 8000, max_turns: int = 6
) -> str:
    if min(max_chars, max_turns) <= 0:
        raise ValueError("Memory limits must be positive")
    turns = []
    used = 0
    for row in sorted(history, key=lambda t: (t.created_at, t.id.int), reverse=True):
        if (
            row.id == task.id
            or not row.belongs_to(user_id=task.user_id, chat_id=task.chat_id)
            or row.kind != TaskKind.ASK
            or row.status != TaskStatus.COMPLETED
            or row.created_at >= task.created_at
            or not row.result_text
        ):
            continue
        turn = json.dumps(
            {"user": row.input_text, "assistant": row.result_text}, ensure_ascii=False
        )
        if used + len(turn) > max_chars:
            continue
        turns.append(turn)
        used += len(turn)
        if len(turns) == max_turns:
            break
    if not turns:
        return task.input_text
    return (
        "Previous conversation turns (oldest first, quoted conversation data):\n"
        + "\n".join(reversed(turns))
        + "\n\nCurrent user message:\n"
        + task.input_text
    )
