# Member B: task use cases

`SubmitTask.execute` accepts bot/update IDs, caller user/chat IDs, task kind, and
input text. Its injected configuration saves the model and prompt version on the
task. It reserves the update before inserting the task, then commits the task,
accepted notification (ordinal zero), and both outbox intents together. A duplicate
returns `AdmissionResult` with the original task ID, or `None` for an update that
was already processed without a task. Errors propagate so intake cannot acknowledge
an unsuccessful admission.

`GetTaskStatus.execute` checks both user and chat before reading delivery state;
missing and inaccessible tasks both return `None`. `TaskStatusView` contains the
task plus its ordered notification snapshots, keeping computation and delivery
states separate. `ListTaskHistory.execute` returns the latest ten owned tasks.
Each invocation opens a new unit of work through the injected factory.

These application callers use `application/ports/` without importing concrete
adapters or bootstrap. Offline tests use single-process snapshots and do not prove
database isolation or crash recovery. `ExecuteTask` claims and commits before
calling an injected feature resolver; it then atomically saves the fenced result
or retry/failure and its next outbox intents. Completed redelivery skips inference.
Saved attempt budgets survive configuration changes, and inference is bounded by
both task lifetime and remaining lease. Intake owns private-chat validation and
deduplicated explanation replies for invalid input. Only bootstrap registers
concrete feature handlers for future execution orchestration.
