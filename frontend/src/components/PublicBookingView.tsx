"use client";
import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { apiFetch } from "@/lib/api";
import { Button, LoadingState } from "./ui";

export function PublicBookingView({ slug }: { slug: string }) {
  const [info, setInfo] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [step, setStep] = useState(0);
  const [service, setService] = useState<any>(null);
  const [staffId, setStaffId] = useState("");
  const [date, setDate] = useState(() => {
    const d = new Date(Date.now() + 86400000);
    while (d.getDay() === 0 || d.getDay() === 6) d.setDate(d.getDate() + 1);
    return d.toISOString().slice(0, 10);
  });
  const [slots, setSlots] = useState<string[]>([]);
  const [slotLoading, setSlotLoading] = useState(false);
  const [time, setTime] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [notes, setNotes] = useState("");
  const [confirmation, setConfirmation] = useState<any>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    apiFetch(`/api/v1/public/book/${slug}`, { skipAuth: true })
      .then((d) => setInfo(d))
      .catch((err) => setError(err?.message || "Booking page not found"))
      .finally(() => setLoading(false));
  }, [slug]);

  useEffect(() => {
    if (!service || !date) return;
    setSlotLoading(true);
    setTime("");
    const qs = new URLSearchParams({ service_id: service.id, date });
    if (staffId) qs.set("staff_id", staffId);
    apiFetch(`/api/v1/public/book/${slug}/slots?${qs.toString()}`, { skipAuth: true })
      .then((d) => setSlots(d.available_slots || []))
      .catch(() => setSlots([]))
      .finally(() => setSlotLoading(false));
  }, [slug, service, date, staffId]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!service || !time) return;
    setSubmitting(true);
    try {
      const res = await apiFetch(`/api/v1/public/book/${slug}`, {
        method: "POST",
        skipAuth: true,
        body: JSON.stringify({
          service_id: service.id,
          staff_id: staffId || null,
          date,
          time,
          name: name.trim(),
          email: email.trim(),
          phone: phone.trim(),
          notes,
        }),
      });
      setConfirmation(res);
      toast.success("Booking submitted!");
    } catch (err: any) {
      toast.error(err?.message || "Unable to submit booking");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) return <LoadingState label="Loading booking page..." />;
  if (error || !info) {
    return (
      <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-6 text-center">
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-8 max-w-md">
          <h1 className="text-lg font-bold text-white mb-2">Booking Page Not Found</h1>
          <p className="text-xs text-[#8892a4]">{error || "Please verify the booking link."}</p>
        </div>
      </div>
    );
  }

  if (!info.workspace.is_active || info.workspace.allow_public_booking === false) {
    return (
      <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-6 text-center">
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-8 max-w-md">
          <h1 className="text-lg font-bold text-white mb-2">{info.workspace.name}</h1>
          <p className="text-xs text-[#8892a4]">
            Online booking is currently unavailable for this business. Please check back later or
            contact them directly.
          </p>
        </div>
      </div>
    );
  }

  if (confirmation) {
    return (
      <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-6">
        <div className="fade-up bg-[#1e2535] border border-[#2a3348] rounded-3xl p-8 sm:p-10 max-w-md w-full text-center shadow-2xl">
          <div className="w-16 h-16 rounded-full bg-emerald-500/15 flex items-center justify-center text-3xl mx-auto mb-4">
            ✅
          </div>
          <h2 className="text-2xl font-bold text-white mb-2">Booking Received!</h2>
          <p className="text-xs text-[#8892a4] mb-5">
            Thank you, <strong className="text-white">{name}</strong>. Your reservation request with{" "}
            <strong className="text-white">{info.workspace.name}</strong> has been saved.
          </p>
          <div className="bg-[#161b27] border border-[#2a3348] rounded-xl p-4 text-xs space-y-2 text-left mb-5">
            <div className="flex justify-between"><span className="text-[#8892a4]">Service</span><span className="text-white font-medium">{confirmation.service_name}</span></div>
            <div className="flex justify-between"><span className="text-[#8892a4]">Date</span><span className="text-white">{confirmation.date}</span></div>
            <div className="flex justify-between"><span className="text-[#8892a4]">Time</span><span className="text-white">{confirmation.time}</span></div>
            <div className="flex justify-between"><span className="text-[#8892a4]">Duration</span><span className="text-white">{confirmation.duration_min} min</span></div>
            <div className="flex justify-between"><span className="text-[#8892a4]">Status</span><span className="text-emerald-400 capitalize font-medium">{confirmation.status}</span></div>
          </div>
          <Button variant="secondary" onClick={() => { setConfirmation(null); setStep(0); setTime(""); }}>
            Book Another Appointment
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
          <h1 className="text-xl font-bold text-white">{info.workspace.name}</h1>
          <p className="text-xs text-[#8892a4] mt-0.5">
            {info.workspace.address || info.workspace.business_type}
          </p>
        </div>

        <div className="flex gap-1.5 mb-5">
          {["Service", "Time", "Details"].map((_, i) => (
            <div
              key={i}
              className="flex-1 h-1.5 rounded-full transition-colors"
              style={{ background: i <= step ? "#4f6ef7" : "#2a3348" }}
            />
          ))}
        </div>

        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-6 shadow-2xl">
          {step === 0 && (
            <div className="fade-up space-y-3">
              <h2 className="text-sm font-semibold text-white">Choose a Service</h2>
              {info.services.length === 0 ? (
                <div className="text-xs text-[#8892a4] py-4">No services published yet.</div>
              ) : (
                info.services.map((s: any) => (
                  <button
                    key={s.id}
                    onClick={() => {
                      setService(s);
                      setStep(1);
                    }}
                    className="w-full text-left bg-[#161b27] border border-[#2a3348] hover:border-[#4f6ef7] rounded-xl p-4 transition flex justify-between items-center"
                  >
                    <div>
                      <div className="text-sm font-medium text-white">{s.name}</div>
                      <div className="text-xs text-[#8892a4] mt-0.5">
                        {s.duration_min} min · {s.location}
                      </div>
                    </div>
                    <div className="text-base font-bold text-white">${s.price}</div>
                  </button>
                ))
              )}
            </div>
          )}

          {step === 1 && (
            <div className="fade-up space-y-4">
              <h2 className="text-sm font-semibold text-white">Select Date & Time</h2>
              <div className="grid sm:grid-cols-2 gap-3">
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Date</label>
                  <input type="date" value={date} min={new Date().toISOString().slice(0, 10)} onChange={(e) => setDate(e.target.value)} />
                </div>
                {info.staff?.length > 0 && (
                  <div>
                    <label className="text-xs text-[#8892a4] block mb-1">Preferred Staff</label>
                    <select value={staffId} onChange={(e) => setStaffId(e.target.value)}>
                      <option value="">First available</option>
                      {info.staff.map((st: any) => (
                        <option key={st.id} value={st.id}>{st.name}</option>
                      ))}
                    </select>
                  </div>
                )}
              </div>
              {slotLoading ? (
                <div className="text-xs text-[#8892a4] py-4 text-center">Checking availability...</div>
              ) : slots.length === 0 ? (
                <div className="text-xs text-amber-400 bg-amber-500/10 border border-amber-500/20 rounded-xl p-3 text-center">
                  No open slots on this date. Try another day.
                </div>
              ) : (
                <div className="grid grid-cols-3 sm:grid-cols-4 gap-2">
                  {slots.map((sl) => (
                    <button
                      key={sl}
                      onClick={() => setTime(sl)}
                      className={`py-2.5 rounded-xl text-xs font-medium border transition ${
                        time === sl
                          ? "grad-btn border-[#4f6ef7] text-white"
                          : "bg-[#161b27] border-[#2a3348] text-[#e8ecf4] hover:border-[#4f6ef7]"
                      }`}
                    >
                      {sl}
                    </button>
                  ))}
                </div>
              )}
              <div className="flex gap-2">
                <Button variant="secondary" className="flex-1" onClick={() => setStep(0)}>
                  ← Back
                </Button>
                <Button className="flex-1" disabled={!time} onClick={() => setStep(2)}>
                  Continue →
                </Button>
              </div>
            </div>
          )}

          {step === 2 && (
            <form onSubmit={submit} className="fade-up space-y-3.5">
              <h2 className="text-sm font-semibold text-white">Your Details</h2>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Full Name *</label>
                <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="Jane Smith" />
              </div>
              <div className="grid sm:grid-cols-2 gap-3">
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Email *</label>
                  <input required type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="jane@example.com" />
                </div>
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Phone</label>
                  <input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+1 555-0100" />
                </div>
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Notes</label>
                <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
              </div>
              <div className="flex gap-2">
                <Button type="button" variant="secondary" className="flex-1" onClick={() => setStep(1)}>
                  ← Back
                </Button>
                <Button type="submit" disabled={submitting} className="flex-1">
                  {submitting ? "Booking..." : "Confirm Booking ✓"}
                </Button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
