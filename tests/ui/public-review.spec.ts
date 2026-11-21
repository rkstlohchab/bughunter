import {expect, test} from '@playwright/test';
import {chatFixture} from './chat-fixture';
import {openWeb,openWorkspaces} from './navigation';

test('retired AI workspace is absent and public rendering remains an explicit option', async ({page}) => {
  const state = await chatFixture(page);
  await page.addInitScript(() => localStorage.setItem('bughunter.project', 'public-project'));
  const project = {id:'public-project',name:'Public fixture',scope:['https://example.test/'],authorization:'Public review',read_only_paths:['/','/assets/*']};
  let started: any;
  const task = {id:'audit',kind:'website_audit',status:'completed',result:{pages:[{path:'/',status:200,evidence_ids:['traffic-fixture']}],requests_sent:3,
    observations:[{title:'HSTS header not observed',detail:'Review the deployment.',path:'/',evidence_ids:['traffic-fixture']}],
    public_render:{title:'Public fixture',text:'Public page text.',message:'Fresh public session. Blocked dependencies may prevent rendering.',blocked_requests:[{}]},assets:[{}]}};
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if(route.request().method()==='OPTIONS') return route.fallback();
    const {id,method,params} = route.request().postDataJSON();
    let result:any;
    if(method==='projects.list') result=[project];
    else if(method==='projects.get') result=project;
    else if(method==='tasks.list') result=[];
    else if(method==='training.workspaces') result=[];
    else if(method==='website.audit.start'){started=params;result=task;}
    else return route.fallback();
    await route.fulfill({json:{id,result},headers:{'Access-Control-Allow-Origin':'*'}});
  });
  await page.goto('/');
  const menu=await openWorkspaces(page);
  await expect(menu.getByRole('button',{name:'AI testing',exact:true})).toHaveCount(0);
  await menu.getByRole('button',{name:'Training lab',exact:true}).click();
  await expect(page.getByRole('button',{name:'AI red team',exact:false})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Cheat Engine',exact:false}).last()).toBeVisible();
  await openWeb(page);
  const render=page.getByRole('checkbox',{name:'Render the public start page',exact:false});
  await expect(render).not.toBeChecked();
  await render.check();
  await page.getByRole('checkbox',{name:'I own this target',exact:false}).check();
  await page.getByRole('button',{name:'Run authorized audit',exact:true}).click();
  await expect(page.getByText('HSTS header not observed',{exact:true})).toBeVisible();
  expect(started).toMatchObject({project_id:'public-project',approved:true,render_public:true});
  await page.getByText('Public page snapshot and coverage',{exact:true}).click();
  await expect(page.getByText('Public page text.',{exact:true})).toBeVisible();
  await page.screenshot({path:test.info().outputPath('public-review.png'),fullPage:true});
  expect(state.calls.some(c=>c.method.startsWith('redteam.')||c.method.startsWith('corpus.'))).toBe(false);
});

test('web testing reads PentAGI flow history on request', async ({page}) => {
  const state = await chatFixture(page);
  let reads = 0;
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const {id, method} = route.request().postDataJSON();
    if (method !== 'pentagi.flows') return route.fallback();
    reads++;
    const payload = reads === 1
      ? {result: [{id: '17', title: 'Staging website review', status: 'finished'}]}
      : reads === 2 ? {result: []} : {error: {message: 'PENTAGI_API_TOKEN is required.'}};
    await route.fulfill({json: {id, ...payload}, headers: {'Access-Control-Allow-Origin': '*'}});
  });

  await page.goto('/');
  await openWeb(page);
  const review = page.getByRole('region', {name: 'Autonomous website audit'});
  await review.getByText('PentAGI flow history', {exact: true}).click();
  const read = review.getByRole('button', {name: 'Read PentAGI flows', exact: true});
  expect(reads).toBe(0);
  await read.click();
  await expect(review.getByRole('list', {name: 'Recent PentAGI flows'})).toContainText('Staging website review · finished');
  await read.click();
  await expect(review.getByText('No PentAGI flows found.', {exact: true})).toBeVisible();
  await read.click();
  await expect(review.getByRole('alert').filter({hasText: 'PENTAGI_API_TOKEN is required.'})).toBeVisible();
  expect(state.calls.some(call => call.method.startsWith('pentest.') || call.method === 'website.audit.start')).toBe(false);
});

for (const target of ['http://host.docker.internal:9000/', 'https://preview.example.test/']) {
test(`PentAGI scan launcher starts, refreshes and stops a flow for ${target}`, async ({page}) => {
  await chatFixture(page);
  await page.addInitScript(() => localStorage.setItem('bughunter.project', 'local-project'));
  const project = {id:'local-project',name:'Project fixture',scope:[target],authorization:'contract test',read_only_paths:['/']};
  const launch = {id:'launch-one',project_id:project.id,flow_id:'42',title:'Local scan',status:'created'};
  const calls:{method:string;params:any}[]=[];
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method()==='OPTIONS') return route.fallback();
    const {id,method,params} = route.request().postDataJSON();
    calls.push({method,params});
    let result:any;
    if (method==='projects.list') result=[project];
    else if (method==='projects.get') result=project;
    else if (method==='tasks.list' || method==='pentagi.launches') result=[];
    else if (method==='pentagi.status') result={launch_available:true,provider:'local-ollama'};
    else if (method==='pentagi.launch') result=launch;
    else if (method==='pentagi.launch_status') result={...launch,status:'running'};
    else if (method==='pentagi.launch_stop') result={...launch,status:'finished'};
    else return route.fallback();
    await route.fulfill({json:{id,result},headers:{'Access-Control-Allow-Origin':'*'}});
  });
  await page.goto('/');
  await openWeb(page);
  const panel=page.getByRole('region',{name:'Autonomous website audit'});
  await panel.getByText('PentAGI automatic scan launcher',{exact:true}).click();
  const start=panel.getByRole('button',{name:'Start PentAGI scan'});
  await expect(start).toBeDisabled();
  await panel.getByRole('checkbox',{name:'Run an automatic PentAGI scan'}).check();
  await expect(start).toBeEnabled();
  await start.click();
  await expect(panel.getByRole('status').filter({hasText:'PentAGI flow 42'})).toContainText('created');
  await panel.getByRole('button',{name:'Refresh status'}).click();
  await expect(panel.getByRole('status').filter({hasText:'PentAGI flow 42'})).toContainText('running');
  await panel.getByRole('button',{name:'Stop PentAGI scan'}).click();
  await expect(panel.getByRole('status').filter({hasText:'PentAGI flow 42'})).toContainText('finished');
  expect(calls.find(call=>call.method==='pentagi.launch')?.params).toEqual({project_id:'local-project',approved:true});
  expect(calls.find(call=>call.method==='pentagi.launch_stop')?.params).toEqual({project_id:'local-project',launch_id:'launch-one'});
});
}
