"use client";
import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  Button,
  EmptyState,
  LoadingState,
  Modal,
  PaginationControls,
  StatusBadge,
} from "./ui";

export function FormsView() {
  const { workspace } = useAuth();
  const [forms, setForms] = useState<any[]>([]);
  const [submissions, setSubmissions] = useState<any[]>([]);
  const [subPage, setSubPage] = useState(1);
  const [subPagination, setSubPagination] = useState<any>(null);
  const [contacts, setContacts] = useState<any[]>([]);
  const [summary, setSummary] = useState({ completed: 0, pending: 0, overdue: 0 });
  const [loading, setLoading] = useState(true);
  const [showNewForm, setShowNewForm] = useState(false);
  const [showAssign, setShowAssign] = useState(false);
  const [viewingSub, setViewingSub] = useState<any>(null);

  const [newForm, setNewForm] = useState({
    name: "",
    description: "",
    form_type: "intake",
    send_on_booking: true,
    fields: [
      { key: "notes", label: "Additional Notes", type: "textarea", required: false },
    ] as { key: string; label: string; type: string; required: boolean }[],
  });
  const [fieldDraft, setFieldDraft] = useState({ label: "", type: "text", required: false });
  const [assignForm, setAssignForm] = useState({ form_id: "", contact_id: "" });

  const load = useCallback(async () => {
    try {
      const [fRes, sRes, cRes] = await Promise.all([
        apiFetch("/api/v1/forms?page_size=50"),
        apiFetch(`/api/v1/forms/submissions?page=${subPage}&page_size=15`),
        apiFetch("/api/v1/contacts?page_size=100"),
      ]);
      setForms(fRes.forms || []);
      setSubmissions(sRes.submissions || []);
      setSubPagination(sRes.pagination || null);
      setSummary(sRes.summary || { completed: 0, pending: 0, overdue: 0 });
      setContacts(cRes.contacts || []);
      setAssignForm((a) => ({
        form_id: a.form_id || fRes.forms?.[0]?.id || "",
        contact_id: a.contact_id || cRes.contacts?.[0]?.id || "",
      }));
    } catch (err: any) {
      toast.error(err?.message || "Failed to load forms");
    } finally {
      setLoading(false);
    }
  }, [subPage]);

  useEffect(() => {
    load();
  }, [load]);

  const addField = () => {
    if (!fieldDraft.label.trim()) return;
    const key = fieldDraft.label
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_|_$/g, "") || `field_${newForm.fields.length + 1}`;
    if (newForm.fields.some((f) => f.key === key)) {
      toast.error("A field with a similar name already exists");
      return;
    }
    setNewForm({
      ...newForm,
      fields: [...newForm.fields, { key, label: fieldDraft.label.trim(), type: fieldDraft.type, required: fieldDraft.required }],
    });
    setFieldDraft({ label: "", type: "text", required: false });
  };

  const createForm = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/forms", { method: "POST", body: JSON.stringify(newForm) });
      toast.success("Form template created");
      setShowNewForm(false);
      setNewForm({
        name: "",
        description: "",
        form_type: "intake",
        send_on_booking: true,
        fields: [{ key: "notes", label: "Additional Notes", type: "textarea", required: false }],
      });
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const archiveForm = async (f: any) => {
    if (!window.confirm(`Archive "${f.name}"? Historical submissions will be preserved.`)) return;
    try {
      await apiFetch(`/api/v1/forms/${f.id}`, { method: "DELETE" });
      toast.success("Form archived");
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const assignSubmission = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/forms/submissions", {
        method: "POST",
        body: JSON.stringify(assignForm),
      });
      toast.success("Form assigned to customer");
      setShowAssign(false);
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const remind = async (id: string) => {
    try {
      const res = await apiFetch(`/api/v1/forms/submissions/${id}/remind`, { method: "POST" });
      toast.success(`Reminder logged (#${res.reminder_count})`);
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const markComplete = async (id: string) => {
    try {
      await apiFetch(`/api/v1/forms/submissions/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: "completed" }),
      });
      toast.success("Marked completed");
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const copyPublicFormLink = (formId: string) => {
    if (typeof window === "undefined" || !workspace?.slug) return;
    const url = `${window.location.origin}/forms/${workspace.slug}/${formId}`;
    navigator.clipboard?.writeText(url);
    toast.success("Public form link copied!");
  };

  if (loading) return <LoadingState label="Loading forms..." />;

  return (
    <div className="fade-up p-4 sm:p-6 space-y-5">
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-white">Forms</h1>
          <p className="text-xs text-[#8892a4]">Create custom templates, share public links, and track completions.</p>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => setShowAssign(true)}>
            Assign Form
          </Button>
          <Button onClick={() => setShowNewForm(true)}>+ Create Template</Button>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-3.5">
        {[
          ["Completed", summary.completed, "text-emerald-400 bg-emerald-500/5 border-emerald-500/20"],
          ["Pending", summary.pending, "text-amber-400 bg-amber-500/5 border-amber-500/20"],
          ["Overdue", summary.overdue, "text-red-400 bg-red-500/5 border-red-500/20"],
        ].map(([label, val, cls]) => (
          <div key={label as string} className={`rounded-2xl border p-4 text-center ${cls}`}>
            <div className="text-2xl font-bold">{val}</div>
            <div className="text-xs text-[#8892a4] mt-0.5">{label}</div>
          </div>
        ))}
      </div>

      <div>
        <h2 className="text-sm font-semibold text-white mb-2.5">Form Templates ({forms.length})</h2>
        {forms.length === 0 ? (
          <EmptyState
            title="No form templates yet"
            description="Create intake or agreement templates to auto-assign on bookings or share publicly."
            action={<Button onClick={() => setShowNewForm(true)}>+ Create Template</Button>}
          />
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {forms.map((f) => (
              <div key={f.id} className="bg-[#1e2535] border border-[#2a3348] rounded-xl p-4 space-y-2.5">
                <div className="flex justify-between items-start gap-2">
                  <div className="text-sm font-semibold text-white">{f.name}</div>
                  <span className="tag bg-[#4f6ef7]/15 text-[#7c9ef7] capitalize">{f.form_type}</span>
                </div>
                <div className="text-xs text-[#8892a4]">{f.description || "Standard template"}</div>
                <div className="text-[11px] text-[#8892a4] flex justify-between">
                  <span>{f.fields?.length || 0} fields</span>
                  <span>{f.submissions_count} submissions</span>
                </div>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  <Button size="sm" variant="secondary" onClick={() => copyPublicFormLink(f.id)}>
                    Copy Link
                  </Button>
                  <a
                    href={`/forms/${workspace?.slug || ""}/${f.id}`}
                    target="_blank"
                    rel="noreferrer"
                    className="px-2.5 py-1.5 text-xs rounded-lg bg-white/5 text-[#c9d1e0] hover:bg-white/10"
                  >
                    Open ↗
                  </a>
                  <Button size="sm" variant="ghost" onClick={() => archiveForm(f)}>
                    Archive
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div>
        <h2 className="text-sm font-semibold text-white mb-2.5">Submissions</h2>
        {submissions.length === 0 ? (
          <EmptyState
            title="No submissions yet"
            description="Assign a form to a customer or share a public form link."
          />
        ) : (
          <>
            <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl overflow-x-auto">
              <table className="w-full min-w-[640px] border-collapse">
                <thead>
                  <tr className="border-b border-[#2a3348] text-left text-[11px] text-[#8892a4]">
                    <th className="py-3 px-4 font-medium">Customer</th>
                    <th className="py-3 px-4 font-medium">Form</th>
                    <th className="py-3 px-4 font-medium">Due</th>
                    <th className="py-3 px-4 font-medium">Reminders</th>
                    <th className="py-3 px-4 font-medium">Status</th>
                    <th className="py-3 px-4 font-medium">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {submissions.map((s) => (
                    <tr key={s.id} className="border-b border-[#2a3348] last:border-0 hover:bg-white/[0.03]">
                      <td className="py-3 px-4 text-xs font-medium text-white">{s.contact_name}</td>
                      <td className="py-3 px-4 text-xs text-[#c9d1e0]">{s.form_name}</td>
                      <td className="py-3 px-4 text-xs text-[#8892a4]">
                        {s.due_at ? new Date(s.due_at).toLocaleDateString() : "—"}
                      </td>
                      <td className="py-3 px-4 text-xs text-[#8892a4]">{s.reminder_count}</td>
                      <td className="py-3 px-4"><StatusBadge status={s.status} /></td>
                      <td className="py-3 px-4">
                        <div className="flex gap-1.5">
                          <Button size="sm" variant="ghost" onClick={() => setViewingSub(s)}>
                            View
                          </Button>
                          {s.status !== "completed" ? (
                            <>
                              <Button size="sm" variant="secondary" onClick={() => remind(s.id)}>
                                Remind
                              </Button>
                              <Button size="sm" variant="ghost" onClick={() => markComplete(s.id)}>
                                Mark Done
                              </Button>
                            </>
                          ) : (
                            <span className="text-xs text-emerald-400 self-center">✓ Done</span>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <PaginationControls pagination={subPagination} onPage={setSubPage} />
          </>
        )}
      </div>

      {showNewForm && (
        <Modal title="Create Form Template" onClose={() => setShowNewForm(false)} maxWidth="max-w-xl">
          <form onSubmit={createForm} className="space-y-3.5">
            <div className="grid sm:grid-cols-2 gap-3">
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Form Name *</label>
                <input required value={newForm.name} onChange={(e) => setNewForm({ ...newForm, name: e.target.value })} placeholder="Client Intake Form" />
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Type</label>
                <select value={newForm.form_type} onChange={(e) => setNewForm({ ...newForm, form_type: e.target.value })}>
                  <option value="intake">Intake</option>
                  <option value="agreement">Agreement</option>
                  <option value="waiver">Waiver</option>
                  <option value="survey">Survey</option>
                </select>
              </div>
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Description</label>
              <textarea rows={2} value={newForm.description} onChange={(e) => setNewForm({ ...newForm, description: e.target.value })} />
            </div>

            <div className="bg-[#161b27] border border-[#2a3348] rounded-xl p-3 space-y-2">
              <div className="text-xs font-semibold text-white">Custom Fields</div>
              {newForm.fields.map((f, idx) => (
                <div key={f.key} className="flex justify-between items-center text-xs bg-[#1e2535] rounded-lg px-3 py-1.5">
                  <span className="text-[#e8ecf4]">
                    {f.label} <span className="text-[#8892a4]">({f.type}{f.required ? ", required" : ""})</span>
                  </span>
                  <button
                    type="button"
                    onClick={() => setNewForm({ ...newForm, fields: newForm.fields.filter((_, i) => i !== idx) })}
                    className="text-red-400 hover:underline text-[11px]"
                  >
                    Remove
                  </button>
                </div>
              ))}
              <div className="grid sm:grid-cols-4 gap-2 pt-1">
                <input placeholder="Field label" value={fieldDraft.label} onChange={(e) => setFieldDraft({ ...fieldDraft, label: e.target.value })} className="sm:col-span-2" />
                <select value={fieldDraft.type} onChange={(e) => setFieldDraft({ ...fieldDraft, type: e.target.value })}>
                  <option value="text">Text</option>
                  <option value="textarea">Long text</option>
                  <option value="email">Email</option>
                  <option value="number">Number</option>
                  <option value="checkbox">Checkbox</option>
                </select>
                <Button type="button" variant="secondary" size="sm" onClick={addField}>+ Field</Button>
              </div>
              <label className="flex items-center gap-2 text-[11px] text-[#c9d1e0] cursor-pointer">
                <input type="checkbox" checked={fieldDraft.required} onChange={(e) => setFieldDraft({ ...fieldDraft, required: e.target.checked })} className="accent-[#4f6ef7]" />
                Required field
              </label>
            </div>

            <label className="flex items-center gap-2 text-xs text-[#c9d1e0] cursor-pointer">
              <input type="checkbox" checked={newForm.send_on_booking} onChange={(e) => setNewForm({ ...newForm, send_on_booking: e.target.checked })} className="accent-[#4f6ef7]" />
              Automatically assign on new bookings
            </label>
            <Button type="submit" className="w-full">Create Template</Button>
          </form>
        </Modal>
      )}

      {showAssign && (
        <Modal title="Assign Form to Customer" onClose={() => setShowAssign(false)}>
          {forms.length === 0 || contacts.length === 0 ? (
            <div className="text-xs text-[#8892a4]">Create a form template and contact first.</div>
          ) : (
            <form onSubmit={assignSubmission} className="space-y-3.5">
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Form Template</label>
                <select value={assignForm.form_id} onChange={(e) => setAssignForm({ ...assignForm, form_id: e.target.value })}>
                  {forms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
                </select>
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Customer</label>
                <select value={assignForm.contact_id} onChange={(e) => setAssignForm({ ...assignForm, contact_id: e.target.value })}>
                  {contacts.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </div>
              <Button type="submit" className="w-full">Assign Form</Button>
            </form>
          )}
        </Modal>
      )}

      {viewingSub && (
        <Modal title={`${viewingSub.form_name} — ${viewingSub.contact_name}`} onClose={() => setViewingSub(null)}>
          <div className="space-y-2 text-xs">
            <div className="flex justify-between"><span className="text-[#8892a4]">Status</span><StatusBadge status={viewingSub.status} /></div>
            <div className="bg-[#161b27] border border-[#2a3348] rounded-xl p-3 space-y-1.5">
              {Object.keys(viewingSub.data || {}).length === 0 ? (
                <div className="text-[#8892a4]">No response data recorded yet.</div>
              ) : (
                Object.entries(viewingSub.data).map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-4">
                    <span className="text-[#8892a4] capitalize">{k.replace(/_/g, " ")}</span>
                    <span className="text-white text-right">{String(v)}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
