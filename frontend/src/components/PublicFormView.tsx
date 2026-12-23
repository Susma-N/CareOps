"use client";
import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { apiFetch } from "@/lib/api";
import { Button, LoadingState } from "./ui";

export function PublicFormView({ slug, formId }: { slug: string; formId: string }) {
  const [meta, setMeta] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [contact, setContact] = useState({ name: "", email: "", phone: "" });
  const [answers, setAnswers] = useState<Record<string, any>>({});
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    apiFetch(`/api/v1/public/forms/${slug}/${formId}`, { skipAuth: true })
      .then((d) => setMeta(d))
      .catch((err) => setError(err?.message || "Form not available"))
      .finally(() => setLoading(false));
  }, [slug, formId]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      await apiFetch(`/api/v1/public/forms/${slug}/${formId}/submit`, {
        method: "POST",
        skipAuth: true,
        body: JSON.stringify({ ...contact, data: answers }),
      });
      setSubmitted(true);
      toast.success("Form submitted!");
    } catch (err: any) {
      toast.error(err?.message || "Unable to submit form");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) return <LoadingState label="Loading form..." />;
  if (error || !meta) {
    return (
      <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-6 text-center">
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-8 max-w-md">
          <h1 className="text-lg font-bold text-white mb-2">Form Unavailable</h1>
          <p className="text-xs text-[#8892a4]">{error || "This form is no longer active."}</p>
        </div>
      </div>
    );
  }

  if (submitted) {
    return (
      <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-6">
        <div className="fade-up bg-[#1e2535] border border-[#2a3348] rounded-3xl p-8 max-w-md w-full text-center shadow-2xl">
          <div className="w-16 h-16 rounded-full bg-emerald-500/15 flex items-center justify-center text-3xl mx-auto mb-4">
            ✅
          </div>
          <h2 className="text-xl font-bold text-white mb-2">Thank You!</h2>
          <p className="text-xs text-[#8892a4]">
            Your submission for <strong className="text-white">{meta.form.name}</strong> has been saved for{" "}
            <strong className="text-white">{meta.workspace.name}</strong>.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-4 sm:p-6">
      <div className="w-full max-w-lg">
        <div className="text-center mb-6">
          <div className="grad-btn w-11 h-11 rounded-2xl flex items-center justify-center text-white font-bold text-xl mx-auto mb-2.5">
            C
          </div>
          <h1 className="text-xl font-bold text-white">{meta.form.name}</h1>
          <p className="text-xs text-[#8892a4] mt-0.5">
            {meta.workspace.name} · {meta.form.description || meta.form.form_type}
          </p>
        </div>
        <form onSubmit={submit} className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-6 space-y-4 shadow-2xl">
          <div className="grid sm:grid-cols-2 gap-3 pb-3 border-b border-[#2a3348]">
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Full Name *</label>
              <input required value={contact.name} onChange={(e) => setContact({ ...contact, name: e.target.value })} />
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Email *</label>
              <input required type="email" value={contact.email} onChange={(e) => setContact({ ...contact, email: e.target.value })} />
            </div>
            <div className="sm:col-span-2">
              <label className="text-xs text-[#8892a4] block mb-1">Phone</label>
              <input value={contact.phone} onChange={(e) => setContact({ ...contact, phone: e.target.value })} />
            </div>
          </div>

          {(meta.form.fields || []).map((f: any) => {
            const val = answers[f.key] ?? (f.type === "checkbox" ? false : "");
            return (
              <div key={f.key}>
                {f.type === "checkbox" ? (
                  <label className="flex items-center gap-2.5 text-xs text-[#e8ecf4] cursor-pointer">
                    <input
                      type="checkbox"
                      required={Boolean(f.required)}
                      checked={Boolean(val)}
                      onChange={(e) => setAnswers({ ...answers, [f.key]: e.target.checked })}
                      className="accent-[#4f6ef7]"
                    />
                    {f.label} {f.required && "*"}
                  </label>
                ) : f.type === "textarea" ? (
                  <>
                    <label className="text-xs text-[#8892a4] block mb-1">{f.label} {f.required && "*"}</label>
                    <textarea
                      required={Boolean(f.required)}
                      rows={3}
                      value={val}
                      onChange={(e) => setAnswers({ ...answers, [f.key]: e.target.value })}
                    />
                  </>
                ) : f.type === "select" ? (
                  <>
                    <label className="text-xs text-[#8892a4] block mb-1">{f.label} {f.required && "*"}</label>
                    <select
                      required={Boolean(f.required)}
                      value={val}
                      onChange={(e) => setAnswers({ ...answers, [f.key]: e.target.value })}
                    >
                      <option value="">Select...</option>
                      {(f.options || []).map((o: string) => (
                        <option key={o} value={o}>{o}</option>
                      ))}
                    </select>
                  </>
                ) : (
                  <>
                    <label className="text-xs text-[#8892a4] block mb-1">{f.label} {f.required && "*"}</label>
                    <input
                      type={f.type === "number" ? "number" : f.type === "email" ? "email" : "text"}
                      required={Boolean(f.required)}
                      value={val}
                      onChange={(e) => setAnswers({ ...answers, [f.key]: e.target.value })}
                    />
                  </>
                )}
              </div>
            );
          })}

          <Button type="submit" disabled={submitting} className="w-full py-2.5">
            {submitting ? "Submitting..." : "Submit Form"}
          </Button>
        </form>
      </div>
    </div>
  );
}
