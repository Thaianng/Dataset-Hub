/**
 * Job ids as people type them: "1493", "#1493", "1493, 1443 1442" or the start of an id ("14").
 * Every number keeps the jobs whose id starts with it; no number keeps every job.
 */
export function jobSearchTerms(text: string): string[] {
  return text.match(/\d+/g) ?? [];
}

export function matchesJobSearch(id: number, terms: string[]): boolean {
  return terms.length === 0 || terms.some((term) => String(id).startsWith(term));
}

export function byJobId(left: { id: number }, right: { id: number }): number {
  return left.id - right.id;
}
