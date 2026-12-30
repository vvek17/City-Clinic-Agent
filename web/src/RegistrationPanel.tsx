import { useEffect, useRef, useState } from "react";
import { api, ApiError, type NewPatient, type Person, type RegisterForm } from "./api";
import { btn, card, input, label } from "./ui";

export const EMPTY_FORM: NewPatient = {
  email: "",
  street: "",
  contact_name: "",
  contact_relationship: "",
  contact_phone: "",
  preferred_language: "",
  interpreter_required: false,
  accessibility_needs: "",
  insurance_plan_id: "",
  insurance_id: "",
  primary_body_part: "",
  allergies: "",
  medicines: "",
  medical_history: "",
};

// Offer card after a clean no-match. Python decided that registration is allowed.
export function RegisterOffer({ busy, onAnswer }: { busy: boolean; onAnswer: (a: "yes" | "no") => void }) {
  return (
    <section aria-label="New patient registration" className={card}>
      <p className="text-zinc-700">Nothing is saved until you review and confirm your details.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" disabled={busy} onClick={() => onAnswer("yes")} className={btn.primary}>
          Register as a new patient
        </button>
        <button type="button" disabled={busy} onClick={() => onAnswer("no")} className={btn.secondary}>
          No thanks
        </button>
      </div>
    </section>
  );
}

