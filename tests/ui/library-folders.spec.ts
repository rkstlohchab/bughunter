import {test,expect} from '@playwright/test';
import {chatFixture} from './chat-fixture';

const folder=(origin:string,label:string,extra:Record<string,unknown>={})=>({origin,origin_label:{offline:'Offline: your files and courses',online:'Online: links you added',built_in:'Built-in: BugHunter reference notes'}[origin],label,...extra});

test('a website project does not hide the saved game course in Library',async({page})=>{
 await chatFixture(page);
 await page.addInitScript(()=>localStorage.setItem('bughunter.project','website-project'));
 const projects=[{id:'website-project',name:'Website scan'},{id:'course-project',name:'Game Hacking Course'}];
 const sources=[{id:'game-course',title:'Ultimate Game Hacking Course',status:'ready',project_id:'course-project',library_folder:folder('offline','Game Hacking Course')},
   {id:'website-notes',title:'Website notes',status:'ready',project_id:'website-project',library_folder:folder('offline','Website')}];
 const searches:any[]=[];
 await page.route('http://127.0.0.1:8765/rpc',async route=>{
  if(route.request().method()==='OPTIONS')return route.fallback();
  const {id,method,params}=route.request().postDataJSON();let result:any;
  if(method==='projects.list')result=projects;
  if(method==='sources.list')result=sources;
  if(method==='knowledge.search'){searches.push(params);result=[];}
  if(result===undefined)return route.fallback();
  await route.fulfill({headers:{'Access-Control-Allow-Origin':'*'},json:{id,result}});
 });
 await page.goto('/');await page.getByRole('button',{name:'Library',exact:true}).click();
 await expect(page.getByRole('button',{name:'Ultimate Game Hacking Course',exact:true})).toBeVisible();
 await expect(page.getByLabel('Library project',{exact:true})).toHaveValue('');
 await expect(page.getByLabel('Project',{exact:true})).toHaveValue('website-project');
 await page.getByRole('textbox',{name:'Search knowledge'}).fill('game memory');
 await page.getByRole('button',{name:'Search',exact:true}).click();
 await expect.poll(()=>searches.length).toBe(1);expect(searches[0].project_id).toBeNull();
 await page.getByLabel('Library project',{exact:true}).selectOption('website-project');
 await expect(page.getByRole('button',{name:'Ultimate Game Hacking Course',exact:true})).toHaveCount(0);
 await page.getByLabel('Library project',{exact:true}).selectOption('course-project');
 await expect(page.getByRole('button',{name:'Ultimate Game Hacking Course',exact:true})).toBeVisible();
});

test('Library groups resources by origin and course, and Move to folder saves the choice',async({page})=>{
 await chatFixture(page);const calls:any[]=[];
 const sources=[
  {id:'d1',title:'Day 1 Recon',filename:'Day 1 Recon.mp4',status:'ready',library_folder:folder('offline','Jason Haddix › Bug Hunters Methodology',{author:'Jason Haddix',course:'Bug Hunters Methodology'})},
  {id:'v1',title:'Video 1',filename:'Video 1.mp4',status:'ready',library_folder:folder('offline','game hacking course',{course:'game hacking course',section:'videos'})},
  {id:'y1',title:'YouTube lesson abc',filename:'abc.youtube',status:'ready',library_folder:folder('online','YouTube › NahamSec',{platform:'YouTube',course:'NahamSec'})},
  {id:'r1',title:'commerce-pricing',filename:'commerce-pricing.md',status:'ready',library_folder:folder('built_in','BugHunter reference pack',{course:'BugHunter reference pack'})},
 ];
 await page.route('http://127.0.0.1:8765/rpc',async route=>{
  if(route.request().method()==='OPTIONS')return route.fallback();
  const {id,method,params}=route.request().postDataJSON();let result:any;
  if(method==='sources.list')result=sources;
  if(method==='sources.organize'){calls.push(params);result={updated:params.ids.length,sources:[]};}
  if(result===undefined)return route.fallback();
  await route.fulfill({headers:{'Access-Control-Allow-Origin':'*'},json:{id,result}});
 });
 await page.goto('/');await page.getByRole('button',{name:'Library',exact:true}).click();
 const origins=page.locator('.library-origin > summary');
 await expect(origins).toHaveText([/Offline: your files and courses · 2/,/Online: links you added · 1/,/Built-in: BugHunter reference notes · 1/]);
 await expect(page.locator('.library-folder > summary').filter({hasText:'Jason Haddix › Bug Hunters Methodology'})).toBeVisible();
 await expect(page.locator('.library-folder > summary').filter({hasText:'YouTube › NahamSec'})).toBeVisible();
 await expect(page.getByRole('row').filter({hasText:'Video 1'}).getByText('videos',{exact:true})).toBeVisible();
 await page.getByRole('checkbox',{name:'Select Video 1'}).check();
 await page.getByRole('button',{name:'Move to folder'}).click();
 const dialog=page.getByRole('dialog',{name:'Move to folder'});
 await expect(dialog.getByLabel('Course or channel')).toHaveValue('game hacking course');
 await dialog.getByLabel('Course or channel').fill('Ultimate Game Hacking Course');
 await dialog.getByLabel('Author (optional)').fill('GH Academy');
 await dialog.getByRole('button',{name:'Move',exact:true}).click();
 await expect.poll(()=>calls.length).toBe(1);
 expect(calls[0]).toEqual({ids:['v1'],author:'GH Academy',course:'Ultimate Game Hacking Course'});
});

test('expanded video folders stay within the window and keep their last row actions reachable', async ({ page }) => {
  await chatFixture(page);
  const course = 'Video training';
  const longTitle = 'Lesson 01 ' + 'VeryLongRecordingName'.repeat(12);
  const sources = Array.from({ length: 36 }, (_, index) => ({
    id: 'video-' + (index + 1),
    title: index === 0 ? longTitle : 'Lesson ' + String(index + 1).padStart(2, '0'),
    filename: 'recording-' + (index + 1) + '.mp4',
    status: 'ready',
    created_at: '2026-11-21T09:00:00Z',
    library_folder: folder('offline', course, { section: 'Videos' }),
  }));
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const { id, method } = route.request().postDataJSON();
    if (method !== 'sources.list') return route.fallback();
    await route.fulfill({ headers: { 'Access-Control-Allow-Origin': '*' }, json: { id, result: sources } });
  });
  await page.setViewportSize({ width: 1024, height: 680 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Library', exact: true }).click();
  const resources = page.getByRole('region', { name: course + ' resources' });
  await expect(resources.getByRole('row')).toHaveCount(37);
  for (const width of [1280, 900]) {
    await page.setViewportSize({ width, height: 680 });
    const bounds = await resources.boundingBox();
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
    const lastAction = resources.getByRole('button', { name: 'Delete Lesson 36', exact: true });
    await lastAction.scrollIntoViewIfNeeded();
    await expect(lastAction).toBeInViewport();
  }
});
