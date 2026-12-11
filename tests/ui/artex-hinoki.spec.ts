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
    if (method === 'artex.status') result = { configured: true, origin: 'http://127.0.0.1:8787',
      worker_inference: { provider: 'hinoki', model: 'account-model-id', source: 'selected_ai' } };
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
  await page.getByText('Model profiles & limits', { exact: true }).click();
  await expect(page.getByText('No profile selection uses your saved Hinoki connection', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Start assessment', exact: true }).click();
  await expect(page.locator('summary').filter({ hasText: 'Recorded a fixture response.' })).toBeVisible();
  expect(calls.find(call => call.method === 'artex.launch')?.params).toMatchObject({ project_id: 'p1', profile_ids: [], timeout_seconds: 1800 });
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

for (const message of ['Test this website https://shop.example.test/', 'Can you audit this website https://shop.example.test/', 'Test this website shop.example.test']) {
  test(`plain language starts website QA: ${message}`, async ({ page }) => {
    const state = await chatFixture(page);
    const calls: any[] = [];
    const checkPolling = message.startsWith('Test this website https://');
    if (message.startsWith('Can you')) await page.setViewportSize({ width: 520, height: 720 });
    let completed = !checkPolling;
    await page.route('http://127.0.0.1:8765/rpc', async route => {
      if (route.request().method() === 'OPTIONS') return route.fallback();
      const { id, method, params } = route.request().postDataJSON();
      let result: any;
      if (method === 'harness.preferences' && !message.includes('://')) {
        result = { execution_mode: 'full', permissions_configured: true, background: true };
      } else if (method === 'chat.send') {
        expect(params.agent_tools).toBe(true);
        calls.push(params);
        const session = { id: 'chat_assessment', title: message, task_id: 'qa_fixture', messages: [{ role: 'user', content: message },
          { role: 'assistant', content: 'Website QA started.', task_id: 'qa_fixture' }] };
        state.chats = [session]; result = session;
      } else if (method === 'tasks.get') {
        const code = completed ? 404 : 200;
        const outcome = completed ? 'failed' : 'passed';
        result = { id: 'qa_fixture', title: 'Website QA', kind: 'website_audit', status: completed ? 'completed' : 'running',
          result: { routine_qa: true, requests_sent: 1,
            qa_summary: { counts: { [outcome]: 1 }, responses: { [code]: 1 }, tools: ['Built-in policy gateway for public GET requests'],
              coverage_limits: ['Authenticated journeys and account isolation'] },
            checks: [{ name: 'HTTP status', url: '/broken', outcome, detail: `HTTP ${code}`, evidence_ids: ['traffic_fixture'] }],
            pages: [{ status: code, path: `/broken/${'x'.repeat(200)}`, content_type: 'text/html', evidence_ids: ['traffic_fixture'] }] } };
      } else if (method === 'traffic.get') result = { response: { status: 404, body: `Fixture response body\n${'x'.repeat(1000)}` } };
      else if (method === 'website.audit.report') result = { filename: 'website-audit-fixture.md', content: '## Website QA results' };
      else return route.fallback();
      await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
    });
    await page.goto('/');
    if (!message.includes('://')) {
      await page.getByRole('button', { name: 'Agent settings', exact: true }).click();
      await expect(page.getByRole('radio', { name: 'Full access', exact: true })).toHaveAttribute('aria-checked', 'true');
      await page.getByRole('button', { name: 'Close agent settings', exact: true }).click();
    }
    await page.getByRole('textbox', { name: 'Message', exact: true }).fill(message);
    await page.getByRole('button', { name: 'Send', exact: true }).click();
    const report = page.getByRole('region', { name: 'Website QA results' });
    const evidence = report.locator('details').filter({ hasText: 'Checks and evidence' });
    if (checkPolling) {
      await expect(report).toContainText('1 passed');
      await evidence.locator('summary').click();
      await expect(evidence).toHaveAttribute('open', '');
      await evidence.locator('summary').click();
      completed = true;
    }
    await expect(report).toContainText('1 failed');
    await expect(report).toContainText('App-generated report from built-in checks.');
    await expect(report).toContainText('Built-in policy gateway');
    await expect(evidence).not.toHaveAttribute('open');
    const taskCard = page.getByRole('region', { name: 'Task activity and results' });
    const transcript = (await page.locator('.conversation-transcript').boundingBox())!;
    const expectFullWidth = async () => {
      const card = (await taskCard.boundingBox())!;
      expect(card.x).toBeCloseTo(transcript.x, 0);
      expect(card.width).toBeCloseTo(transcript.width, 0);
      expect(await taskCard.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true);
    };
    await expectFullWidth();
    await evidence.locator('summary').press('Enter');
    await expect(report.getByText('Evidence: traffic_fixture')).toBeVisible();
    const responses = report.getByText('Saved responses (1)', { exact: true });
    await responses.click();
    await expectFullWidth();
    await report.getByRole('button', { name: 'View saved response' }).click();
    await expect(report.getByText('Fixture response body', { exact: false })).toBeVisible();
    await expectFullWidth();
    await responses.click();
    await expectFullWidth();
    await expect(page.getByText('Evidence and results', { exact: true })).toHaveCount(0);
    const download = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Save report' }).click();
    expect((await download).suggestedFilename()).toBe('website-audit-fixture.md');
    await expect(page.getByRole('region', { name: 'Task setup' })).toHaveCount(0);
    expect(calls[0].message).toBe(message);
    expect(calls[0].agent_tools).toBe(true);
    expect(calls[0].request_id).toMatch(/^[a-f0-9-]{36}$/);
    expect(state.calls.some(call => call.method === 'chat.agent')).toBe(false);
    expect(state.calls.some(call => call.method === 'harness.start')).toBe(false);
  });
}

test('Hinoki can be saved from the compact connection form', async ({ page }) => {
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
  await page.getByRole('combobox', { name: 'Provider', exact: true }).selectOption('hinoki');
  await expect(page.getByText('API key saved', { exact: true })).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Model', exact: true })).toHaveValue('account-model-id');
  await expect(page.getByText('Advanced options', { exact: true })).toHaveCount(0);
  await expect(page.getByText('Input USD / million tokens', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Hinoki account', exact: true })).toBeVisible();
  await page.getByRole('tabpanel', { name: 'AI connections', exact: true }).screenshot({ path: test.info().outputPath('hinoki-connection.png') });
  await page.getByRole('button', { name: 'Save connection', exact: true }).click();
  await expect.poll(() => saved?.provider).toBe('hinoki');
  expect(saved.model).toBe('account-model-id');
  expect(saved.local_only).toBe(false);
  expect(saved.api_spending_mode).toBe('daily');
  expect(saved.api_daily_budget_usd).toBeNull();
});

test('plain Hinoki chat uses the connection without starting a privileged task', async ({ page }) => {
  const state = await chatFixture(page);
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const { id, method, params } = route.request().postDataJSON();
    let result;
    if (method === 'models.available') {
      result = { active: { provider: 'hinoki', model: 'fixture-model' },
        providers: [{ provider: 'hinoki', label: 'Hinoki', ready: true, models: ['fixture-model'] }] };
    } else if (method === 'harness.preferences') {
      result = { execution_mode: 'full', permissions_configured: true };
    } else if (method === 'chat.send') {
      expect(params.agent_tools).toBe(true);
      result = { id: 'chat_hinoki', title: params.message, messages: [{ role: 'user', content: params.message },
        { role: 'assistant', content: 'Fixture reply from Hinoki.' }] };
      state.chats = [result];
    } else return route.fallback();
    await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
  });
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Choose a model', exact: true })).toContainText('fixture-model');
  await page.getByRole('textbox', { name: 'Message', exact: true }).fill('Hello');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.getByText('Fixture reply from Hinoki.', { exact: true })).toBeVisible();
  expect(state.calls.some(call => ['chat.agent', 'harness.start'].includes(call.method))).toBe(false);
});

test('finished assessment report arrives in chat, survives reload and downloads without another model call', async ({ page }) => {
  const state = await chatFixture(page);
  let completed = false;
  let failRefresh = true;
  const link = { id: 'artex_link_report', task_id: '42', project_id: 'p1', status: 'running', targets: project.scope };
  const report = { id: 'artex_report_fixture', role: 'assistant', source: 'artex_report',
    content: '## Assessment #42 completed\n\n### Saved assessment findings\n\nFixture evidence and coverage gaps.',
    artex_report: { delivery_id: 'delivery_fixture', task_id: '42' } };
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const { id, method, params } = route.request().postDataJSON();
    let result: any;
    if (method === 'chat.artex') {
      result = { id: 'chat_report', title: 'Assessment report fixture', messages: [
        { role: 'user', content: params.message }, { role: 'assistant', content: 'Assessment started.', artex_task: link }] };
      state.chats = [result];
    } else if (method === 'artex.task') {
      result = { link: { ...link, status: completed ? 'done' : 'running' } };
    } else if (method === 'chat.artex_reports') {
      if (failRefresh) {
        failRefresh = false;
        return route.fulfill({ json: { id, error: { message: 'Temporary report connection failure' } }, headers: { 'Access-Control-Allow-Origin': '*' } });
      }
      if (completed && !state.chats[0].messages.some((message: any) => message.id === report.id)) state.chats[0].messages.push(report);
      result = { messages: completed ? [report] : [], pending: !completed, errors: [] };
    } else if (method === 'chat.artex_report_export') {
      expect(params).toEqual({ id: 'chat_report', delivery_id: 'delivery_fixture' });
      result = { filename: 'artex-task-42.md', content: '# Full saved report\n\nFixture evidence and coverage gaps.' };
    } else return route.fallback();
    await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
  });
  await page.goto('/');
  await page.getByRole('textbox', { name: 'Message', exact: true }).fill('/artex scan https://shop.example.test/');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.getByText('Could not refresh saved assessment reports.', { exact: false })).toBeVisible();
  completed = true;
  const heading = page.getByRole('heading', { name: 'Assessment #42 completed', exact: true });
  await expect(heading).toBeVisible({ timeout: 10000 });
  await expect(page.getByRole('heading', { name: 'Saved assessment findings', exact: true })).toBeVisible();
  await expect(page.getByText('Could not refresh saved assessment reports.', { exact: false })).toHaveCount(0);
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download assessment report', exact: true }).click();
  expect((await download).suggestedFilename()).toBe('artex-task-42.md');
  await page.reload();
  await expect(heading).toHaveCount(1);
  await expect(page.getByRole('button', { name: 'Download assessment report', exact: true })).toHaveCount(1);
  expect(state.calls.some(call => ['chat.send', 'chat.agent', 'harness.start'].includes(call.method))).toBe(false);
});

