import {expect, test} from '@playwright/test';
import {chatFixture} from './chat-fixture';

async function connectionFixture(page: import('@playwright/test').Page) {
  const state = await chatFixture(page);
  const saved: any[] = [];
  await page.route('http://127.0.0.1:8765/rpc', async route => {
    if (route.request().method() === 'OPTIONS') return route.fallback();
    const {id, method, params = {}} = route.request().postDataJSON();
    let result: any;
    if (method === 'settings.connections') result = {openai_compatible:{provider:'openai_compatible', model:'custom-loaded', api_base_url:'https://fixture.example/v1'}};
    else if (method === 'settings.credentials') result = {openai:true, anthropic:true, deepseek:true, openai_compatible:true, remote_ollama:true};
    else if (method === 'models.discover') result = {ok:true, models:[{id:`${params.provider}-one`,label:'First available model'},{id:`${params.provider}-two`,label:'Second available model'}],detail:'2 models available.'};
    else if (method === 'settings.save') {saved.push(params); result=params;}
    else return route.fallback();
    await route.fulfill({headers:{'Access-Control-Allow-Origin':'*'},json:{id,result}});
  });
  return {state,saved};
}

test('every connection offers a model select and ChatGPT uses subscription setup', async ({page}) => {
  const {saved} = await connectionFixture(page);
  await page.goto('/');
  await page.getByRole('navigation',{name:'Main navigation'}).getByRole('button',{name:'Settings',exact:true}).click();
  const provider = page.getByRole('combobox',{name:'Provider',exact:true});
  const categories = page.getByRole('group',{name:'AI connection type'});
  for (const [label, ids] of [
    ['Subscription', ['codex','claude_code','gemini_cli']],
    ['Paid APIs', ['hinoki','openai','anthropic','gemini','deepseek']],
    ['Custom LLMs', ['ollama','openai_compatible','remote_ollama','crucible']],
  ] as const) {
    const category = categories.getByRole('button',{name:label,exact:true});
    await category.click();
    await expect(category).toHaveAttribute('aria-pressed','true');
    await expect(provider.locator('option')).toHaveCount(ids.length);
    for (const id of ids) {
      await provider.selectOption(id);
      await expect(page.getByRole('combobox',{name:'Model',exact:true})).toBeVisible();
      await expect(page.getByRole('option',{name:'Second available model'})).toHaveCount(1);
      await page.getByRole('combobox',{name:'Model',exact:true}).selectOption({label:'Second available model'});
    }
  }
  await categories.getByRole('button',{name:'Subscription',exact:true}).click();
  await expect(provider).toHaveValue('gemini_cli');
  await provider.selectOption('codex');
  await expect(page.getByText('API key saved',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('textbox',{name:'Server address',exact:true})).toHaveCount(0);
  await page.getByRole('combobox',{name:'Model',exact:true}).selectOption('codex-two');
  await page.getByRole('button',{name:'Save connection',exact:true}).click();
  await expect.poll(() => saved.length).toBe(1);
  expect(saved[0].provider).toBe('codex');expect(saved[0].model).toBe('codex-two');
  await page.screenshot({path:test.info().outputPath('chatgpt-settings.png'),fullPage:true});
});

test('custom identifiers remain optional and saved endpoints survive provider changes',async({page})=>{
  await connectionFixture(page);await page.goto('/');
  await page.getByRole('navigation',{name:'Main navigation'}).getByRole('button',{name:'Settings',exact:true}).click();
  await page.getByRole('button',{name:'Custom LLMs',exact:true}).click();
  await page.getByRole('combobox',{name:'Provider',exact:true}).selectOption('openai_compatible');
  await expect(page.getByRole('textbox',{name:'Server address',exact:true})).toHaveValue('https://fixture.example/v1');
  await page.getByRole('combobox',{name:'Model',exact:true}).selectOption('__custom__');
  await page.getByRole('textbox',{name:'Custom model identifier',exact:true}).fill('custom-new');
  await expect(page.getByRole('button',{name:'Save connection',exact:true})).toBeEnabled();
});

test('failed Full Disk Access probe does not claim a denied grant or show process dropdown',async({page})=>{
  await chatFixture(page);
  await page.addInitScript(()=>{
    (window as any).__TAURI_INTERNALS__={invoke:async(cmd:string,args:any)=>{
      if(cmd==='mac_permission_status')return {full_disk:null,screen_recording:true,accessibility:true,process:'/debug/path'};
      if(cmd==='rpc')return (await (await fetch('http://127.0.0.1:8765/rpc',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:1,...args})})).json()).result;
      return {};
    }};
  });
  await page.goto('/');
  await page.getByRole('navigation',{name:'Main navigation'}).getByRole('button',{name:'Settings',exact:true}).click();
  await page.getByRole('tab',{name:'Computer & apps',exact:true}).click();
  const panel=page.getByLabel('Mac permissions');
  await expect(panel.getByText('Granted',{exact:true})).toHaveCount(2);
  await expect(panel.getByText('Check in macOS Settings',{exact:true})).toBeVisible();
  await expect(panel.getByText('Not granted to this app',{exact:true})).toHaveCount(0);
  await expect(page.getByText('App being checked',{exact:true})).toHaveCount(0);
});
