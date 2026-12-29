import { useEffect, useRef } from "react";

// Full-screen safety message. The text is Python's reply, shown exactly. The chat input is closed.
export function EmergencyScreen({
  kind,
  text,
  onStartOver,
}: {
  kind: "emergency" | "crisis";
  text: string;
  onStartOver: () => void;
}) {
  const message = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    message.current?.focus();
  }, []);
  const big =
    "flex min-h-14 items-center justify-center rounded-xl px-6 text-xl font-semibold focus-visible:outline focus-visible:outline-4 focus-visible:outline-offset-2";

  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="safety-message"
      className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-red-50 p-4"
    >
      <div className="w-full max-w-xl rounded-2xl border-4 border-red-700 bg-white p-6 shadow-xl">
        <p
          id="safety-message"
          ref={message}
          tabIndex={-1}
          className="whitespace-pre-line text-xl leading-relaxed text-slate-900 focus:outline-none sm:text-2xl"
        >
          {text}
        </p>
        <div className="mt-6 grid gap-3">
          {kind === "crisis" && (
            <>
              <a href="tel:988" className={`${big} bg-red-700 text-white hover:bg-red-800 focus-visible:outline-red-900`}>
                Call 988
              </a>
              <a href="sms:988" className={`${big} border-2 border-red-700 bg-white text-red-800 hover:bg-red-50 focus-visible:outline-red-900`}>
                Text 988
              </a>
            </>
          )}
          <a
            href="tel:911"
            className={`${big} ${kind === "emergency" ? "bg-red-700 text-white hover:bg-red-800" : "border-2 border-red-700 bg-white text-red-800 hover:bg-red-50"} focus-visible:outline-red-900`}
          >
            Call 911
          </a>
        </div>
        <button
          type="button"
          onClick={onStartOver}
          className="mt-6 w-full min-h-11 rounded-lg text-base text-slate-600 underline hover:text-slate-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-slate-700"
        >
          Start over
        </button>
      </div>
    </div>
  );
}
