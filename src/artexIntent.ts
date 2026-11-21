/** Explicit engine choice; ordinary questions and bare URLs keep their existing routes. */
export function wantsArtex(message: string): boolean {
  const text = message.trim();
  return /^\/artex(?:\s|$)/i.test(text)
    || /^(?:please\s+)?(?:scan|audit|test)\s+https?:\/\/\S+\s+(?:with|using)\s+artex[.!]?$/i.test(text);
}
