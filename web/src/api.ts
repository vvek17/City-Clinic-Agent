// Thin client for the Python API. The page shows what Python returns and decides nothing.

export type Ui =
  | "text"
  | "yes_no"
  | "slot_options"
  | "appointment_options"
  | "confirm"
  | "identity_form"
  | "register_offer"
  | "register_form"
  | "register_review"
  | "emergency"
  | "crisis"
  | "ended";

export interface Option {
  number: number;
  send: string;
  kind: string;
  title: string;
  detail?: string;
}

export interface Proposal {
  kind: string;
  intent: string | null;
  title: string;
  detail: string | null;
  confirm_send: string;
  change_send: string;
}

export interface IdentityForm {
  guardian: boolean;
  patient_label: string;
  guardian_label: string;
}

export interface Plan {
  id: string;
  name: string;
}

export interface RegisterForm {
  label: string;
  guardian: boolean;
  plans: Plan[];
}

// The new patient form. Name, birth date and phone are not here: they went to the identity form.
export interface NewPatient {
  email: string;
  street: string;
  contact_name: string;
  contact_relationship: string;
  contact_phone: string;
  preferred_language: string;
  interpreter_required: boolean;
  accessibility_needs: string;
  insurance_plan_id: string;
  insurance_id: string;
  primary_body_part: string;
  allergies: string;
  medicines: string;
  medical_history: string;
}

export interface ChatState {
  session_id: string;
  reply: string | null;
  ui: Ui;
  options: Option[];
  proposal: Proposal | null;
  emergency: boolean;
  identity_form: IdentityForm | null;
  register_form: RegisterForm | null;
  debug: Record<string, unknown> | null;
}

export interface Sample {
  key: string;
  text: string;
}

export interface Config {
  mode: string;
  label: string;
  samples: Sample[];
}

export interface Person {
  first_name: string;
  last_name: string;
  date_of_birth: string;
  phone: string;
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Can't reach the clinic server. Check that it is running, then try again.", 0);
  }
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    // fall through to the generic message
  }
  if (!response.ok) {
    const message =
      data && typeof data === "object" && "error" in data && typeof data.error === "string"
        ? data.error
        : "Something went wrong. Please try again.";
    throw new ApiError(message, response.status);
  }
  return data as T;
}

export const api = {
  config: () => call<Config>("/api/config"),
  start: () => call<ChatState>("/api/sessions", {}),
  send: (id: string, text: string) =>
    call<ChatState>(`/api/sessions/${encodeURIComponent(id)}/messages`, { text }),
  identify: (id: string, patient: Person, guardian?: Person) =>
    call<ChatState>(`/api/sessions/${encodeURIComponent(id)}/identity`, guardian ? { patient, guardian } : { patient }),
  register: (id: string, answer: "yes" | "no" | "change") =>
    call<ChatState>(`/api/sessions/${encodeURIComponent(id)}/registration`, { answer }),
  registerForm: (id: string, form: NewPatient) =>
    call<ChatState>(`/api/sessions/${encodeURIComponent(id)}/registration/form`, form),
  demoPatient: (sample: string) => call<Person>(`/api/demo/patient?sample=${encodeURIComponent(sample)}`),
  demoNewPatient: () => call<{ identity: Person; form: NewPatient }>("/api/demo/new-patient"),
};
