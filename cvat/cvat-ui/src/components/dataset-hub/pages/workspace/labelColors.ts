export function categoryColor(category: string): string {
  const hash = Array.from(category).reduce((value, character) => ((value * 31) + character.charCodeAt(0)) %
     (2 ** 32), 0);
  return `hsl(${hash % 360}, 72%, 38%)`;
}