test('late report refresh keeps newer chat replies intact', async ({ page }) => {
  const state = await chatFixture(page);
  let release: () => void = () => {};
  const hold = new Promise<void>(resolve => { release = resolve; });
  let waiting = false;
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const { id, method, params } = route.request().postDataJSON();
    let result: any;
    if (method === 'models.available') {
      result = { active: { provider: 'hinoki', model: 'fixture-model' },
        providers: [{ provider: 'hinoki', label: 'Hinoki', ready: true, models: ['fixture-model'] }] };
    } else if (method === 'chat.artex') {
      result = { id: 'chat_late_report', title: 'Late report fixture', messages: [{ role: 'assistant', content: 'Assessment started.',
        artex_task: { id: 'artex_late', task_id: '42', targets: project.scope } }] };
      state.chats = [result];
    } else if (method === 'artex.task') result = { link: { id: 'artex_late', task_id: '42', status: 'done' } };
    else if (method === 'chat.artex_reports') {
      waiting = true;
      await hold;
      result = { messages: [{ id: 'late_report', role: 'assistant', source: 'artex_report', content: '## Delivered report after reply' }], pending: false, errors: [] };
    } else if (method === 'chat.send') {
      result = { ...state.chats[0], messages: [...state.chats[0].messages,
        { role: 'user', content: params.message }, { role: 'assistant', content: 'Your newer reply is preserved.' }] };
      state.chats = [result];
    } else return route.fallback();
    await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
  });
  await page.goto('/');
  const input = page.getByRole('textbox', { name: 'Message', exact: true });
  await input.fill('/artex scan https://shop.example.test/');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect.poll(() => waiting).toBe(true);
  await input.fill('Thanks');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.getByText('Your newer reply is preserved.', { exact: true })).toBeVisible();
  release();
  await expect(page.getByRole('heading', { name: 'Delivered report after reply', exact: true })).toBeVisible();
  await expect(page.getByText('Your newer reply is preserved.', { exact: true })).toBeVisible();
});

