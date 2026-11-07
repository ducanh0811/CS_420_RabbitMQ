# Member B: notification orchestration

Implement independent delivery claims, accepted-before-final ordering, saved chunk
IDs, and bounded retries. Request new repository methods through the shared ports.
Never call the AI provider while retrying a saved reply.
