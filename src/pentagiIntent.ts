/** Route direct PentAGI commands before model-driven chat workflows. */
export function wantsPentagiScan(message: string): boolean {
  const text = message.trim();
  if (/^https?:\/\/\S+$/i.test(text)) return true;
  if (/^\/pentagi\s+(?:(?:scan|retry)\s+https?:\/\/|https?:\/\/|status\b|stop\b)/i.test(text)) return true;
  if (/^(?:show\s+)?pentagi\s+scan\s+status[.!]?$|^stop\s+(?:the\s+)?pentagi\s+scan[.!]?$/i.test(text)) return true;
  return /^(?:please\s+)?(?:scan|audit|test|run|launch|start|use)\b/i.test(text)
    && /\bpentagi\b/i.test(text) && /https?:\/\//i.test(text);
}
