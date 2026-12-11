import { expect, test } from '@playwright/test';
import { chatFixture } from './chat-fixture';

for (const prompt of ['Find vulnerabilities in https://preview.example.test/shop',
  'Can you test https://preview.example.test/shop for security weaknesses?']) {
  test(`current model chooses assessment tools without an engine name: ${prompt}`, async ({ page }) => {
    const state = await chatFixture(page);
    const calls: string[] = [];
    const flow = { id: 'flow_automatic', status: 'active', targets: ['https://preview.example.test/shop'] };
    await page.route('http://127.0.0.1:8765/rpc', async route => {
      if (route.request().method() === 'OPTIONS') return route.fallback();
      const { id, method, params } = route.request().postDataJSON();
      calls.push(method);
      let result: any;
      if (method === 'chat.send') {
        expect(params.agent_tools).toBe(true);
        expect(params.message).toBe(prompt);
        expect(params.request_id).toMatch(/^[a-f0-9-]{36}$/);
        result = { id: 'chat_automatic', messages: [{ role: 'user', content: prompt },
          { role: 'assistant', content: 'Website assessment started.', pentest_flow: flow }] };
        state.chats = [result];
      } else if (method === 'chat.pentest_status') result = { flow, status: 'active', progress: { subtasks_completed: 0, subtasks_total: 6 } };
      else if (method === 'chat.artex_reports') result = { messages: [], pending: true, errors: [] };
      else return route.fallback();
      await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
    });
    await page.goto('/');
    await page.getByRole('textbox', { name: 'Message', exact: true }).fill(prompt);
    await page.getByRole('button', { name: 'Send', exact: true }).click();
    await expect(page.getByRole('region', { name: 'Native website assessment progress' })).toBeVisible();
    expect(calls).not.toContain('chat.pentagi_scan');
    expect(calls).not.toContain('chat.pentest_scan');
    expect(calls).not.toContain('chat.website_scan');
  });
}

for (const prompt of ['/pentagi scan https://preview.example.test/shop', 'Scan https://preview.example.test/shop with PentAGI']) {
  test(`native assessment uses the app tools and delivers its report: ${prompt}`, async ({ page }) => {
    const state = await chatFixture(page);
    const calls: string[] = [];
    let completed = false;
    const flow = { id: 'flow_native_fixture', targets: ['https://preview.example.test/shop'], status: 'active', attempt: 1 };
    const report = { id: 'native_report', role: 'assistant', source: 'pentest_report',
      content: '## Native assessment completed\n\n### Fixture finding\n\nRecorded response comparison and coverage gaps.',
      artex_report: { delivery_id: 'native_delivery', task_id: flow.id } };
    await page.route('http://127.0.0.1:8765/rpc', async route => {
      if (route.request().method() === 'OPTIONS') return route.fallback();
      const { id, method, params } = route.request().postDataJSON();
      calls.push(method);
      let result: any;
      if (method === 'chat.pentest_scan') {
        expect(params.request_id).toMatch(/^[a-f0-9-]{36}$/);
        result = { id: 'chat_native_fixture', title: prompt, messages: [
          { role: 'user', content: prompt }, { role: 'assistant', content: 'Native assessment started.', pentest_flow: flow }] };
        state.chats = [result];
      } else if (method === 'chat.pentest_status') {
        result = { flow, status: completed ? 'completed' : 'active', progress: { subtasks_completed: completed ? 6 : 1, subtasks_total: 6 } };
      } else if (method === 'chat.artex_reports') {
        if (completed && !state.chats[0].messages.some((message: any) => message.id === report.id)) state.chats[0].messages.push(report);
        result = { messages: completed ? [report] : [], pending: !completed, errors: [] };
      } else if (method === 'chat.artex_report_export') result = { filename: 'native-assessment.md', content: report.content };
      else return route.fallback();
      await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
    });
    await page.goto('/');
    await page.getByRole('textbox', { name: 'Message', exact: true }).fill(prompt);
    await page.getByRole('button', { name: 'Send', exact: true }).click();
    const card = page.getByRole('region', { name: 'Native website assessment progress' });
    await expect(card).toContainText('1/6 subtasks completed');
    await expect(card.getByRole('button', { name: 'Stop native assessment', exact: true })).toBeEnabled();
    completed = true;
    await expect(page.getByRole('heading', { name: 'Fixture finding', exact: true })).toBeVisible({ timeout: 10000 });
    const download = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Download assessment report', exact: true }).click();
    expect((await download).suggestedFilename()).toBe('native-assessment.md');
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Fixture finding', exact: true })).toHaveCount(1);
    expect(calls.filter(method => method === 'chat.pentest_scan')).toHaveLength(1);
    expect(calls).not.toContain('chat.pentagi_scan');
  });
}

for (const prompt of ['Scan http://host.docker.internal:9000/shop with external PentAGI',
  'Scan https://preview.example.test/shop with external PentAGI']) {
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
  await page.getByRole('textbox', { name: 'Message' }).fill('Scan http://localhost:9000/ with external PentAGI');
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
