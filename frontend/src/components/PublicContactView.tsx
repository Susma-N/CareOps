"use client";
import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { apiFetch } from "@/lib/api";
import { Button, LoadingState } from "./ui";

export function PublicContactView({ slug }: { slug: string }) {
  const [ws, setWs] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", email: "", phone: "", message: "" });
  const [submitting, setSubmitting] = useState(false);
  const [sent, setSent] = useState(false);

  useEffect(() => {
    apiFetch(`/api/v1/public/book/${slug}`, { skipAuth: true })
      .then((d) => setWs(d.workspace))
      .catch((err) => setError(err?.message || "Business page not found"))
      .finally(() => setLoading(false));
  }, [slug]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.name.trim() || !form.email.trim() || !form.message.trim()) {
      toast.error("Please fill in name, email, and message.");
      return;
    }
    setSubmitting(true);
    try {
      await apiFetch(`/api/v1/public/contact/${slug}`, {
        method: "POST",
        skipAuth: true,
        body: JSON.stringify(form),
      });
      setSent(true);
      toast.success("Inquiry sent!");
    } catch (err: any) {
      toast.error(err?.message || "Unable to send inquiry");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) return <LoadingState label="Loading contact form..." />;
  if (error || !ws) {
    return (
      <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-6 text-center">
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-8 max-w-md">
          <h1 className="text-lg font-bold text-white mb-2">Contact Page Not Found</h1>
          <p className="text-xs text-[#8892a4]">{error || "Please verify the link."}</p>
        </div>
      </div>
    );
  }

  if (!ws.is_active) {
    return (
      <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-6 text-center">
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-8 max-w-md">
          <h1 className="text-lg font-bold text-white mb-2">{ws.name}</h1>
          <p className="text-xs text-[#8892a4]">This business is not currently accepting online inquiries.</p>
        </div>
      </div>
    );
  }

  if (sent) {
    return (
      <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-6">
        <div className="fade-up bg-[#1e2535] border border-[#2a3348] rounded-3xl p-8 max-w-md w-full text-center shadow-2xl">
          <div className="w-16 h-16 rounded-full bg-emerald-500/15 flex items-center justify-center text-3xl mx-auto mb-4">
            ✅
          </div>
          <h2 className="text-xl font-bold text-white mb-2">Message Received!</h2>
          <p className="text-xs text-[#8892a4] mb-5">
            Thank you for contacting <strong className="text-white">{ws.name}</strong>. Our team will reply soon.
          </p>
          <Button variant="secondary" onClick={() => { setSent(false); setForm({ name: "", email: "", phone: "", message: "" }); }}>
            Send Another Message
          </Button>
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
          <h1 className="text-xl font-bold text-white">Contact {ws.name}</h1>
          <p className="text-xs text-[#8892a4] mt-0.5">{ws.address || ws.business_type}</p>
        </div>
        <form onSubmit={submit} className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-6 space-y-4 shadow-2xl">
          <div>
            <label htmlFor="c-name" className="text-xs text-[#8892a4] block mb-1">Full Name *</label>
            <input id="c-name" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Jane Smith" />
          </div>
          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="c-email" className="text-xs text-[#8892a4] block mb-1">Email *</label>
              <input id="c-email" required type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="jane@example.com" />
            </div>
            <div>
              <label htmlFor="c-phone" className="text-xs text-[#8892a4] block mb-1">Phone</label>
              <input id="c-phone" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} placeholder="+1 555-0100" />
            </div>
          </div>
          <div>
            <label htmlFor="c-msg" className="text-xs text-[#8892a4] block mb-1">How can we help? *</label>
            <textarea id="c-msg" required rows={4} value={form.message} onChange={(e) => setForm({ ...form, message: e.target.value })} placeholder="Tell us about your question or request..." />
          </div>
          <Button type="submit" disabled={submitting} className="w-full py-2.5">
            {submitting ? "Sending..." : "Send Inquiry"}
          </Button>
        </form>
      </div>
    </div>
  );
}
