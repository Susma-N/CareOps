"use client";
import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Button } from "./ui";

const STEPS = [
  "Workspace",
  "Business Hours",
  "Contact Form",
  "Services",
  "Forms",
  "Inventory",
  "Staff",
  "Activate",
];

const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function OnboardingView({ onDone }: { onDone: () => void }) {
  const { workspace, setWorkspace, refresh } = useAuth();
  const [step, setStep] = useState(Math.max(0, (workspace?.onboarding_step || 1) - 1));
  const [saving, setSaving] = useState(false);

  const [name, setName] = useState(workspace?.name || "");
  const [businessType, setBusinessType] = useState(workspace?.business_type || "Wellness & Care");
  const [address, setAddress] = useState(workspace?.address || "");
  const [timezone, setTimezone] = useState(workspace?.timezone || "America/New_York");
  const [contactEmail, setContactEmail] = useState(workspace?.contact_email || "");
  const [phone, setPhone] = useState(workspace?.phone || "");
  const [hours, setHours] = useState(
    workspace?.operating_hours ||
      Object.fromEntries(
        Array.from({ length: 7 }, (_, i) => [
          String(i),
          { enabled: i < 5, open: "09:00", close: "17:00" },
        ])
      )
  );
  const [autoConfirm, setAutoConfirm] = useState(
    Boolean(workspace?.booking_preferences?.auto_confirm)
  );
  const [formFields, setFormFields] = useState<string[]>(
    workspace?.contact_form_fields || ["name", "email", "phone", "message"]
  );

  // Quick-add entities persisted to DB during onboarding
  const [serviceName, setServiceName] = useState("Initial Consultation");
  const [serviceDuration, setServiceDuration] = useState(60);
  const [servicePrice, setServicePrice] = useState(120);
  const [serviceLocation, setServiceLocation] = useState("Office");
  const [services, setServices] = useState<any[]>([]);

  const [formTitle, setFormTitle] = useState("Client Intake Form");
  const [forms, setForms] = useState<any[]>([]);

  const [invName, setInvName] = useState("Starter Supplies");
  const [invQty, setInvQty] = useState(20);
  const [invThreshold, setInvThreshold] = useState(5);
  const [invItems, setInvItems] = useState<any[]>([]);

  const [staffName, setStaffName] = useState("");
  const [staffEmail, setStaffEmail] = useState("");
  const [staffList, setStaffList] = useState<any[]>([]);

  useEffect(() => {
    Promise.all([
      apiFetch("/api/v1/workspace/services").then((d) => setServices(d.services || [])),
      apiFetch("/api/v1/forms").then((d) => setForms(d.forms || [])),
      apiFetch("/api/v1/inventory").then((d) => setInvItems(d.items || [])),
      apiFetch("/api/v1/workspace/staff").then((d) => setStaffList(d.staff || [])),
    ]).catch(() => {});
  }, []);

  const persistProgress = async (nextStepIndex: number, extra: Record<string, any> = {}) => {
    const completed = Array.from(
      new Set([...(workspace?.completed_steps || []), step + 1])
    ).sort((a, b) => a - b);
    const updated = await apiFetch("/api/v1/workspace", {
      method: "PATCH",
      body: JSON.stringify({
        onboarding_step: Math.min(8, nextStepIndex + 1),
        completed_steps: completed,
        ...extra,
      }),
    });
    setWorkspace(updated);
  };

  const handleNext = async () => {
    setSaving(true);
    try {
      if (step === 0) {
        if (!name.trim()) {
          toast.error("Please enter a business name.");
          return;
        }
        await persistProgress(1, {
          name: name.trim(),
          business_type: businessType,
          address,
          timezone,
          contact_email: contactEmail,
          phone,
        });
      } else if (step === 1) {
        await persistProgress(2, {
          operating_hours: hours,
          booking_preferences: {
            ...(workspace?.booking_preferences || {
              slot_interval_min: 30,
              buffer_min: 0,
              allow_public_booking: true,
              currency: "USD",
            }),
            auto_confirm: autoConfirm,
          },
        });
      } else if (step === 2) {
        await persistProgress(3, { contact_form_fields: formFields });
      } else if (step < 7) {
        await persistProgress(step + 1);
      } else {
        const res = await apiFetch("/api/v1/workspace/activate", { method: "POST" });
        setWorkspace(res.workspace);
        await refresh();
        toast.success("Workspace activated and live!");
        onDone();
        return;
      }
      toast.success(`${STEPS[step]} saved`);
      setStep((s) => Math.min(7, s + 1));
    } catch (err: any) {
      toast.error(err?.message || "Failed to save step");
    } finally {
      setSaving(false);
    }
  };

  const addService = async () => {
    if (!serviceName.trim()) return;
    try {
      const s = await apiFetch("/api/v1/workspace/services", {
        method: "POST",
        body: JSON.stringify({
          name: serviceName.trim(),
          duration_min: serviceDuration,
          price: servicePrice,
          location: serviceLocation,
        }),
      });
      setServices((prev) => [...prev, s]);
      setServiceName("");
      toast.success("Service added");
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const addForm = async () => {
    if (!formTitle.trim()) return;
    try {
      const f = await apiFetch("/api/v1/forms", {
        method: "POST",
        body: JSON.stringify({ name: formTitle.trim(), form_type: "intake", send_on_booking: true }),
      });
      setForms((prev) => [f, ...prev]);
      setFormTitle("");
      toast.success("Form template created");
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const addInventory = async () => {
    if (!invName.trim()) return;
    try {
      const it = await apiFetch("/api/v1/inventory", {
        method: "POST",
        body: JSON.stringify({ name: invName.trim(), quantity: invQty, low_threshold: invThreshold, unit: "pcs" }),
      });
      setInvItems((prev) => [...prev, it]);
      setInvName("");
      toast.success("Inventory item added");
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const addStaff = async () => {
    if (!staffName.trim() || !staffEmail.trim()) return;
    try {
      const st = await apiFetch("/api/v1/workspace/staff", {
        method: "POST",
        body: JSON.stringify({ name: staffName.trim(), email: staffEmail.trim(), permissions: ["inbox", "bookings"] }),
      });
      setStaffList((prev) => [...prev, st]);
      setStaffName("");
      setStaffEmail("");
      toast.success("Staff member added");
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  return (
    <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-4 sm:p-6">
      <div className="w-full max-w-xl">
        <div className="flex items-center justify-between mb-6">
          <div className="flex items-center gap-2.5">
            <div className="grad-btn w-8 h-8 rounded-lg flex items-center justify-center text-white font-bold">
              C
            </div>
            <span className="font-bold text-white">CareOps Setup</span>
          </div>
          <Button variant="ghost" size="sm" onClick={onDone}>
            Skip to Dashboard →
          </Button>
        </div>

        <div className="flex gap-1 mb-2">
          {STEPS.map((_, i) => (
            <div
              key={i}
              className="flex-1 h-1.5 rounded-full transition-colors"
              style={{ background: i <= step ? "#4f6ef7" : "#2a3348" }}
            />
          ))}
        </div>
        <div className="flex justify-between text-xs mb-5">
          <span className="text-[#8892a4]">
            Step {step + 1} of {STEPS.length}:{" "}
            <strong className="text-white">{STEPS[step]}</strong>
          </span>
          <span className="text-[#8892a4]">{Math.round(((step + 1) / STEPS.length) * 100)}%</span>
        </div>

        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-6 mb-4 shadow-2xl">
          {step === 0 && (
            <div className="fade-up space-y-4">
              <div>
                <h2 className="text-lg font-semibold text-white">Business Profile</h2>
                <p className="text-xs text-[#8892a4]">Progress saves automatically so you can resume anytime.</p>
              </div>
              <div className="grid sm:grid-cols-2 gap-3">
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Business Name *</label>
                  <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Wellness Studio" />
                </div>
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Business Type</label>
                  <input value={businessType} onChange={(e) => setBusinessType(e.target.value)} />
                </div>
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Address</label>
                <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="123 Main St, City" />
              </div>
              <div className="grid sm:grid-cols-3 gap-3">
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Timezone</label>
                  <select value={timezone} onChange={(e) => setTimezone(e.target.value)}>
                    <option value="America/New_York">Eastern (ET)</option>
                    <option value="America/Los_Angeles">Pacific (PT)</option>
                    <option value="Asia/Kolkata">India (IST)</option>
                    <option value="Europe/London">London (GMT)</option>
                    <option value="UTC">UTC</option>
                  </select>
                </div>
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Contact Email</label>
                  <input type="email" value={contactEmail} onChange={(e) => setContactEmail(e.target.value)} />
                </div>
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Phone</label>
                  <input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+1 555-0100" />
                </div>
              </div>
            </div>
          )}

          {step === 1 && (
            <div className="fade-up space-y-4">
              <div>
                <h2 className="text-lg font-semibold text-white">Operating Hours & Booking Preferences</h2>
                <p className="text-xs text-[#8892a4]">Used to calculate real available appointment slots.</p>
              </div>
              <div className="space-y-2">
                {DAY_NAMES.map((day, idx) => {
                  const cfg = hours[String(idx)] || { enabled: false, open: "09:00", close: "17:00" };
                  return (
                    <div key={day} className="flex items-center gap-3 bg-[#161b27] border border-[#2a3348] rounded-xl px-3 py-2">
                      <label className="flex items-center gap-2 w-20 text-xs text-white cursor-pointer">
                        <input
                          type="checkbox"
                          checked={cfg.enabled}
                          onChange={(e) =>
                            setHours({ ...hours, [String(idx)]: { ...cfg, enabled: e.target.checked } })
                          }
                          className="accent-[#4f6ef7]"
                        />
                        {day}
                      </label>
                      <input
                        type="time"
                        disabled={!cfg.enabled}
                        value={cfg.open}
                        onChange={(e) =>
                          setHours({ ...hours, [String(idx)]: { ...cfg, open: e.target.value } })
                        }
                        className="py-1.5 text-xs disabled:opacity-40"
                      />
                      <span className="text-xs text-[#8892a4]">to</span>
                      <input
                        type="time"
                        disabled={!cfg.enabled}
                        value={cfg.close}
                        onChange={(e) =>
                          setHours({ ...hours, [String(idx)]: { ...cfg, close: e.target.value } })
                        }
                        className="py-1.5 text-xs disabled:opacity-40"
                      />
                    </div>
                  );
                })}
              </div>
              <label className="flex items-center gap-2 text-xs text-[#c9d1e0] cursor-pointer pt-1">
                <input
                  type="checkbox"
                  checked={autoConfirm}
                  onChange={(e) => setAutoConfirm(e.target.checked)}
                  className="accent-[#4f6ef7]"
                />
                Automatically confirm new bookings
              </label>
            </div>
          )}

          {step === 2 && (
            <div className="fade-up space-y-4">
              <div>
                <h2 className="text-lg font-semibold text-white">Public Contact Form</h2>
                <p className="text-xs text-[#8892a4]">Choose which fields appear on your lead capture form.</p>
              </div>
              <div className="space-y-2">
                {["name", "email", "phone", "message"].map((f) => {
                  const locked = f === "name" || f === "email";
                  const checked = formFields.includes(f);
                  return (
                    <label
                      key={f}
                      className="flex items-center justify-between bg-[#161b27] border border-[#2a3348] rounded-xl px-4 py-3 cursor-pointer"
                    >
                      <div className="flex items-center gap-3">
                        <input
                          type="checkbox"
                          disabled={locked}
                          checked={checked}
                          onChange={(e) =>
                            setFormFields(
                              e.target.checked
                                ? [...formFields, f]
                                : formFields.filter((x) => x !== f)
                            )
                          }
                          className="accent-[#4f6ef7]"
                        />
                        <span className="text-sm text-white capitalize">{f}</span>
                      </div>
                      {locked && <span className="tag bg-[#4f6ef7]/15 text-[#7c9ef7]">Required</span>}
                    </label>
                  );
                })}
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="fade-up space-y-4">
              <div>
                <h2 className="text-lg font-semibold text-white">Services & Booking Types</h2>
                <p className="text-xs text-[#8892a4]">Customers can book these directly on your public page.</p>
              </div>
              <div className="grid sm:grid-cols-2 gap-2.5">
                <input placeholder="Service name" value={serviceName} onChange={(e) => setServiceName(e.target.value)} />
                <input placeholder="Location" value={serviceLocation} onChange={(e) => setServiceLocation(e.target.value)} />
                <input type="number" min={15} placeholder="Minutes" value={serviceDuration} onChange={(e) => setServiceDuration(Number(e.target.value))} />
                <input type="number" min={0} placeholder="Price" value={servicePrice} onChange={(e) => setServicePrice(Number(e.target.value))} />
              </div>
              <Button variant="secondary" size="sm" onClick={addService}>+ Add Service</Button>
              <div className="space-y-2 pt-2">
                {services.map((s) => (
                  <div key={s.id} className="flex justify-between items-center bg-[#161b27] border border-[#2a3348] rounded-xl px-4 py-2.5 text-xs">
                    <div>
                      <div className="text-white font-medium">{s.name}</div>
                      <div className="text-[#8892a4]">{s.duration_min} min · {s.location}</div>
                    </div>
                    <span className="text-white font-semibold">${s.price}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {step === 4 && (
            <div className="fade-up space-y-4">
              <div>
                <h2 className="text-lg font-semibold text-white">Post-Booking Forms</h2>
                <p className="text-xs text-[#8892a4]">Automatically assigned when new bookings are created.</p>
              </div>
              <div className="flex gap-2">
                <input placeholder="Form title (e.g. Health Intake)" value={formTitle} onChange={(e) => setFormTitle(e.target.value)} />
                <Button variant="secondary" size="sm" onClick={addForm} className="shrink-0">+ Add</Button>
              </div>
              <div className="space-y-2">
                {forms.map((f) => (
                  <div key={f.id} className="flex justify-between items-center bg-[#161b27] border border-[#2a3348] rounded-xl px-4 py-2.5 text-xs">
                    <span className="text-white font-medium">{f.name}</span>
                    <span className="tag bg-[#4f6ef7]/15 text-[#7c9ef7]">{f.form_type}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {step === 5 && (
            <div className="fade-up space-y-4">
              <div>
                <h2 className="text-lg font-semibold text-white">Inventory Items</h2>
                <p className="text-xs text-[#8892a4]">Track quantities and receive automatic low-stock alerts.</p>
              </div>
              <div className="grid sm:grid-cols-3 gap-2">
                <input placeholder="Item name" value={invName} onChange={(e) => setInvName(e.target.value)} />
                <input type="number" min={0} placeholder="Qty" value={invQty} onChange={(e) => setInvQty(Number(e.target.value))} />
                <input type="number" min={0} placeholder="Threshold" value={invThreshold} onChange={(e) => setInvThreshold(Number(e.target.value))} />
              </div>
              <Button variant="secondary" size="sm" onClick={addInventory}>+ Add Item</Button>
              <div className="space-y-2">
                {invItems.map((it) => (
                  <div key={it.id} className="flex justify-between items-center bg-[#161b27] border border-[#2a3348] rounded-xl px-4 py-2.5 text-xs">
                    <span className="text-white">{it.name}</span>
                    <span className="text-[#8892a4]">{it.quantity} {it.unit} (alert ≤ {it.low_threshold})</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {step === 6 && (
            <div className="fade-up space-y-4">
              <div>
                <h2 className="text-lg font-semibold text-white">Team Members</h2>
                <p className="text-xs text-[#8892a4]">Add staff members so bookings can be assigned.</p>
              </div>
              <div className="grid sm:grid-cols-2 gap-2">
                <input placeholder="Staff name" value={staffName} onChange={(e) => setStaffName(e.target.value)} />
                <input type="email" placeholder="staff@business.com" value={staffEmail} onChange={(e) => setStaffEmail(e.target.value)} />
              </div>
              <Button variant="secondary" size="sm" onClick={addStaff}>+ Add Staff</Button>
              <div className="space-y-2">
                {staffList.map((st) => (
                  <div key={st.id} className="flex justify-between items-center bg-[#161b27] border border-[#2a3348] rounded-xl px-4 py-2.5 text-xs">
                    <div>
                      <div className="text-white font-medium">{st.name}</div>
                      <div className="text-[#8892a4]">{st.email}</div>
                    </div>
                    <span className="tag bg-[#2a3348] text-[#c9d1e0]">{st.title}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {step === 7 && (
            <div className="fade-up space-y-4">
              <div>
                <h2 className="text-lg font-semibold text-white">Activate Workspace</h2>
                <p className="text-xs text-[#8892a4]">Review your setup summary before going live.</p>
              </div>
              {[
                ["Workspace", name || workspace?.name],
                ["Services configured", `${services.length}`],
                ["Forms created", `${forms.length}`],
                ["Inventory tracked", `${invItems.length} items`],
                ["Staff members", `${staffList.length}`],
                ["Public Booking Slug", `/book/${workspace?.slug || ""}`],
              ].map(([k, v]) => (
                <div key={k} className="flex justify-between items-center bg-[#161b27] border border-[#2a3348] rounded-xl px-4 py-2.5 text-xs">
                  <span className="text-[#8892a4]">{k}</span>
                  <span className="text-white font-medium">{v}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="flex gap-3">
          {step > 0 && (
            <Button variant="secondary" onClick={() => setStep((s) => s - 1)} className="flex-1">
              ← Back
            </Button>
          )}
          <Button onClick={handleNext} disabled={saving} className="flex-1">
            {saving
              ? "Saving..."
              : step === 7
              ? "🚀 Activate Workspace"
              : `Save & Continue → ${STEPS[step + 1]}`}
          </Button>
        </div>
      </div>
    </div>
  );
}
