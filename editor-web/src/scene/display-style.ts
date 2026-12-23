export const displayStyles = {
  standard: { label: "Standard shading", width: 1.2, faces: true },
  clean: { label: "Shading only", width: 0, faces: true },
  engineering: { label: "Engineering shading", width: 2.4, faces: true },
  wireframe: { label: "Wireframe", width: 1.8, faces: false },
} as const;

export type DisplayStyle = keyof typeof displayStyles;
const key = "sca-display-style";
const listeners = new Set<() => void>();
let current: DisplayStyle = "standard";
try {
  const saved = localStorage.getItem(key);
  if (saved && Object.hasOwn(displayStyles, saved)) current = saved as DisplayStyle;
} catch { /* session only */ }

export const getDisplayStyle = () => current;
export function subscribeDisplayStyle(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
export function setDisplayStyle(style: DisplayStyle) {
  current = style;
  try { localStorage.setItem(key, style); } catch { /* session only */ }
  listeners.forEach(listener => listener());
}
