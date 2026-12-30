// Shared look for the chat-style layout. Plain styling only: no clinic wording lives here.

const focus = "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-zinc-900";

export const btn = {
  primary: `min-h-11 rounded-full bg-zinc-900 px-5 font-medium text-white hover:bg-zinc-700 disabled:opacity-40 ${focus}`,
  secondary: `min-h-11 rounded-full border border-zinc-300 bg-white px-5 font-medium text-zinc-800 hover:bg-zinc-100 disabled:opacity-40 ${focus}`,
  quiet: `min-h-11 rounded-full px-4 text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 disabled:opacity-40 ${focus}`,
  demo: `min-h-11 rounded-full border border-dashed border-amber-400 bg-amber-50 px-4 text-amber-900 hover:bg-amber-100 disabled:opacity-40 ${focus}`,
  icon: `flex h-10 w-10 items-center justify-center rounded-lg text-zinc-600 hover:bg-zinc-200/70 hover:text-zinc-900 disabled:opacity-40 ${focus}`,
};

export const card = "rounded-2xl border border-zinc-200 bg-white p-4 shadow-sm sm:p-5";
export const input =
  "mt-1 min-h-11 w-full rounded-xl border border-zinc-300 bg-white px-3 text-base text-zinc-900 focus:border-zinc-900 focus:outline focus:outline-2 focus:outline-zinc-900 disabled:bg-zinc-50";
export const label = "block text-sm font-medium text-zinc-700";

export function Logo({ size = 28 }: { size?: number }) {
  return (
    <span
      aria-hidden="true"
      style={{ width: size, height: size }}
      className="flex shrink-0 items-center justify-center rounded-full border border-zinc-200 bg-white text-teal-700"
    >
      <svg viewBox="0 0 24 24" width={size * 0.55} height={size * 0.55} fill="currentColor">
        <path d="M9.5 3h5v6.5H21v5h-6.5V21h-5v-6.5H3v-5h6.5z" />
      </svg>
    </span>
  );
}

export function SendIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 19V5M5 12l7-7 7 7" />
    </svg>
  );
}

export function NewChatIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 20h9" />
      <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" />
    </svg>
  );
}

export function CodeIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M8 6l-6 6 6 6M16 6l6 6-6 6" />
    </svg>
  );
}
