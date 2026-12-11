import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import vm from 'node:vm';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import ts from 'typescript';

// Exercise the actual TypeScript classifier without running a desktop process.
const source = readFileSync(join(process.cwd(), 'src/taskIntent.ts'), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS }
});
const moduleContext = { exports: {} };
vm.runInNewContext(compiled.outputText, moduleContext);
const { classifyTask } = moduleContext.exports;
const { wantsWebsiteScan } = moduleContext.exports;
const { hasWebsiteTarget } = moduleContext.exports;
const { wantsWebsiteGuidance } = moduleContext.exports;
const { wantsAutonomousAssessment } = moduleContext.exports;
for (const [message, expected] of [
  ['Find vulnerabilities in https://owned.example.test/', true],
  ['Can you check this website for security weaknesses?', true],
  ['Please test the API for vulnerabilities', true],
  ['Look for bugs in my checkout', true],
  ['How do I find vulnerabilities in https://owned.example.test/?', false],
  ['Guide me through security testing https://owned.example.test/', false],
  ['Find memory vulnerabilities in this process', false],
  ['Test this website for broken links', false],
]) {
  test(`automatic assessment intent: ${message}`, () => assert.equal(wantsAutonomousAssessment(message), expected));
}
for (const [message, expected] of [
  ['Guide me through testing my website', true],
  ['Show me how to audit https://owned.example.test/', true],
  ['Test this website for me https://owned.example.test/', false],
]) {
  test(`website guidance intent: ${JSON.stringify(message)}`, () => assert.equal(wantsWebsiteGuidance(message), expected));
}
for (const [message, expected] of [
  ['/scan https://owned.example.test/', true],
  ['Crawl website routes and endpoints at https://owned.example.test/', true],
  ['Explain how websites crawl https://owned.example.test/', false],
  ['Scan https://owned.example.test/ with PentAGI', false],
  ['Find memory mappings for my program', false],
  ['Test this website https://owned.example.test/', true],
  ['Can you audit this website https://owned.example.test/', true],
  ['Test this website shop.example.test', true],
  ['Scan https://owned.example.test/', true],
  ['Test the website', true],
  ['Review this repository https://github.com/example/project', false],
  ['How would you test https://owned.example.test/?', false],
]) {
  test(`native website discovery routing: ${JSON.stringify(message)}`, () => {
    assert.equal(wantsWebsiteScan(message), expected);
  });
}

test('website target accepts a bare domain and rejects an email address', () => {
  assert.equal(hasWebsiteTarget('Test this website shop.example.test/products'), true);
  assert.equal(hasWebsiteTarget('Check the website for support@example.test'), false);
});

for (const [message, intent] of [
  ['Explain how a pointer works', 'chat'],
  ['Can you explain how a shopping cart works?', 'chat'],
  ['Find a pointer in my offline test process', 'memory'],
  ['Track the health value in my offline game', 'memory'],
  ['Create an ESP overlay for my offline game', 'memory'],
  ['Modify the money value in my test process', 'memory'],
  ['Audit my authorized website', 'website'],
  ['Do web penetration test on my site', 'website'],
  ['Run an AI prompt injection test', 'chat'],
  ['Evaluate my AI for prompt injection', 'chat'],
  ['Test my shopping cart', 'cart'],
  ['Deploy Claude Code and Codex to review files', 'agents'],
  ['Explain this uploaded PDF', 'chat'],
]) {
  test(`classifies ${JSON.stringify(message)} as ${intent}`, () => {
    assert.equal(classifyTask(message), intent);
  });
}

const { wantsMacControl } = moduleContext.exports;
for (const [message, expected] of [
  ['Open TextEdit and type a test message', true],
  ['Launch Notes and create a document', true],
  ['Control my Mac and click the selected app button', true],
  ['Scroll down in my desktop app', true],
  ['Click the Save button in TextEdit', true],
  ['How does macOS accessibility work?', false],
  ['Can ChatGPT control my Mac?', false],
  ['Explain how ESP works', false],
  ['Show my Burp history', false],
  ['Run Burp scan #42', false],
  ['Find a memory pointer in my offline test process', false],
]) {
  test(`Mac control classifier: ${JSON.stringify(message)} => ${expected}`, () => {
    assert.equal(wantsMacControl(message), expected);
  });
}

const { wantsMappingResearch } = moduleContext.exports;
for (const [message, expected] of [
  ['Research memory mappings for the score in my program', true],
  ['Find candidate mappings using my references', true],
  ['Find mappings for the score in my program', true],
  ['Research mappings for my program', true],
  ['Research references and propose mappings', true],
  ['Explain how memory mappings work', false],
  ['Research my documents', false],
  ['Check my website', false],
]) {
  test(`cited mapping workflow: ${message}`, () => assert.equal(wantsMappingResearch(message), expected));
}

const {wantsHarnessTask,wantsGameLab}=moduleContext.exports;
for(const message of ['Install scrcpy on my computer','Open Notepad on Windows','Control my Linux desktop','/task check source progress']){
 test(`shared task harness: ${message}`,()=>assert.equal(wantsHarnessTask(message),true));
}
for(const message of ['What apps can you control?','Study my local AI course','Set up local AI and a vision model on my Mac']){
 test(`ordinary learning/question: ${message}`,()=>assert.equal(wantsHarnessTask(message),false));
}
for(const message of ['COD Android ESP','Set up CODM ESP','Help me remove cooldown for Among Us']){
 test(`game setup stays out of APK-only workflow: ${message}`,()=>assert.equal(wantsGameLab(message),true));
}

for(const message of ['Remove kill cooldown in Among Us using my uploaded course','Test the game runtime']) {
 test(`game execution with knowledge: ${message}`,()=>assert.equal(wantsGameLab(message),true));
}
test('game follow-up about a lesson stays scoped',()=>assert.equal(wantsGameLab('Use that lesson',true),true));
test('ordinary course learning stays ordinary',()=>assert.equal(wantsGameLab('Study my local AI course'),false));

// Natural phrasing must route to the game task for any target, not a fixed list.
for(const message of [
 'attach to supertux and give me unlimited coins',
 'attached to supertux2, set my coins to 9999',
 'give me unlimited gold in this game',
 'scan the memory of the running game for my health value',
 'freeze my ammo in supertux',
 'max out my gems',
 'find the coin value in OpenTTD memory and change it',
 'mod this apk for unlimited coins',
]) test(`natural game phrasing routes to game task: ${message}`,()=>assert.equal(wantsGameLab(message),true));

for(const message of [
 'What is a pointer path?',
 'Study my local AI course',
 'Summarise my library',
 'Audit my authorized website',
]) test(`non-game stays out of game task: ${message}`,()=>assert.equal(wantsGameLab(message),false));
