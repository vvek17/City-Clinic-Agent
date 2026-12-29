import { useEffect, useRef, useState } from "react";
import { api, ApiError, type IdentityForm, type Person } from "./api";

const EMPTY: Person = { first_name: "", last_name: "", date_of_birth: "", phone: "" };

// Private form, separate from the chat. Values live only in this component's memory:
// never in the chat log, the URL or browser storage. They are gone once the form closes.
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

  const fill = async () => {
    setFillError(null);
    try {
      setPatient(await api.demoPatient(sample));
    } catch (e) {
      setFillError(e instanceof ApiError ? e.message : "Could not load the demo patient.");
    }
  };

  return (
    <section aria-labelledby="identity-title" className="mb-1 rounded-xl border-2 border-slate-300 bg-slate-50 p-4">
      <h2 id="identity-title" ref={heading} tabIndex={-1} className="text-lg font-semibold text-slate-900 focus:outline-none">
        {form.patient_label}
      </h2>
      <p className="mb-3 text-sm text-slate-600">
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
          <div className="mt-4 border-t border-slate-300 pt-4">
            <h3 id="guardian-title" ref={guardianHeading} tabIndex={-1} className="mb-2 text-lg font-semibold focus:outline-none">
              {form.guardian_label}
            </h3>
            <Fields prefix="guardian" value={guardian} onChange={setGuardian} disabled={busy} />
          </div>
        )}
        {fillError && (
          <p role="alert" className="mt-2 text-red-800">
            {fillError}
          </p>
        )}
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="submit"
            disabled={busy}
            className="min-h-12 rounded-lg bg-teal-700 px-5 text-lg font-medium text-white hover:bg-teal-800 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700"
          >
            Check my details
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={fill}
            className="min-h-12 rounded-lg border border-amber-400 bg-amber-50 px-4 text-amber-900 hover:bg-amber-100 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700"
          >
            Fill demo patient
          </button>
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
  const field = (key: keyof Person, label: string, type: string, hint?: string) => (
    <div>
      <label htmlFor={`${prefix}-${key}`} className="block font-medium text-slate-800">
        {label}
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
        className="mt-1 min-h-12 w-full rounded-lg border border-slate-300 bg-white px-3 text-base focus:border-teal-700 focus:outline focus:outline-2 focus:outline-teal-700"
      />
      {hint && (
        <p id={`${prefix}-${key}-hint`} className="mt-1 text-sm text-slate-500">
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
