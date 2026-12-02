// Markdown treats "\." "\_" etc. as escapes, which silently eats backslashes in
// Windows paths ("E:\PROJECTS\A.C.E\.data" -> "E:\PROJECTS\A.C.E.data").
// Double every backslash outside code spans/blocks (which already render verbatim).

export function protectBackslashes(md: string): string {
  const parts = md.split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/g)
  return parts.map((p, i) => (i % 2 === 1 ? p : p.replace(/\\/g, '\\\\'))).join('')
}
