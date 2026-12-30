import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type ChatState, type Config, type NewPatient, type Person } from "./api";
import { IdentityPanel } from "./IdentityPanel";
import { EmergencyScreen } from "./EmergencyScreen";
import { EMPTY_FORM, RegisterOffer, RegistrationForm, RegistrationReview } from "./RegistrationPanel";
import { btn, card, CodeIcon, Logo, NewChatIcon, SendIcon } from "./ui";

interface Line {
  id: number;
  who: "caller" | "clinic" | "note";
  text: string;
}

const NOT_SURE = "Not sure";
const CHAT_UIS = ["text", "yes_no", "slot_options", "appointment_options", "confirm"];
const BUTTON_UIS = ["yes_no", "slot_options", "appointment_options", "confirm", "register_offer", "register_review"];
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
  // New patient form values. Page memory only; cleared when the registration ends.
  const [regForm, setRegForm] = useState<NewPatient>(EMPTY_FORM);
  // The identity typed into the private form, kept only so the review card can show it.
  const typedIdentity = useRef<Person | null>(null);
  // A ref, not state, so two clicks in the same instant still send only once.
  const inFlight = useRef(false);
  const started = useRef(false);
  const scrollEnd = useRef<HTMLDivElement>(null);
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
    setRegForm(EMPTY_FORM);
    typedIdentity.current = null;
    void run(() => api.start());
  }, [run]);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    api.config().then(setConfig, () => setConfig(null));
    startOver();
  }, [startOver]);

  const ui = state?.ui;

  // Forget private details as soon as no form needs them.
  useEffect(() => {
    if (ui && !ui.startsWith("register_") && ui !== "identity_form") {
      typedIdentity.current = null;
      setRegForm(EMPTY_FORM);
    }
  }, [ui]);

  useEffect(() => {
    // A long form starts at its top; everything else follows the newest message.
    if (!busy && (ui === "identity_form" || ui === "register_form")) {
      actionsRef.current?.scrollIntoView({ block: "start" });
    } else {
      scrollEnd.current?.scrollIntoView({ block: "end" });
    }
  }, [lines, busy, ui]);

  // After each reply, move focus to the next thing the caller can do.
  useEffect(() => {
    if (busy || !state) return;
    if (state.ui === "text") inputRef.current?.focus();
    else if (BUTTON_UIS.includes(state.ui)) {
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
    typedIdentity.current = patient;
    void run(
      () => api.identify(state.session_id, patient, guardian),
      () => add("note", "Private details sent for checking (not shown in the chat)."),
    );
  };

  const registerAnswer = (answer: "yes" | "no" | "change", label: string) => {
    if (!state) return;
    void run(
      () => api.register(state.session_id, answer),
      () => add("caller", label),
    );
  };

  const registerSubmit = () => {
    if (!state) return;
    void run(
      () => api.registerForm(state.session_id, regForm),
      () => add("note", "New patient form sent for checking (not shown in the chat)."),
    );
  };

  const chatOpen = !!ui && CHAT_UIS.includes(ui);
  const fresh = ui === "text" && lines.length <= 1 && !lines.some((l) => l.who === "caller");
  const expired = error !== null && error.includes("start over");
  const safety = ui === "emergency" || ui === "crisis";

  const samples = ui === "text" && config && config.samples.length > 0 && (
    <div
      role="group"
      aria-label="Try this"
      className={fresh ? "mt-4 flex flex-wrap justify-center gap-2" : "mb-2 flex gap-2 overflow-x-auto pb-1"}
    >
      {config.samples.map((s) => (
        <button
          key={s.key}
          type="button"
          disabled={busy}
          onClick={() => trySample(s.key, s.text)}
          className="min-h-10 shrink-0 rounded-full border border-zinc-200 bg-white px-4 text-sm text-zinc-700 hover:bg-zinc-100 disabled:opacity-40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-zinc-900"
        >
          {s.text}
        </button>
      ))}
    </div>
  );

  const composer = (
    <form
      className="flex items-center gap-2 rounded-[28px] border border-zinc-200 bg-white py-2 pl-5 pr-2 shadow-[0_2px_12px_rgba(0,0,0,0.06)] focus-within:border-zinc-400"
      onSubmit={(e) => {
        e.preventDefault();
        send(draft);
      }}
    >
      <label htmlFor="message" className="sr-only">
        Type your message
      </label>
      <input
        id="message"
        ref={inputRef}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        maxLength={1000}
        autoComplete="off"
        placeholder="Message City Clinic"
        className="min-h-10 min-w-0 flex-1 bg-transparent text-base text-zinc-900 placeholder:text-zinc-400 focus:outline-none"
      />
      <button
        type="submit"
        aria-label="Send"
        disabled={busy || !draft.trim()}
        className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-zinc-900 text-white hover:bg-zinc-700 disabled:bg-zinc-200 disabled:text-zinc-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-zinc-900"
      >
        <SendIcon />
      </button>
    </form>
  );

  const errorBox = error && (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-red-900">
      <span className="flex-1">{error}</span>
      {expired && (
        <button type="button" onClick={startOver} className={btn.primary}>
          Start over
        </button>
      )}
    </div>
  );

  return (
    <div className="flex h-[100dvh] bg-white text-zinc-900">
      {/* Sidebar, like a chat app. Desktop only. */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-zinc-200 bg-zinc-50 p-3 md:flex">
        <div className="flex items-center gap-2 px-2 py-2">
          <Logo />
          <span className="font-semibold">City Clinic</span>
        </div>
        <button
          type="button"
          onClick={startOver}
          disabled={busy}
          className="mt-2 flex min-h-10 items-center gap-2 rounded-lg px-3 text-sm font-medium text-zinc-800 hover:bg-zinc-200/70 disabled:opacity-40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-zinc-900"
        >
          <NewChatIcon />
          New chat
        </button>
        <div className="mt-auto space-y-3 px-2 pb-1 text-xs text-zinc-500">
          {config && <p className="rounded-lg bg-amber-100 px-2 py-1.5 font-medium text-amber-900">{config.label}</p>}
          <p>Names, birth dates and phone numbers are checked locally and never sent to the AI.</p>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-1 px-2 sm:px-4">
          <button type="button" onClick={startOver} disabled={busy} aria-label="New chat" className={`${btn.icon} md:hidden`}>
            <NewChatIcon />
          </button>
          <h1 className="px-2 text-lg font-semibold text-zinc-800">City Clinic</h1>
          {config && (
            <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-900 md:hidden">
              {config.mode === "live" ? "Live" : "Demo"}
            </span>
          )}
          {config?.mode === "demo" && (
            <button
              type="button"
              onClick={() => setShowDebug((v) => !v)}
              aria-expanded={showDebug}
              aria-controls="debug-panel"
              className="ml-auto flex min-h-10 items-center gap-2 whitespace-nowrap rounded-lg px-3 text-sm text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-zinc-900"
            >
              <CodeIcon />
              {showDebug ? "Hide debug" : "Debug"}
            </button>
          )}
        </header>
        <p className="shrink-0 bg-red-50 px-4 py-1.5 text-center text-sm text-red-900">
          <strong>Emergency?</strong> Call{" "}
          <a className="font-semibold underline" href="tel:911">
            911
          </a>
          . <strong>In crisis?</strong> Call or text{" "}
          <a className="font-semibold underline" href="tel:988">
            988
          </a>
          .
        </p>

        <div className="flex min-h-0 flex-1">
          <main className="flex min-w-0 flex-1 flex-col">
            {fresh ? (
              // Empty chat: greeting, message box and suggestions in the middle of the page.
              <div className="flex flex-1 flex-col items-center justify-center overflow-y-auto px-4 pb-16">
                <div className="w-full max-w-2xl">
                  <div role="log" aria-live="polite" aria-label="Conversation" className="mb-6 text-center">
                    {lines.map((line) => (
                      <h2 key={line.id} className="text-2xl font-semibold text-zinc-800 sm:text-3xl">
                        <span className="sr-only">Clinic said: </span>
                        {line.text}
                      </h2>
                    ))}
                  </div>
                  {composer}
                  {samples}
                  {error && <div className="mt-4">{errorBox}</div>}
                </div>
              </div>
            ) : (
              <>
                <div className="flex-1 overflow-y-auto">
                  <div className="mx-auto w-full max-w-3xl px-4 py-6">
                    <div role="log" aria-live="polite" aria-label="Conversation" className="space-y-6">
                      {lines.map((line) => (
                        <Message key={line.id} line={line} />
                      ))}
                      {busy && (
                        <div role="status" className="flex items-center gap-3">
                          <Logo />
                          <span className="sr-only">The clinic is replying</span>
                          <span aria-hidden="true" className="flex gap-1">
                            <Dot delay="0ms" />
                            <Dot delay="150ms" />
                            <Dot delay="300ms" />
                          </span>
                        </div>
                      )}
                    </div>

                    <div ref={actionsRef} className="mt-4 space-y-3 md:pl-10">
                      {state && <Actions state={state} busy={busy} send={send} />}
                      {ui === "identity_form" && state?.identity_form && (
                        <IdentityPanel form={state.identity_form} busy={busy} sample={sample} onSubmit={identify} />
                      )}
                      {ui === "register_offer" && (
                        <RegisterOffer
                          busy={busy}
                          onAnswer={(a) => registerAnswer(a, a === "yes" ? "Register as a new patient" : "No thanks")}
                        />
                      )}
                      {ui === "register_form" && state?.register_form && (
                        <RegistrationForm
                          form={state.register_form}
                          value={regForm}
                          onChange={setRegForm}
                          busy={busy}
                          onSubmit={registerSubmit}
                          onCancel={() => registerAnswer("no", "Cancel registration")}
                        />
                      )}
                      {ui === "register_review" && (
                        <RegistrationReview
                          person={typedIdentity.current}
                          value={regForm}
                          form={state?.register_form ?? null}
                          busy={busy}
                          onAnswer={(a) =>
                            registerAnswer(a, { yes: "Save registration", change: "Change details", no: "Cancel registration" }[a])
                          }
                        />
                      )}
                      {errorBox}
                    </div>
                    <div ref={scrollEnd} />
                  </div>
                </div>

                <div className="mx-auto w-full max-w-3xl shrink-0 px-4 pb-3">
                  {chatOpen && samples}
                  {chatOpen && composer}
                  {ui === "ended" && (
                    <div className="flex flex-wrap items-center gap-3 rounded-[28px] border border-zinc-200 bg-zinc-50 py-2 pl-5 pr-2">
                      <p className="flex-1 text-zinc-600">This chat has ended.</p>
                      <button type="button" onClick={startOver} className={btn.primary}>
                        Start over
                      </button>
                    </div>
                  )}
                  {ui && !chatOpen && ui !== "ended" && !safety && (
                    <p className="rounded-[28px] border border-dashed border-zinc-200 py-3 text-center text-sm text-zinc-500">
                      Finish the form above to continue.
                    </p>
                  )}
                  <p className="mt-2 text-center text-xs text-zinc-500">
                    {config ? config.label + ". " : ""}Replies are fixed clinic text chosen by Python.
                  </p>
                </div>
              </>
            )}
          </main>

          {showDebug && config?.mode === "demo" && (
            <aside
              id="debug-panel"
              aria-label="Debug panel"
              className="fixed inset-x-0 bottom-0 z-40 max-h-[45dvh] overflow-auto border-t border-zinc-200 bg-zinc-950 p-4 text-zinc-100 md:static md:max-h-none md:w-80 md:border-l md:border-t-0"
            >
              <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-zinc-400">Debug (demo only)</h2>
              <pre className="whitespace-pre-wrap break-words text-xs leading-relaxed">
                {JSON.stringify(state?.debug ?? null, null, 2)}
              </pre>
            </aside>
          )}
        </div>
      </div>

      {safety && <EmergencyScreen kind={ui} text={lastClinic(lines)} onStartOver={startOver} />}
    </div>
  );
}

function Actions({ state, busy, send }: { state: ChatState; busy: boolean; send: (t: string) => void }) {
  if (state.ui === "yes_no") {
    return (
      <div role="group" aria-label="Answer" className="flex flex-wrap gap-2">
        {["Yes", "No", NOT_SURE].map((label) => (
          <button
            key={label}
            type="button"
            disabled={busy}
            onClick={() => send(label.toLowerCase())}
            className={`${btn.secondary} min-w-24`}
          >
            {label}
          </button>
        ))}
      </div>
    );
  }
  if (state.ui === "slot_options" || state.ui === "appointment_options") {
    return (
      <div
        role="group"
        aria-label={state.ui === "slot_options" ? "Available times" : "Your appointments"}
        className="grid gap-2 sm:grid-cols-2"
      >
        {state.options.map((o) => (
          <button
            key={o.number}
            type="button"
            disabled={busy}
            onClick={() => send(o.send)}
            className="flex min-h-14 items-start gap-3 rounded-2xl border border-zinc-200 bg-white p-3 text-left shadow-sm hover:border-zinc-400 hover:bg-zinc-50 disabled:opacity-40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-zinc-900"
          >
            <span
              aria-hidden="true"
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-zinc-900 text-sm font-semibold text-white"
            >
              {o.number}
            </span>
            <span>
              <span className="sr-only">Option {o.number}: </span>
              <span className="block font-medium">{o.title}</span>
              {o.detail && <span className="block text-sm text-zinc-600">{o.detail}</span>}
            </span>
          </button>
        ))}
      </div>
    );
  }
  if (state.ui === "confirm" && state.proposal) {
    const p = state.proposal;
    return (
      <section aria-labelledby="offer-title" className={card}>
        <h2 id="offer-title" className="text-lg font-semibold text-zinc-900">
          {p.title}
        </h2>
        {p.detail && <p className="mt-1 text-zinc-800">{p.detail}</p>}
        <p className="mt-1 text-sm text-zinc-500">Nothing is saved until you confirm.</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" disabled={busy} onClick={() => send(p.confirm_send)} className={btn.primary}>
            Confirm
          </button>
          <button type="button" disabled={busy} onClick={() => send(p.change_send)} className={btn.secondary}>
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

function Message({ line }: { line: Line }) {
  if (line.who === "note") {
    return <p className="text-center text-xs text-zinc-500">{line.text}</p>;
  }
  if (line.who === "caller") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[80%] whitespace-pre-line rounded-3xl bg-zinc-100 px-4 py-2.5 leading-relaxed text-zinc-900">
          <span className="sr-only">You said: </span>
          {line.text}
        </div>
      </div>
    );
  }
  return (
    <div className="flex items-start gap-3">
      <Logo />
      <div className="min-w-0 flex-1 whitespace-pre-line pt-0.5 leading-7 text-zinc-900">
        <span className="sr-only">Clinic said: </span>
        {line.text}
      </div>
    </div>
  );
}

function Dot({ delay }: { delay: string }) {
  return <span className="h-2 w-2 animate-bounce rounded-full bg-zinc-400" style={{ animationDelay: delay }} />;
}
