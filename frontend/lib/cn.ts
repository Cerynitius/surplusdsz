export function cn(...parts: Array<string | false | null | undefined>) {
  return parts.filter(Boolean).join(" ");
}

export const fieldClass =
  "mt-1 w-full rounded-none border border-line bg-surface px-3 py-2 text-sm outline-none focus:border-accent";

export const btnPrimary =
  "inline-flex items-center justify-center rounded-none border border-accent bg-accent px-4 py-2 text-sm text-white hover:bg-accent-hover disabled:opacity-50";

export const btnGhost =
  "inline-flex items-center justify-center rounded-none border border-line bg-surface px-4 py-2 text-sm hover:bg-canvas disabled:opacity-50";

/** A field that sits inline in a row (fieldClass is full width). */
export const inlineField =
  "w-auto shrink-0 rounded-none border border-line bg-surface px-3 py-2 text-sm outline-none focus:border-accent";
