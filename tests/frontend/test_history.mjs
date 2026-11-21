import {test} from 'node:test';
import assert from 'node:assert/strict';
import {refreshHistory} from '../../src/ai_task_assistant/adapters/inbound/dashboard/static/history.mjs';

test('refresh includes changed results and delivery status beyond newest page', async () => {
  const tasks = Array.from({length: 120}, (_, i) => ({
    id: String(i).padStart(3, '0'), created_at: new Date(i * 1000).toISOString(),
    status: 'completed', result_text: 'saved result', notifications: [{status: 'delivered'}],
  }));
  const calls = [];
  const page = async (limit, offset) => {
    calls.push({limit, offset});
    return {total: tasks.length, items: tasks.slice(Math.max(0, tasks.length - offset - limit), tasks.length - offset)};
  };
  const refreshed = await refreshHistory(page, 100);
  assert.equal(refreshed.items.length, 100);
  assert.equal(refreshed.items[0].id, '020');
  assert.equal(refreshed.items[0].status, 'completed');
  assert.equal(refreshed.items[0].result_text, 'saved result');
  assert.equal(refreshed.items[0].notifications[0].status, 'delivered');
  assert.deepEqual(calls, [{limit: 50, offset: 0}, {limit: 50, offset: 50}]);
});

test('refresh handles an empty conversation without extra requests', async () => {
  let calls = 0;
  assert.deepEqual(await refreshHistory(async () => {
    calls += 1;
    return {total: 0, items: []};
  }, 100), {total: 0, items: []});
  assert.equal(calls, 1);
});
