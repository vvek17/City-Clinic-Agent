import { useEffect, useRef, useState } from "react";
import { api, ApiError, type IdentityForm, type Person } from "./api";
import { btn, card, input, label } from "./ui";

const EMPTY: Person = { first_name: "", last_name: "", date_of_birth: "", phone: "" };

// Private form, separate from the chat. Values live only in the page's memory:
// never in the chat log, the URL or browser storage.
export function IdentityPanel({
  form,
  busy,
  sample,
  onSubmit,
}: {
  form: IdentityForm;
  busy: boolean;
  sample: string;
  onSubmit: (patient: Person, guardian?: Person) => void;
}) {
  const [patient, setPatient] = useState<Person>(EMPTY);
  const [guardian, setGuardian] = useState<Person>(EMPTY);
  const [fillError, setFillError] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const guardianHeading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    heading.current?.focus();
  }, []);
  useEffect(() => {
    if (form.guardian) guardianHeading.current?.focus();
  }, [form.guardian]);

  const fill = async (load: () => Promise<Person>) => {
    setFillError(null);
    try {
      setPatient(await load());
    } catch (e) {
      setFillError(e instanceof ApiError ? e.message : "Could not load the demo patient.");
    }
  };

  return (
    <section aria-labelledby="identity-title" className={card}>
      <h2 id="identity-title" ref={heading} tabIndex={-1} className="text-lg font-semibold text-zinc-900 focus:outline-none">
        {form.patient_label}
      </h2>
      <p className="mb-4 text-sm text-zinc-600">
        Checked against the clinic's records only. These details are not added to the chat and are not sent to the AI.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit(patient, form.guardian ? guardian : undefined);
        }}
      >
        <Fields prefix="patient" value={patient} onChange={setPatient} disabled={busy} />
        {form.guardian && (
          <div className="mt-5 border-t border-zinc-200 pt-4">
            <h3 id="guardian-title" ref={guardianHeading} tabIndex={-1} className="mb-2 font-semibold text-zinc-900 focus:outline-none">
              {form.guardian_label}
            </h3>
            <Fields prefix="guardian" value={guardian} onChange={setGuardian} disabled={busy} />
          </div>
        )}
        {fillError && (
          <p role="alert" className="mt-3 text-red-800">
            {fillError}
          </p>
        )}
        <div className="mt-5 flex flex-wrap gap-2">
          <button type="submit" disabled={busy} className={btn.primary}>
            Check my details
          </button>
          <button type="button" disabled={busy} onClick={() => fill(() => api.demoPatient(sample))} className={btn.demo}>
            Fill demo patient
          </button>
          {!form.guardian && (
            <button
              type="button"
              disabled={busy}
              onClick={() => fill(async () => (await api.demoNewPatient()).identity)}
              className={btn.demo}
            >
              Fill new patient (not on file)
            </button>
          )}
        </div>
      </form>
    </section>
  );
}

function Fields({
  prefix,
  value,
  onChange,
  disabled,
}: {
  prefix: string;
  value: Person;
  onChange: (p: Person) => void;
  disabled: boolean;
}) {
  const field = (key: keyof Person, name: string, type: string, hint?: string) => (
    <div>
      <label htmlFor={`${prefix}-${key}`} className={label}>
        {name}
      </label>
      <input
        id={`${prefix}-${key}`}
        type={type}
        required
        value={value[key]}
        disabled={disabled}
        autoComplete="off"
        aria-describedby={hint ? `${prefix}-${key}-hint` : undefined}
        onChange={(e) => onChange({ ...value, [key]: e.target.value })}
        className={input}
      />
      {hint && (
        <p id={`${prefix}-${key}-hint`} className="mt-1 text-xs text-zinc-500">
          {hint}
        </p>
      )}
    </div>
  );
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {field("first_name", "First name", "text")}
      {field("last_name", "Last name", "text")}
      {field("date_of_birth", "Birth date", "date")}
      {field("phone", "Phone", "tel", "Demo numbers look like 202-555-0108")}
    </div>
  );
}
