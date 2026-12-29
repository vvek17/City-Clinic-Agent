import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type ChatState, type Config, type Person } from "./api";
import { IdentityPanel } from "./IdentityPanel";
import { EmergencyScreen } from "./EmergencyScreen";

interface Line {
  id: number;
  who: "caller" | "clinic" | "note";
  text: string;
}

const NOT_SURE = "Not sure";
let nextId = 1;

export default function App() {
  const [config, setConfig] = useState<Config | null>(null);
  const [state, setState] = useState<ChatState | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [sample, setSample] = useState("default");
  const [showDebug, setShowDebug] = useState(false);
  // A ref, not state, so two clicks in the same instant still send only once.
  const inFlight = useRef(false);
  const started = useRef(false);
  const logEnd = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const actionsRef = useRef<HTMLDivElement>(null);

  const add = (who: Line["who"], text: string) => setLines((all) => [...all, { id: nextId++, who, text }]);

  const run = useCallback(async (work: () => Promise<ChatState>, before?: () => void) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    before?.();
    try {
      const next = await work();
      if (next.reply) add("clinic", next.reply);
      setState(next);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong. Please try again.");
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }, []);

  const startOver = useCallback(() => {
    setLines([]);
    setState(null);
    setDraft("");
    setSample("default");
    void run(() => api.start());
  }, [run]);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    api.config().then(setConfig, () => setConfig(null));
    startOver();
  }, [startOver]);

  useEffect(() => {
    logEnd.current?.scrollIntoView({ block: "end" });
  }, [lines, busy]);

  // After each reply, move focus to the next thing the caller can do.
  useEffect(() => {
    if (busy || !state) return;
    if (state.ui === "text") inputRef.current?.focus();
    else if (["yes_no", "slot_options", "appointment_options", "confirm"].includes(state.ui)) {
      actionsRef.current?.querySelector<HTMLButtonElement>("button:not([disabled])")?.focus();
    }
  }, [state, busy]);

  const send = (text: string) => {
    const clean = text.trim();
    if (!clean || !state) return;
    void run(
      () => api.send(state.session_id, clean),
      () => {
        add("caller", clean);
        setDraft("");
      },
    );
  };

  const trySample = (key: string, text: string) => {
    setSample(key);
    send(text);
  };

  const identify = (patient: Person, guardian?: Person) => {
    if (!state) return;
    void run(
      () => api.identify(state.session_id, patient, guardian),
      () => add("note", "Private details sent for checking (not shown in the chat)."),
    );
  };

  const ui = state?.ui;
  const chatOpen = ui === "text" || ui === "yes_no" || ui === "slot_options" || ui === "appointment_options" || ui === "confirm";
  const expired = error !== null && error.includes("start over");

  return (
    <div className="flex h-[100dvh] flex-col bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-3xl items-center gap-3 px-4 py-2 sm:py-3">
          <div className="flex min-w-0 flex-col sm:flex-row sm:items-center sm:gap-3">
            <h1 className="text-xl font-semibold text-teal-900">City Clinic</h1>
            {config && (
              <span className="w-fit rounded-md bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900 sm:px-3 sm:py-1 sm:text-sm">
                {config.label}
              </span>
            )}
          </div>
          <div className="ml-auto flex gap-2">
            {config?.mode === "demo" && (
              <button
                type="button"
                onClick={() => setShowDebug((v) => !v)}
                aria-expanded={showDebug}
                aria-controls="debug-panel"
                className="min-h-11 whitespace-nowrap rounded-lg border border-slate-300 px-3 text-sm text-slate-700 hover:bg-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700"
              >
                {showDebug ? "Hide debug" : "Debug"}
              </button>
            )}
            <button
              type="button"
              onClick={startOver}
              disabled={busy}
              className="min-h-11 whitespace-nowrap rounded-lg border border-slate-300 px-3 text-sm text-slate-700 hover:bg-slate-100 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700"
            >
              Start over
            </button>
          </div>
        </div>
        <p className="bg-red-50 px-4 py-2 text-center text-sm text-red-900 sm:text-base">
          <strong>Emergency?</strong> Call{" "}
          <a className="font-semibold underline" href="tel:911">911</a>. <strong>In crisis?</strong> Call or text{" "}
          <a className="font-semibold underline" href="tel:988">988</a>.
        </p>
      </header>

      <div className="mx-auto flex w-full max-w-3xl min-h-0 flex-1 flex-col md:flex-row">
        <main className="flex min-h-0 flex-1 flex-col">
          <div role="log" aria-live="polite" aria-label="Conversation" className="flex-1 space-y-3 overflow-y-auto px-4 py-4">
            {lines.map((line) => (
              <Bubble key={line.id} line={line} />
            ))}
            {busy && (
              <div role="status" className="flex items-center gap-2 text-slate-500">
                <span className="sr-only">The clinic is replying</span>
                <span aria-hidden="true" className="flex gap-1 rounded-2xl bg-white px-4 py-3 shadow-sm">
                  <Dot delay="0ms" />
                  <Dot delay="150ms" />
                  <Dot delay="300ms" />
                </span>
              </div>
            )}
            <div ref={logEnd} />
          </div>

          {error && (
            <div role="alert" className="mx-4 mb-2 flex flex-wrap items-center gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-900">
              <span className="flex-1">{error}</span>
              {expired && (
                <button type="button" onClick={startOver} className="min-h-11 rounded-lg bg-red-800 px-4 font-medium text-white">
                  Start over
                </button>
              )}
            </div>
          )}

          <div ref={actionsRef} className="max-h-[70dvh] overflow-y-auto border-t border-slate-200 bg-white px-4 py-3">
            {state && <Actions state={state} busy={busy} send={send} />}

            {ui === "identity_form" && state?.identity_form && (
              <IdentityPanel form={state.identity_form} busy={busy} sample={sample} onSubmit={identify} />
            )}

            {ui === "ended" && (
              <div className="flex flex-wrap items-center gap-3 py-2">
                <p className="flex-1 text-slate-700">This chat has ended.</p>
                <button type="button" onClick={startOver} className="min-h-11 rounded-lg bg-teal-700 px-5 font-medium text-white hover:bg-teal-800">
                  Start over
                </button>
              </div>
            )}

            {chatOpen && ui === "text" && config && config.samples.length > 0 && (
              <div className="mb-3">
                <p id="try-this" className="mb-2 text-sm font-medium text-slate-600">Try this</p>
                <div role="group" aria-labelledby="try-this" className="flex gap-2 overflow-x-auto pb-1">
                  {config.samples.map((s) => (
                    <button
                      key={s.key}
                      type="button"
                      disabled={busy}
                      onClick={() => trySample(s.key, s.text)}
                      className="min-h-11 shrink-0 rounded-full border border-teal-200 bg-teal-50 px-4 text-sm text-teal-900 hover:bg-teal-100 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700"
                    >
                      {s.text}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {chatOpen && (
              <form
                className="flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  send(draft);
                }}
              >
                <label htmlFor="message" className="sr-only">Type your message</label>
                <input
                  id="message"
                  ref={inputRef}
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  maxLength={1000}
                  autoComplete="off"
                  placeholder="Type your message"
                  className="min-h-12 min-w-0 flex-1 rounded-lg border border-slate-300 px-3 text-base focus:border-teal-700 focus:outline focus:outline-2 focus:outline-teal-700"
                />
                <button
                  type="submit"
                  disabled={busy || !draft.trim()}
                  className="min-h-12 rounded-lg bg-teal-700 px-5 font-medium text-white hover:bg-teal-800 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700"
                >
                  Send
                </button>
              </form>
            )}
          </div>
        </main>

        {showDebug && config?.mode === "demo" && (
          <aside id="debug-panel" aria-label="Debug panel" className="max-h-72 overflow-auto border-t border-slate-200 bg-slate-900 p-4 text-slate-100 md:max-h-none md:w-80 md:border-l md:border-t-0">
            <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-300">Debug (demo only)</h2>
            <pre className="whitespace-pre-wrap break-words text-xs leading-relaxed">
              {JSON.stringify(state?.debug ?? null, null, 2)}
            </pre>
          </aside>
        )}
      </div>

      {(ui === "emergency" || ui === "crisis") && state?.reply !== undefined && (
        <EmergencyScreen kind={ui} text={lastClinic(lines)} onStartOver={startOver} />
      )}
    </div>
  );
}

function Actions({ state, busy, send }: { state: ChatState; busy: boolean; send: (t: string) => void }) {
  if (state.ui === "yes_no") {
    return (
      <div role="group" aria-label="Answer" className="mb-3 grid grid-cols-3 gap-2">
        {["Yes", "No", NOT_SURE].map((label) => (
          <button
            key={label}
            type="button"
            disabled={busy}
            onClick={() => send(label.toLowerCase())}
            className="min-h-12 rounded-lg border-2 border-teal-700 bg-white text-lg font-medium text-teal-900 hover:bg-teal-50 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700"
          >
            {label}
          </button>
        ))}
      </div>
    );
  }
  if (state.ui === "slot_options" || state.ui === "appointment_options") {
    return (
      <div role="group" aria-label={state.ui === "slot_options" ? "Available times" : "Your appointments"} className="mb-3 grid gap-2 sm:grid-cols-2">
        {state.options.map((o) => (
          <button
            key={o.number}
            type="button"
            disabled={busy}
            onClick={() => send(o.send)}
            className="flex min-h-14 items-start gap-3 rounded-xl border border-slate-300 bg-white p-3 text-left hover:border-teal-700 hover:bg-teal-50 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700"
          >
            <span aria-hidden="true" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-teal-700 font-semibold text-white">
              {o.number}
            </span>
            <span>
              <span className="sr-only">Option {o.number}: </span>
              <span className="block font-medium">{o.title}</span>
              {o.detail && <span className="block text-slate-600">{o.detail}</span>}
            </span>
          </button>
        ))}
      </div>
    );
  }
  if (state.ui === "confirm" && state.proposal) {
    const p = state.proposal;
    return (
      <section aria-labelledby="offer-title" className="mb-3 rounded-xl border-2 border-teal-700 bg-teal-50 p-4">
        <h2 id="offer-title" className="text-lg font-semibold text-teal-900">{p.title}</h2>
        {p.detail && <p className="mt-1 text-slate-800">{p.detail}</p>}
        <p className="mt-1 text-sm text-slate-600">Nothing is saved until you confirm.</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => send(p.confirm_send)}
            className="min-h-12 rounded-lg bg-teal-700 px-6 text-lg font-medium text-white hover:bg-teal-800 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700"
          >
            Confirm
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => send(p.change_send)}
            className="min-h-12 rounded-lg border border-slate-400 bg-white px-6 text-lg font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700"
          >
            Change
          </button>
        </div>
      </section>
    );
  }
  return null;
}

function lastClinic(lines: Line[]) {
  for (let i = lines.length - 1; i >= 0; i--) if (lines[i].who === "clinic") return lines[i].text;
  return "";
}

function Bubble({ line }: { line: Line }) {
  if (line.who === "note") {
    return <p className="text-center text-sm italic text-slate-500">{line.text}</p>;
  }
  const caller = line.who === "caller";
  return (
    <div className={caller ? "flex justify-end" : "flex justify-start"}>
      <div
        className={
          "max-w-[85%] whitespace-pre-line rounded-2xl px-4 py-3 text-base leading-relaxed shadow-sm " +
          (caller ? "rounded-br-sm bg-teal-700 text-white" : "rounded-bl-sm bg-white text-slate-900")
        }
      >
        <span className="sr-only">{caller ? "You said: " : "Clinic said: "}</span>
        {line.text}
      </div>
    </div>
  );
}

function Dot({ delay }: { delay: string }) {
  return <span className="h-2 w-2 animate-bounce rounded-full bg-slate-400" style={{ animationDelay: delay }} />;
}
