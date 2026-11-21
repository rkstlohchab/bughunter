import { expect, test } from '@playwright/test';
import { chatFixture } from './chat-fixture';
import { openTool } from './navigation';

const project = { id: 'p1', name: 'Assessment fixture', scope: ['https://shop.example.test/'], authorization: 'Fixture permission', read_only_paths: ['/*'] };

test('assessment workspace launches, reviews evidence, imports and pauses', async ({ page }) => {
  await chatFixture(page);
  const calls: { method: string; params: any }[] = [];
  let status = 'running';
  let launched = false;
  let pending = true;
  const link = () => ({ id: 'artex_link_one', task_id: '42', project_id: 'p1', status, targets: project.scope });
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const { id, method, params } = route.request().postDataJSON();
    if (method === 'projects.list') return route.fulfill({ json: { id, result: [project] }, headers: { 'Access-Control-Allow-Origin': '*' } });
    if (!method.startsWith('artex.')) return route.fallback();
    calls.push({ method, params });
    let result: any;
    if (method === 'artex.status') result = { configured: true, origin: 'http://127.0.0.1:8787' };
    if (method === 'artex.profiles') result = [{ id: '7', name: 'Main profile', provider: 'openai', model: 'fixture-model' }];
    if (method === 'artex.tasks') result = launched ? [{ id: '42', name: 'Assessment fixture', status, link_id: 'artex_link_one', project_id: 'p1' }] : [];
    if (method === 'artex.launch') { launched = true; result = link(); }
    if (method === 'artex.task') result = { link: link(), task: { id: '42', status, goals_total: 2, goals_met: 1 } };
    if (method === 'artex.pending') result = pending ? [{ id: 5, tool_name: 'Bash', agent_name: 'worker', tool_input: { command: 'echo fixture' } }] : [];
    if (method === 'artex.resource') {
      result = params.resource === 'findings' ? [{ id: '13', finding_id: '99', name: 'Header fixture', summary: 'Observed header', severity: 'low' }] :
        params.resource === 'graph' ? { nodes: [{ id: '1', type: 'goal', payload: 'Fixture goal' }, { id: '2', type: 'finding', payload: 'Fixture finding' }], edges: [{ src: '1', dst: '2', rel: 'proves' }] } :
        params.resource === 'assets' ? { nodes: [{ key: 'a:10', kind: 'endpoint', label: '/shop' }], edges: [] } :
        { items: [{ seq: 1, worker: 'worker', kind: 'tool_result', summary: 'Recorded a fixture response.' }], total: 1 };
    }
    if (method === 'artex.decide') { pending = false; result = { ok: true }; }
    if (method === 'artex.finding') result = { id: '99', finding_id: '99', name: 'Header fixture', report: 'Fixture evidence report' };
    if (method === 'artex.import_finding') result = { id: 'finding_one', status: 'hypothesis' };
    if (method === 'artex.export') result = { filename: 'assessment.md', content: '# Fixture assessment\n\nEvidence preserved.' };
    if (method === 'artex.control') { status = params.action === 'pause' ? 'paused' : 'running'; result = link(); }
    await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
  });
  await page.goto('/');
  expect(calls).toHaveLength(0); // Home has no advanced-service polling.
  await openTool(page, 'Assessments');
  await page.getByRole('combobox', { name: 'advanced engine project', exact: true }).selectOption('p1');
  await page.getByRole('button', { name: 'Start assessment', exact: true }).click();
  await expect(page.locator('summary').filter({ hasText: 'Recorded a fixture response.' })).toBeVisible();
  expect(calls.find(call => call.method === 'artex.launch')?.params).toMatchObject({ project_id: 'p1', timeout_seconds: 1800 });
  const sections = page.getByRole('navigation', { name: 'Assessment task sections' });
  await sections.getByRole('button', { name: 'Asset graph', exact: true }).click();
  await page.getByRole('button', { name: 'Inspect node a:10: /shop' }).press('Enter');
  await expect(page.getByText('Node a:10', { exact: true })).toBeVisible();
  await sections.getByRole('button', { name: 'Approvals', exact: true }).click();
  await expect(page.getByText('echo fixture', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Allow this testing action', exact: true }).click();
  await expect(page.getByText('No pending actions for this task.')).toBeVisible();
  await sections.getByRole('button', { name: 'Findings', exact: true }).click();
  await page.getByRole('button', { name: 'Inspect finding', exact: true }).click();
  await page.getByRole('button', { name: 'Import into BugHunter findings' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Imported as a hypothesis' })).toBeVisible();
  await sections.getByRole('button', { name: 'Report', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Fixture assessment', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Pause assessment', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Resume assessment', exact: true })).toBeEnabled();
  await page.screenshot({ path: 'artifacts/assessments.png', fullPage: true });
  expect(calls.filter(call => call.method === 'artex.launch')).toHaveLength(1);
});

for (const message of ['Test this website https://shop.example.test/', 'Can you audit this website https://shop.example.test/']) {
  test(`plain language starts combined website testing: ${message}`, async ({ page }) => {
    const state = await chatFixture(page);
    const calls: any[] = [];
    await page.route('http://127.0.0.1:8765/rpc', async route => {
      if (route.request().method() === 'OPTIONS') return route.fallback();
      const { id, method, params } = route.request().postDataJSON();
      let result: any;
      if (method === 'chat.website_scan') {
        calls.push(params);
        const session = { id: 'chat_assessment', title: message, messages: [{ role: 'user', content: message },
          { role: 'assistant', content: 'Assessment started.', artex_task: { id: 'link_one', task_id: '42', status: 'running', targets: [project.scope[0]] } }] };
        state.chats = [session]; result = session;
      } else if (method === 'artex.task') result = { link: { id: 'link_one', task_id: '42', status: 'running', targets: project.scope } };
      else return route.fallback();
      await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
    });
    await page.goto('/');
    await page.getByRole('textbox', { name: 'Message', exact: true }).fill(message);
    await page.getByRole('button', { name: 'Send', exact: true }).click();
    await expect(page.getByRole('region', { name: 'Website assessment progress' })).toContainText('Advanced assessment #42');
    await expect(page.getByRole('region', { name: 'Task setup' })).toHaveCount(0);
    expect(calls[0].message).toBe(message);
    expect(calls[0].request_id).toMatch(/^[a-f0-9-]{36}$/);
    expect(state.calls.some(call => call.method === 'chat.agent')).toBe(false);
  });
}

test('Hinoki is a selectable primary API with setup instructions and live model selection', async ({ page }) => {
  await chatFixture(page);
  let saved: any;
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const { id, method, params } = route.request().postDataJSON();
    let result: any;
    if (method === 'settings.credentials') result = { hinoki: true };
    else if (method === 'models.discover') result = { models: params.provider === 'hinoki' ? [{ id: 'account-model-id' }] : [], detail: 'Fixture catalog' };
    else if (method === 'settings.hinoki') result = { api_base_url: 'https://inference.hinoki.security/v1', endpoint_check: 'API requires credentials.' };
    else if (method === 'settings.save') { saved = params; result = params; }
    else return route.fallback();
    await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
  });
  await page.goto('/');
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Settings', exact: true }).click();
  await page.getByRole('button', { name: 'Paid APIs', exact: true }).click();
  await page.getByRole('button', { name: 'Hinoki Offensive One', exact: false }).click();
  await expect(page.getByRole('heading', { name: 'Use Hinoki as your main AI' })).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Model', exact: true })).toHaveValue('account-model-id');
  await page.locator('details').filter({ hasText: 'Input USD / million tokens' }).locator('summary').click();
  await page.getByRole('checkbox', { name: 'I have checked these prices.' }).check();
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect.poll(() => saved?.provider).toBe('hinoki');
  expect(saved.model).toBe('account-model-id');
  expect(saved.local_only).toBe(false);
});

for (const chooseGuide of [false, true]) {
  test(`website guidance starts no scan or tool run: ${chooseGuide ? 'Guide me button' : 'plain language'}`, async ({ page }) => {
    const state = await chatFixture(page);
    const calls: string[] = [];
    await page.route('http://127.0.0.1:8765/rpc', async route => {
      if (route.request().method() === 'OPTIONS') return route.fallback();
      const { id, method, params } = route.request().postDataJSON();
      calls.push(method);
      if (method !== 'chat.send') return route.fallback();
      expect(params.website_guidance).toBe(true);
      const session = { id: 'chat_guide', title: 'Website guide', messages: [{ role: 'user', content: params.message }, { role: 'assistant', content: 'First, choose the website you want to assess.' }] };
      state.chats = [session];
      await route.fulfill({ json: { id, result: session }, headers: { 'Access-Control-Allow-Origin': '*' } });
    });
    await page.goto('/');
    await page.getByRole('textbox', { name: 'Message', exact: true }).fill(chooseGuide ? 'Test this website https://shop.example.test/' : 'Guide me through testing my website');
    if (chooseGuide) await page.getByRole('button', { name: 'Guide me', exact: true }).click();
    await page.getByRole('button', { name: 'Send', exact: true }).click();
    await expect(page.getByText('First, choose the website you want to assess.', { exact: true })).toBeVisible();
    expect(calls).not.toContain('chat.website_scan');
    expect(calls).not.toContain('chat.agent');
    expect(calls.some(method => method.startsWith('artex.') || method === 'harness.start')).toBe(false);
  });
}