test('retry uses the original website from a failed Full access conversation', async ({ page }) => {
  const state = await chatFixture(page);
  const target = 'Test this website shop.example.test';
  const generic = 'Continue the previous task from its recorded results.';
  const failed = { id: 'chat_failed_qa', title: 'Failed website task', harness_id: 'failed_harness',
    messages: [target, generic, generic].map(content => ({ role: 'user', content })) };
  state.chats = [failed];
  let request: any;
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const { id, method, params } = route.request().postDataJSON();
    let result;
    if (method === 'harness.get') {
      result = { status: 'provider_error', execution_mode: 'full', session: failed, error: 'This task uses specialist permissions.' };
    } else if (method === 'harness.preferences') {
      result = { execution_mode: 'full', permissions_configured: true };
    } else if (method === 'chat.send') {
      request = params;
      result = { id: 'chat_retried_qa', title: 'Website QA', messages: [{ role: 'assistant', content: 'Website QA started.' }] };
      state.chats = [result, failed];
    } else return route.fallback();
    await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Failed website task' }).click();
  const retry = page.getByRole('button', { name: 'Retry website QA', exact: true });
  await expect(retry).toHaveClass(/\bbutton primary\b/);
  await retry.click();
  await expect(page.getByText('Website QA started.', { exact: true })).toBeVisible();
  expect(request).toMatchObject({ id: failed.id, message: target, agent_tools: true });
  expect(state.calls.some(call => ['chat.agent', 'harness.start', 'harness.send'].includes(call.method))).toBe(false);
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
