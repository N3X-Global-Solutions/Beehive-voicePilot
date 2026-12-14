/** "Karthik R" → "KR"; "Rajesh V (AOB)" → "RV". Avatars in the topbar, account menu and 090. */
export function initials(name: string): string {
  const words = name
    .replace(/\(.*?\)/g, '')
    .trim()
    .split(/\s+/)
    .filter(Boolean)
  return words
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join('')
}
