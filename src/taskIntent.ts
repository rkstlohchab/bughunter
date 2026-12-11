/** Small, deterministic UI router. This proposes workflows; it never executes a tool. */
export type TaskIntent = 'chat' | 'website' | 'cart' | 'memory' | 'agents' | 'research';

const bareWebsite = /(?:^|[\s(<])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::\d{1,5})?(?:[/?#][^\s<>]*)?(?=$|[\s?.!,:;)>"'])/i;

export function hasWebsiteTarget(message: string): boolean {
  return /https?:\/\/[^\s<>]+/i.test(message) || bareWebsite.test(message);
}

/** Let the current model choose the assessment tools for vulnerability work. */
export function wantsAutonomousAssessment(message: string): boolean {
  const text = message.trim();
  if (wantsWebsiteGuidance(text) || /^(?:how|why|what|where|when|explain|describe|tell me|is it|does it)\b/i.test(text)) return false;
  if (/\b(?:pentagi|artex|repository|repo|codebase|memory)\b|\bsource code\b/i.test(text)) return false;
  return /\b(?:find|look for|check|test|scan|audit|assess|investigate|perform|run|pentest)\b/i.test(text)
    && /\b(?:vulnerabilit(?:y|ies)|vulns?|security|penetration|weakness(?:es)?|bugs?|pentest)\b/i.test(text)
    && (hasWebsiteTarget(text) || /\b(?:website|site|web app|api|checkout|project)\b/i.test(text));
}

/** Website requests use the integrated assessment without requiring a command. */
export function wantsWebsiteScan(message: string): boolean {
  const text = message.trim();
  if (/\b(?:pentagi|artex|repository|repo|codebase)\b|\bsource code\b/i.test(text) || /^(?:how|why|what|where|when|explain|describe|tell me|is it|does it)\b/i.test(text)) return false;
  const action = /^(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?(?:crawl|scan|discover|test|audit|check|inspect|review)\b/i.test(text);
  return /^\/scan\s+https?:\/\/\S+$/i.test(text)
    || action && (/https?:\/\//i.test(text) || /\b(?:website|site|web app|routes?|endpoints?)\b/i.test(text));
}

/** Guidance requests stay on the text-and-Library path and never launch tests. */
export function wantsWebsiteGuidance(message: string): boolean {
  const text = message.trim();
  return /^(?:please\s+)?(?:guide\b|teach\b|walk me\b|show me how\b|help me understand\b|how (?:do|can|should)\b)/i.test(text)
    && /\b(?:websites?|sites?|testing|tests?|scan|audit|assessment|artex)\b|https?:\/\//i.test(text);
}

/** Open the cited mapping workflow; execution still requires a selected native process. */
export function wantsMappingResearch(message: string): boolean {
  const text = message.trim();
  if (/^(?:how|why|what|where|when|explain|describe|tell me)\b/i.test(text)) return false;
  return /\b(?:research|find|propose|verify|check)\b.{0,180}\b(?:memory mappings?|pointer mappings?|candidate mappings?|program mappings?)\b/i.test(text)
    || /\bresearch\b.{0,80}\breferences\b.{0,80}\bmappings?\b/i.test(text)
    || /\b(?:research|find|propose|verify|check)\b.{0,120}\bmappings?\b.{0,120}\b(?:program|process)\b/i.test(text);
}
export function classifyTask(message: string): TaskIntent {
  const text = message.trim().toLowerCase();
  // Ordinary questions should get ordinary answers, not surprise tool launches.
  if (/^(?:how|why|what|where|when|can|could|would|should|explain|describe|tell me|is it)\b/.test(text)) return 'chat';
  if (/\b(?:deploy|delegate|launch|run|use)\b.{0,90}\b(?:subagents?|claude code|codex|coding agents?)\b/i.test(text)) return 'agents';
  // Action requests to monitor or modify values in an offline game belong to the memory workspace.
  // General explanations remain Chat; this router never executes or approves a memory write.
  if (/\b(?:find|scan|locate|inspect|resolve|track|monitor|analy[sz]e|build|create|make|generate|modify|change)\b.{0,130}\b(?:memory|pointers?|cheat engine|process|health address|health value|money value|esp overlay|entity coordinates|game health|game money)\b|\bcheat engine\b/i.test(text)) return 'memory';
  if (/\b(?:audit|test|inspect|review|check|perform|run|do)\b.{0,130}\b(?:cart|checkout|coupon|price validation)\b|\b(?:cart|checkout)\b.{0,50}\b(?:audit|test)\b/i.test(text)) return 'cart';
  if (/\b(?:audit|test|crawl|scan|inspect|review|check|perform|run|do)\b.{0,130}\b(?:websites?|web\s?pages?|web apps?|web applications?|sites?|web penetration test)\b|\b(?:websites?|web applications?)\b.{0,80}\b(?:audit|test)\b/i.test(text)) return 'website';
  if (/\b(?:research|investigate|study)\b.{0,130}\b(?:my sources|my knowledge|documents|research|topic)\b/i.test(text)) return 'research';
  return 'chat';
}

/** Route explicit Mac GUI requests to the permissioned desktop panel.
 * This classifier never performs the requested action or grants access.
 */
export function wantsMacControl(message: string): boolean {
  const request = message.trim();
  if (!request) return false;
  // Questions about tools and explanations are ordinary chat.
  if (/^(?:how|why|what|where|when|can|could|would|should|explain|describe|tell me|is it|does it)\b/i.test(request)) return false;
  // Requests about Burp logs, security testing and memory scanning already
  // have separate scoped workflows. Explicit GUI manipulation is different.
  const namedApp = /\b(?:textedit|notes|finder|safari|chrome|firefox|preview|calculator|pages|numbers|keynote|vscode|visual studio code|burp suite|cheat engine|terminal|desktop app|mac app|application)\b/i;
  const device = /\b(?:my mac(?:book)?|my computer|my desktop|macos|mac os|computer screen|my device)\b/i;
  const controlVerb = /\b(?:open|launch|start|close|switch to|control|operate|automate|click|type|enter|paste|scroll|navigate|press|select|fill out|write in|create a document in)\b/i;
  const guiVerb = /\b(?:click|type|enter|paste|scroll|press|select|fill out|create a document|write in|switch to)\b/i;
  if (/\b(?:control|operate|automate|use)\b.{0,90}\b(?:my mac(?:book)?|my computer|my desktop|my device|mac app|desktop app)\b/i.test(request)) return true;
  if (controlVerb.test(request) && device.test(request)) return true;
  if (controlVerb.test(request) && namedApp.test(request) && (guiVerb.test(request) || /\b(?:open|launch|start)\b/i.test(request))) return true;
  if (/\b(?:click|type|select|scroll|press)\b.{0,90}\b(?:button|menu|tab|window|text field|on screen|in the app)\b/i.test(request)) return true;
  return false;
}

/** Shared desktop harness entry point on macOS, Windows and Linux. */
export function wantsHarnessTask(message:string):boolean {
 const text=message.trim();
 if (/^\/task(?:\s|$)/i.test(text))return true;
 if (/\b(?:reverse[- ]engineer|decompile|disassemble)\b|\b(?:use|run)\s+(?:rea|reverse engineer anything)\b/i.test(text)&&!/^(?:how|why|what|explain|describe)\b/i.test(text))return true;
 if (/^(?:how|why|what|where|when|can|could|would|should|explain|describe|tell me|is it|does it)\b/i.test(text))return false;
 if (/\b(?:course|lesson|library|transcri(?:be|ption)|video analysis|vision model|local (?:ai|model))\b/i.test(text))return false;
 if (wantsMacControl(text))return true;
 if (/\b(?:install|download|uninstall|update)\b.{0,90}\b(?:app|apps|application|software|tool|tools|scrcpy|adb|ffmpeg|agent-desktop|ollama)\b/i.test(text))return true;
 if (/\b(?:open|launch|start|control|operate|automate|click|type|scroll|press|select)\b.{0,100}\b(?:windows|linux|ubuntu|notepad|file explorer|my pc|my laptop|my computer|desktop|application)\b/i.test(text))return true;
 return false;
}

/** Game threads continue only in their originating conversation scope. */
export function gameLabPrefix(message: string): string | undefined {
  return ['/gamelab','/cheat','/esp','/aim','/bgmi','/dma','/valorant','/cs2','/apex','/rust','/fortnite','/pubg','/codm'].find(prefix => message.toLowerCase() === prefix || message.toLowerCase().startsWith(prefix+' '));
}
export function wantsGameLab(message: string, scopedThread = false): boolean {
  if (gameLabPrefix(message) || /\bgamelab\b/i.test(message)) return true;
  // An active game task stays attached when the operator mentions the
  // uploaded course or indexed library; those references are passed
  // through as knowledge-aware investigation context. Only outside a
  // scoped thread do learning/setup queries fall back to ordinary chat.
  if (!scopedThread && /\b(?:course|lesson|library|transcri(?:be|ption)|video analysis|vision model|local (?:ai|model)|ollama|whisper|learn rust|rust programming)\b/i.test(message)
      && !/\b(?:attach|memory|coins?|unlimited|cooldown|esp|aimbot)\b/i.test(message)) return false;
  if (scopedThread) return true;
  if (/\b(?:test|check)\b.{0,50}\bgame runtime\b/i.test(message)) return true;

  // Intent-based routing: any named process plus a memory/value request, so a
  // game the app has never heard of works the same as a well-known one.
  const attach = /\b(?:attach(?:ed)?|hook|connect|bind)\b.{0,40}\b(?:to|into)\b|\b(?:in|inside|for|on)\b\s+(?:my\s+)?(?:running\s+)?\b\w[\w .'-]{1,30}\b\s*(?:game|process|app)\b/i;
  const resource = /\b(?:coins?|gold|money|cash|gems?|diamonds?|credits?|currency|score|points?|health|hp|lives?|ammo|mana|stamina|energy|fuel|xp|level)\b/i;
  const unlimited = /\b(?:unlimited|infinite|max(?:ed)?(?: out)?|999+|give me (?:more|all)|top up|refill|never (?:run out|dies?|decreases?)|god ?mode|freeze)\b/i;
  const memoryVerb = /\b(?:scan|search|find|locate|read|write|modify|change|edit|set|patch|inject|freeze|trainer|mod(?:ify|ding)?)\b/i;
  const gameWord = /\b(?:game|player|save ?file|process|apk|emulator)\b/i;
  const mechanic = /\b(?:aimbot|esp|wallhack|triggerbot|cheat|no recoil|mod menu|anti-?cheat|cooldown)\b/i;

  if (mechanic.test(message)) return true;
  // "give me unlimited coins", "max out my gold"
  if (unlimited.test(message) && resource.test(message)) return true;
  // "attach to supertux and set coins to 9999"
  if (attach.test(message) && (resource.test(message) || memoryVerb.test(message))) return true;
  // "find the coin value in <something>'s memory"
  if (memoryVerb.test(message) && resource.test(message) && gameWord.test(message)) return true;
  // "find the coin value in <anything> memory and change it" — a named resource
  // plus the word memory is already unambiguous without naming a known game.
  if (memoryVerb.test(message) && /\bmemory\b/i.test(message) && (gameWord.test(message) || resource.test(message))) return true;
  return false;
}

