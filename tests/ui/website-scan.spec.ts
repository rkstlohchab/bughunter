import { expect, test } from '@playwright/test';
import { chatFixture } from './chat-fixture';
import { openWeb } from './navigation';

test('website scanner exposes discovery budgets, methods, parameters, checks and evidence', async ({ page }) => {
  await chatFixture(page);
  await page.addInitScript(() => localStorage.setItem('bughunter.project', 'scan-project'));
  const project = { id: 'scan-project', name: 'Scanner fixture', scope: ['https://site.example.test/'], authorization: 'local test', read_only_paths: ['/*'] };
  let submitted: any;
  const result = { discovery_enabled: true, summary: 'Observed 2 URLs and discovered 3 endpoints.',
    outcome:{status:'completed',conclusion:'No exploitable vulnerability was demonstrated by these checks.',unique_issues:1,
      coverage:{observed_urls:2,discovered_endpoints:3},issues:[{kind:'configuration',title:'CSP missing',severity:'low',
      recommendation:'Add a tested Content-Security-Policy.',classification:'configuration_warning',paths:['/','/products'],evidence_ids:['traffic_base']}],
      not_tested:['Authenticated access and account isolation']},
    pages: [], observations: [], checks: [
    { name: 'cors_origin_comparison', url: 'https://site.example.test/api/products', outcome: 'review', evidence_ids: ['traffic_base', 'traffic_cors'] },
  ], endpoints: [
    { method: 'GET', url: 'https://site.example.test/api/products', status: 'observed', response_status: 200, sources: [{ kind: 'script', evidence_ids: ['traffic_js'] }], evidence_ids: ['traffic_base'], parameters: [] },
    { method: 'POST', url: 'https://site.example.test/api/orders', status: 'skipped', skip_reason: 'method_requires_review', sources: [{ kind: 'openapi', evidence_ids: ['traffic_spec'] }], parameters: [{ name: 'quantity', in: 'body' }] },
  ] };
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const { id, method, params } = route.request().postDataJSON();
    let output: any;
    if (method === 'projects.list') output = [project];
    else if (method === 'projects.get') output = project;
    else if (method === 'tasks.list') output = [];
    else if (method === 'website.audit.start') { submitted = params; output = { id: 'scan-one', status: 'completed', result }; }
    else return route.fallback();
    await route.fulfill({ json: { id, result: output }, headers: { 'Access-Control-Allow-Origin': '*' } });
  });
  await page.goto('/');
  await openWeb(page);
  await page.getByRole('checkbox', { name: 'I own this target' }).check();
  await page.getByRole('spinbutton', { name: 'Page limit' }).fill('50');
  await page.getByRole('spinbutton', { name: 'Scan request budget' }).fill('100');
  await page.getByRole('button', { name: 'Run authorized audit', exact: true }).click();
  const inventory = page.getByRole('region', { name: 'Website endpoint inventory' });
  await expect(inventory.getByRole('heading',{name:'Scan result',exact:true})).toBeVisible();
  await expect(inventory).toContainText('Add a tested Content-Security-Policy.');
  await expect(inventory).toContainText('2 affected URLs');
  await expect(inventory.getByText('traffic_base',{exact:true})).not.toBeVisible();
  await inventory.getByText('Routes and endpoints (2)', {exact:true}).click();
  await expect(inventory).toContainText('method_requires_review');
  await expect(inventory).toContainText('body: quantity');
  await expect(inventory).toContainText('traffic_base');
  expect(submitted).toMatchObject({ project_id: project.id, approved: true, max_pages: 50, max_requests: 100, discover_endpoints: true, check_cors: true, render_public: false });
  await inventory.getByRole('textbox', { name: 'Filter endpoints' }).fill('orders');
  await expect(inventory.getByText('https://site.example.test/api/products', { exact: true })).toHaveCount(1); // The hidden check still retains its evidence.
  await expect(inventory.getByText('https://site.example.test/api/orders', { exact: true })).toBeVisible();
});

test('chat scan command starts immediately without setup or model questions', async ({ page }) => {
  const state = await chatFixture(page);
  let submitted: any;
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const { id, method, params } = route.request().postDataJSON();
    let result: any;
    if (method === 'autopilot.plan') result = { workflow: 'website', requires_approval: true, explanation: 'Scan the scoped website.' };
    else if (method === 'chat.website_scan') {
      submitted = params;
      result = { id: 'chat_scan_fixture', project_id: null, messages: [{ role: 'assistant', content: 'Website scan started.' }] };
      state.chats = [result];
    } else return route.fallback();
    await route.fulfill({ json: { id, result }, headers: { 'Access-Control-Allow-Origin': '*' } });
  });
  await page.goto('/');
  await page.getByRole('textbox', { name: 'Message' }).fill('/scan https://site.example.test/');
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect.poll(() => Boolean(submitted)).toBe(true);
  expect(submitted).toMatchObject({ message:'/scan https://site.example.test/', project_id:null,request_id:expect.any(String) });
  await expect(page.getByRole('region', { name: 'Task setup' })).toHaveCount(0);
  await expect(page.getByText('Website scan started.',{exact:true})).toBeVisible();
  expect(state.calls.some(call => ['chat.agent', 'harness.start', 'chat.pentagi_scan','autopilot.plan'].includes(call.method))).toBe(false);
});
