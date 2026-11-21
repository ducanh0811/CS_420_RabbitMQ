// Refresh every loaded page so older pending tasks can settle in the open thread.
export async function refreshHistory(fetchPage, loadedCount, pageSize = 50) {
  const first = await fetchPage(pageSize, 0);
  const desired = Math.min(Math.max(pageSize, loadedCount), first.total);
  const items = [...first.items];
  for (let offset = pageSize; offset < desired; offset += pageSize) {
    const page = await fetchPage(Math.min(pageSize, desired - offset), offset);
    items.unshift(...page.items);
  }
  const unique = new Map(items.map(task => [task.id, task]));
  return {
    total: first.total,
    items: [...unique.values()].sort((a, b) =>
      new Date(a.created_at) - new Date(b.created_at) || a.id.localeCompare(b.id)),
  };
}
