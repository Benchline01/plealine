// Muted, distinguishable stripe colours. A client keeps the same colour everywhere.
const MATTER_COLOURS = ["#2f7a8c", "#8c5a2f", "#5d4f94", "#3f7d3a", "#9a3f5c", "#6b7a2a", "#2f5f8c"];

export function matterColour(key: string | null | undefined): string {
  if (!key) return "#8a948f";
  let h = 0;
  for (let i = 0; i < key.length; i++) h = (h * 31 + key.charCodeAt(i)) >>> 0;
  return MATTER_COLOURS[h % MATTER_COLOURS.length];
}

export function initials(name: string): string {
  const words = name.replace(/\(.*?\)/g, "").trim().split(/\s+/);
  return (words[0]?.[0] || "") + (words.length > 1 ? words[words.length - 1][0] : "");
}

export function cleanName(name: string): string {
  return name.replace(/\s*\(.*?\)\s*/g, "").trim();
}

export const ROLE_LABEL: Record<string, string> = {
  partner: "Partner",
  associate: "Associate",
  clerk: "Clerk",
  hr: "HR",
  admin: "Office admin",
};
