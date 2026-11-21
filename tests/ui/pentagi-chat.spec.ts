import { expect, test } from '@playwright/test';
import { chatFixture } from './chat-fixture';

for (const prompt of ['http://host.docker.internal:9000/shop', 'Scan http://host.docker.internal:9000/shop with PentAGI',
  'https://preview.example.test/shop', 'Scan https://preview.example.test/shop with PentAGI']) {
  test(`chat launches external scan directly: ${prompt}`, async ({ page }) => {
    const state = await chatFixture(page);
    const calls: { method: string; params: any }[] = [];
    const target = prompt.match(/https?:\/\/\S+/)![0];
    let launch = { id: 'pentagi_launch_one', project_id: 'scan_project', flow_id: '42', title: 'Fixture scan', status: 'created', targets: [target] };
    const session = { id: 'chat_pentagi_scan', title: prompt, project_id: null, messages: [
      { role: 'user', content: prompt },
      { role: 'assistant', content: 'PentAGI accepted flow 42.', pentagi_launch: launch },
    ] };
    await page.route('http://127.0.0.1:8765/rpc', async route => {
      if (route.request().method() === 'OPTIONS') return route.fallback();
      const { id, method, params } = route.request().postDataJSON();
      if (!method.startsWith('chat.pentagi_')) return route.fallback();
      calls.push({ method, params });
      let result: any;
      if (method === 'chat.pentagi_scan') { state.chats = [session]; result = session; }
      else {
        launch = { ...launch, status: method === 'chat.pentagi_stop' ? 'finished' : 'running' };
        session.messages[1].pentagi_launch = launch;
        result = launch;
      }
      await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
    });
    await page.goto('/');
    await page.getByRole('textbox', { name: 'Message' }).fill(prompt);
    await page.getByRole('button', { name: 'Send', exact: true }).click();
    const card = page.getByRole('region', { name: 'PentAGI chat scan' });
    await expect(card.getByRole('status')).toContainText('flow 42');
    await expect(card).toContainText(target);
    await expect(page.getByRole('region', { name: 'Task setup' })).toHaveCount(0);
    expect(calls[0].params).toMatchObject({ message: prompt, project_id: null });
    expect(calls[0].params.request_id).toMatch(/^[a-f0-9-]{36}$/);
    await card.getByRole('button', { name: 'Refresh PentAGI status' }).click();
    await expect(card.getByRole('status')).toContainText('running');
    await page.reload();
    await expect(card.getByRole('status')).toContainText('running');
    await card.getByRole('button', { name: 'Stop PentAGI scan' }).click();
    await expect(card.getByRole('status')).toContainText('finished');
    await expect(card.getByRole('button', { name: 'Stop PentAGI scan' })).toHaveCount(0);
    expect(calls.filter(call => call.method === 'chat.pentagi_scan')).toHaveLength(1);
    expect(calls.at(-1)?.params).toEqual({ id: session.id, launch_id: launch.id });
    expect(state.calls.some(call => ['chat.agent', 'harness.start', 'chat.autopilot', 'autopilot.plan'].includes(call.method))).toBe(false);
  });
}

test('chat shows missing PentAGI configuration and reuses the same request ID on retry', async ({ page }) => {
  await chatFixture(page);
  const requestIds: string[] = [];
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const { id, method, params } = route.request().postDataJSON();
    if (method !== 'chat.pentagi_scan') return route.fallback();
    requestIds.push(params.request_id);
    await route.fulfill({ json: { id, error: { message: 'Set PENTAGI_MODEL_PROVIDER to a provider configured in PentAGI.' } }, headers: { 'Access-Control-Allow-Origin': '*' } });
  });
  await page.goto('/');
  await page.getByRole('textbox', { name: 'Message' }).fill('/pentagi scan http://localhost:9000/');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'PENTAGI_MODEL_PROVIDER' })).toBeVisible();
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect.poll(() => requestIds.length).toBe(2);
  expect(requestIds[0]).toBe(requestIds[1]);
});

test('questions mentioning PentAGI and a URL remain ordinary chat', async ({ page }) => {
  const state = await chatFixture(page);
  await page.goto('/');
  await page.getByRole('textbox', { name: 'Message' }).fill('Can you explain how PentAGI scans http://localhost:9000/?');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect.poll(() => state.calls.filter(call => call.method === 'chat.agent').length).toBe(1);
  expect(state.calls.some(call => call.method === 'chat.pentagi_scan')).toBe(false);
});
