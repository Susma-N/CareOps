"use client";
import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiFetch } from "@/lib/api";
import {
  Avatar,
  Button,
  EmptyState,
  LoadingState,
  Modal,
  PaginationControls,
  StatusBadge,
  formatRelativeTime,
} from "./ui";

export function ContactsView() {
  const [contacts, setContacts] = useState<any[]>([]);
  const [page, setPage] = useState(1);
  const [pagination, setPagination] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [detail, setDetail] = useState<any>(null);
  const [form, setForm] = useState({ name: "", email: "", phone: "", tags: "", notes: "" });

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams({ page: String(page), page_size: "12" });
      if (search.trim()) qs.set("search", search.trim());
      const res = await apiFetch(`/api/v1/contacts?${qs.toString()}`);
      setContacts(res.contacts || []);
      setPagination(res.pagination || null);
    } catch (err: any) {
      toast.error(err?.message || "Failed to load contacts");
    } finally {
      setLoading(false);
    }
  }, [search, page]);

  useEffect(() => {
    load();
  }, [load]);

  const addContact = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/contacts", {
        method: "POST",
        body: JSON.stringify({
          name: form.name.trim(),
          email: form.email.trim(),
          phone: form.phone.trim(),
          tags: form.tags
            .split(",")
            .map((t) => t.trim())
            .filter(Boolean),
          notes: form.notes,
        }),
      });
      toast.success("Contact created!");
      setShowAdd(false);
      setForm({ name: "", email: "", phone: "", tags: "", notes: "" });
      await load();
    } catch (err: any) {
      toast.error(err?.message || "Failed to create contact");
    }
  };

  const openProfile = async (id: string) => {
    try {
      const res = await apiFetch(`/api/v1/contacts/${id}`);
      setDetail(res);
    } catch (err: any) {
      toast.error(err?.message || "Failed to load contact profile");
    }
  };

  const deleteContact = async (id: string) => {
    if (!window.confirm("Delete this contact and associated records? This cannot be undone.")) return;
    try {
      await apiFetch(`/api/v1/contacts/${id}`, { method: "DELETE" });
      toast.success("Contact deleted");
      setDetail(null);
      await load();
    } catch (err: any) {
      toast.error(err?.message || "Failed to delete contact");
    }
  };

  if (loading) return <LoadingState label="Loading contacts..." />;

  return (
    <div className="fade-up p-4 sm:p-6 space-y-5">
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-white">Contacts</h1>
          <p className="text-xs text-[#8892a4]">Customer directory with full booking and message history.</p>
        </div>
        <div className="flex gap-2">
          <input
            placeholder="Search contacts..."
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }}
            className="w-48 sm:w-60 text-xs py-2"
          />
          <Button onClick={() => setShowAdd(true)}>+ Add Contact</Button>
        </div>
      </div>

      {contacts.length === 0 ? (
        <EmptyState
          title="No contacts yet"
          description="Add your first customer or share your public booking link."
          action={<Button onClick={() => setShowAdd(true)}>+ Add Contact</Button>}
        />
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
          {contacts.map((c, idx) => (
            <div
              key={c.id}
              onClick={() => openProfile(c.id)}
              className="card-hover bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5 cursor-pointer"
            >
              <div className="flex items-start gap-3 mb-3">
                <Avatar name={c.name} index={idx} size={40} />
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold text-white truncate">{c.name}</div>
                  <div className="text-xs text-[#8892a4] truncate">{c.email || "No email"}</div>
                  <div className="text-xs text-[#8892a4] truncate">{c.phone || "No phone"}</div>
                </div>
              </div>
              <div className="flex justify-between items-center text-[11px] text-[#8892a4]">
                <span className="tag bg-[#2a3348] text-[#c9d1e0]">via {c.source}</span>
                <span>
                  {c.bookings_count} bookings · {c.messages_count} msgs
                </span>
              </div>
              {c.tags?.length > 0 && (
                <div className="flex flex-wrap gap-1 mt-2.5">
                  {c.tags.map((t: string) => (
                    <span key={t} className="tag bg-[#4f6ef7]/15 text-[#7c9ef7] capitalize">
                      {t}
                    </span>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      <PaginationControls pagination={pagination} onPage={setPage} />

      {showAdd && (
        <Modal title="Add Contact" onClose={() => setShowAdd(false)}>
          <form onSubmit={addContact} className="space-y-3.5">
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Full Name *</label>
              <input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </div>
            <div className="grid sm:grid-cols-2 gap-3">
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Email</label>
                <input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Phone</label>
                <input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
              </div>
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Tags (comma separated)</label>
              <input value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} placeholder="vip, regular" />
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Notes</label>
              <textarea rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
            </div>
            <div className="flex gap-2 pt-2">
              <Button type="button" variant="secondary" className="flex-1" onClick={() => setShowAdd(false)}>
                Cancel
              </Button>
              <Button type="submit" className="flex-1">
                Create Contact
              </Button>
            </div>
          </form>
        </Modal>
      )}

      {detail && (
        <Modal title={detail.name} onClose={() => setDetail(null)} maxWidth="max-w-xl">
          <div className="space-y-4 text-xs">
            <div className="grid sm:grid-cols-2 gap-3 bg-[#161b27] border border-[#2a3348] rounded-xl p-3.5">
              <div><span className="text-[#8892a4]">Email:</span> <span className="text-white">{detail.email || "—"}</span></div>
              <div><span className="text-[#8892a4]">Phone:</span> <span className="text-white">{detail.phone || "—"}</span></div>
              <div><span className="text-[#8892a4]">Source:</span> <span className="text-white">{detail.source}</span></div>
              <div><span className="text-[#8892a4]">Automation:</span> <span className="text-white">{detail.automation_paused ? "Paused" : "Active"}</span></div>
            </div>
            {detail.notes && (
              <div className="bg-[#161b27] border border-[#2a3348] rounded-xl p-3 text-[#c9d1e0]">
                {detail.notes}
              </div>
            )}
            <div>
              <h4 className="font-semibold text-white mb-2">Booking History ({detail.bookings?.length || 0})</h4>
              {detail.bookings?.length ? (
                <div className="space-y-1.5">
                  {detail.bookings.map((b: any) => (
                    <div key={b.id} className="flex justify-between items-center bg-[#161b27] border border-[#2a3348] rounded-lg px-3 py-2">
                      <div>
                        <div className="text-white font-medium">{b.service_name}</div>
                        <div className="text-[10px] text-[#8892a4]">{new Date(b.scheduled_at).toLocaleString()}</div>
                      </div>
                      <StatusBadge status={b.status} />
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-[#8892a4]">No bookings yet.</div>
              )}
            </div>
            <div>
              <h4 className="font-semibold text-white mb-2">Recent Messages ({detail.messages?.length || 0})</h4>
              {detail.messages?.length ? (
                <div className="space-y-1.5 max-h-36 overflow-y-auto">
                  {detail.messages.map((m: any) => (
                    <div key={m.id} className="bg-[#161b27] border border-[#2a3348] rounded-lg px-3 py-2">
                      <div className="flex justify-between text-[10px] text-[#8892a4] mb-0.5">
                        <span className="capitalize">{m.direction} · {m.channel}</span>
                        <span>{formatRelativeTime(m.sent_at)}</span>
                      </div>
                      <div className="text-[#e8ecf4]">{m.content}</div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-[#8892a4]">No messages yet.</div>
              )}
            </div>
            <div className="flex justify-end pt-2">
              <Button variant="danger" size="sm" onClick={() => deleteContact(detail.id)}>
                Delete Contact
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