// New patient form. Values live in the page's memory only: never in the chat, the URL or browser storage.
export function RegistrationForm({
  form,
  value,
  onChange,
  busy,
  onSubmit,
  onCancel,
}: {
  form: RegisterForm;
  value: NewPatient;
  onChange: (v: NewPatient) => void;
  busy: boolean;
  onSubmit: () => void;
  onCancel: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [fillError, setFillError] = useState<string | null>(null);
  useEffect(() => heading.current?.focus(), []);

  const fill = async () => {
    setFillError(null);
    try {
      onChange((await api.demoNewPatient()).form);
    } catch (e) {
      setFillError(e instanceof ApiError ? e.message : "Could not load demo details.");
    }
  };

  const text = (key: keyof NewPatient, name: string, opts: { type?: string; hint?: string; optional?: boolean } = {}) => (
    <div>
      <label htmlFor={`reg-${key}`} className={label}>
        {name}
        {opts.optional && <span className="font-normal text-zinc-500"> (optional)</span>}
      </label>
      <input
        id={`reg-${key}`}
        type={opts.type ?? "text"}
        required={!opts.optional}
        maxLength={200}
        autoComplete="off"
        disabled={busy}
        value={value[key] as string}
        aria-describedby={opts.hint ? `reg-${key}-hint` : undefined}
        onChange={(e) => onChange({ ...value, [key]: e.target.value })}
        className={input}
      />
      {opts.hint && (
        <p id={`reg-${key}-hint`} className="mt-1 text-xs text-zinc-500">
          {opts.hint}
        </p>
      )}
    </div>
  );

  return (
    <section aria-labelledby="register-title" className={card}>
      <h2 id="register-title" ref={heading} tabIndex={-1} className="text-lg font-semibold text-zinc-900 focus:outline-none">
        New patient form
      </h2>
      <p className="mb-4 text-sm text-zinc-600">
        Your name, birth date and phone come from the details you already entered. Nothing here is sent to the AI.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
      >
        <fieldset className="grid gap-3 sm:grid-cols-2">
          <legend className="sr-only">Contact</legend>
          {text("email", "Email", { type: "email", hint: "Demo emails end in @example.com" })}
          {text("street", "Street address", { hint: "Town is added for you: Larkhaven, ZZ 00000" })}
          {text("preferred_language", "Preferred language")}
          <div className="flex items-end pb-2">
            <label className="flex min-h-11 items-center gap-3 text-zinc-800">
              <input
                type="checkbox"
                disabled={busy}
                checked={value.interpreter_required}
                onChange={(e) => onChange({ ...value, interpreter_required: e.target.checked })}
                className="h-5 w-5 accent-zinc-900"
              />
              Interpreter needed
            </label>
          </div>
        </fieldset>

        <fieldset className="mt-5 grid gap-3 sm:grid-cols-3">
          <legend className="mb-2 text-sm font-semibold text-zinc-900">Emergency contact</legend>
          {text("contact_name", "Name")}
          {text("contact_relationship", "Relationship")}
          {text("contact_phone", "Phone", { type: "tel", hint: "Like 202-555-0189" })}
        </fieldset>

        <fieldset className="mt-5 grid gap-3 sm:grid-cols-2">
          <legend className="mb-2 text-sm font-semibold text-zinc-900">Insurance</legend>
          <div>
            <label htmlFor="reg-insurance_plan_id" className={label}>
              Plan
            </label>
            <select
              id="reg-insurance_plan_id"
              required
              disabled={busy}
              value={value.insurance_plan_id}
              onChange={(e) => onChange({ ...value, insurance_plan_id: e.target.value })}
              className={input}
            >
              <option value="">Choose a plan</option>
              {form.plans.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          {text("insurance_id", "Member ID", { hint: "FAKE-, the plan letter, then 8 digits: FAKE-A-12345678" })}
        </fieldset>

        <fieldset className="mt-5 grid gap-3 sm:grid-cols-2">
          <legend className="mb-2 text-sm font-semibold text-zinc-900">Health</legend>
          {text("primary_body_part", "Body part you need help with")}
          {text("accessibility_needs", "Accessibility needs", { optional: true, hint: "Separate with commas" })}
          {text("allergies", "Allergies", { optional: true, hint: "Separate with commas" })}
          {text("medicines", "Medicines", { optional: true, hint: "Separate with commas" })}
          {text("medical_history", "Medical history", { optional: true, hint: "Separate with commas" })}
        </fieldset>

        {fillError && (
          <p role="alert" className="mt-3 text-red-800">
            {fillError}
          </p>
        )}
        <div className="mt-5 flex flex-wrap gap-2">
          <button type="submit" disabled={busy} className={btn.primary}>
            Review details
          </button>
          <button type="button" disabled={busy} onClick={fill} className={btn.demo}>
            Fill demo details
          </button>
          <button type="button" disabled={busy} onClick={onCancel} className={btn.quiet}>
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}

// Review card. Shows what the caller typed, from the page's memory. Python saves only on "yes".
export function RegistrationReview({
  person,
  value,
  form,
  busy,
  onAnswer,
}: {
  person: Person | null;
  value: NewPatient;
  form: RegisterForm | null;
  busy: boolean;
  onAnswer: (a: "yes" | "change" | "no") => void;
}) {
  const plan = form?.plans.find((p) => p.id === value.insurance_plan_id)?.name ?? value.insurance_plan_id;
  const rows: [string, string][] = [
    ["Name", person ? `${person.first_name} ${person.last_name}` : ""],
    ["Birth date", person?.date_of_birth ?? ""],
    ["Phone", person?.phone ?? ""],
    ["Email", value.email],
    ["Address", `${value.street}, Larkhaven, ZZ 00000`],
    ["Language", value.preferred_language + (value.interpreter_required ? ", interpreter needed" : "")],
    ["Emergency contact", `${value.contact_name} (${value.contact_relationship}), ${value.contact_phone}`],
    ["Insurance", `${plan}, ${value.insurance_id}`],
    ["Body part", value.primary_body_part],
    ["Accessibility needs", value.accessibility_needs || "None"],
    ["Allergies", value.allergies || "None"],
    ["Medicines", value.medicines || "None"],
    ["Medical history", value.medical_history || "None"],
  ];
  return (
    <section aria-labelledby="review-title" className={card}>
      <h2 id="review-title" className="text-lg font-semibold text-zinc-900">
        Save this registration
      </h2>
      <dl className="mt-3 divide-y divide-zinc-100 text-sm">
        {rows.map(([k, v]) => (
          <div key={k} className="grid grid-cols-3 gap-2 py-2">
            <dt className="text-zinc-500">{k}</dt>
            <dd className="col-span-2 break-words text-zinc-900">{v}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 text-sm text-zinc-600">Nothing is saved until you confirm.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" disabled={busy} onClick={() => onAnswer("yes")} className={btn.primary}>
          Save registration
        </button>
        <button type="button" disabled={busy} onClick={() => onAnswer("change")} className={btn.secondary}>
          Change details
        </button>
        <button type="button" disabled={busy} onClick={() => onAnswer("no")} className={btn.quiet}>
          Cancel
        </button>
      </div>
    </section>
  );
}
