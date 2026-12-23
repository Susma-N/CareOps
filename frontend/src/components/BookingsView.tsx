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
} from "./ui";

export function BookingsView() {
  const [bookings, setBookings] = useState<any[]>([]);
  const [page, setPage] = useState(1);
  const [pagination, setPagination] = useState<any>(null);
  const [services, setServices] = useState<any[]>([]);
  const [contacts, setContacts] = useState<any[]>([]);
  const [staffList, setStaffList] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [showNew, setShowNew] = useState(false);
  const [editing, setEditing] = useState<any>(null);

  const [form, setForm] = useState({
    contact_id: "",
    service_id: "",
    staff_id: "",
    date: new Date().toISOString().slice(0, 10),
    time: "10:00",
    notes: "",
  });
  const [editForm, setEditForm] = useState({
    service_id: "",
    staff_id: "",
    date: "",
    time: "",
    notes: "",
  });

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams({ page: String(page), page_size: "15" });
      if (statusFilter !== "all") qs.set("status", statusFilter);
      if (search.trim()) qs.set("search", search.trim());
      const [bk, sv, ct, st] = await Promise.all([
        apiFetch(`/api/v1/bookings?${qs.toString()}`),
        apiFetch("/api/v1/workspace/services"),
        apiFetch("/api/v1/contacts?page_size=100"),
        apiFetch("/api/v1/workspace/staff"),
      ]);
      setBookings(bk.bookings || []);
      setPagination(bk.pagination || null);
      setServices(sv.services || []);
      setContacts(ct.contacts || []);
      setStaffList(st.staff || []);
      setForm((f) => ({
        ...f,
        service_id: f.service_id || sv.services?.[0]?.id || "",
        contact_id: f.contact_id || ct.contacts?.[0]?.id || "",
      }));
    } catch (err: any) {
      toast.error(err?.message || "Failed to load bookings");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, search, page]);

  useEffect(() => {
    load();
  }, [load]);

  const createBooking = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.contact_id || !form.service_id || !form.date || !form.time) {
      toast.error("Please select customer, service, date, and time.");
      return;
    }
    try {
      await apiFetch("/api/v1/bookings", {
        method: "POST",
        body: JSON.stringify({
          contact_id: form.contact_id,
          service_id: form.service_id,
          staff_id: form.staff_id || null,
          scheduled_at: `${form.date}T${form.time}:00`,
          notes: form.notes,
        }),
      });
      toast.success("Booking created!");
      setShowNew(false);
      setForm((f) => ({ ...f, notes: "" }));
      await load();
    } catch (err: any) {
      toast.error(err?.message || "Could not create booking");
    }
  };

  const updateStatus = async (id: string, status: string) => {
    try {
      await apiFetch(`/api/v1/bookings/${id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      });
      toast.success(`Booking marked ${status.replace("_", " ")}`);
      await load();
    } catch (err: any) {
      toast.error(err?.message || "Status update failed");
    }
  };

  const openEdit = (b: any) => {
    const [dPart, tFull] = String(b.scheduled_at).split("T");
    setEditForm({
      service_id: b.service_id,
      staff_id: b.staff_id || "",
      date: dPart || "",
      time: (tFull || "10:00").slice(0, 5),
      notes: b.notes || "",
    });
    setEditing(b);
  };

  const saveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    try {
      await apiFetch(`/api/v1/bookings/${editing.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          service_id: editForm.service_id,
          staff_id: editForm.staff_id || null,
          scheduled_at: `${editForm.date}T${editForm.time}:00`,
          notes: editForm.notes,
        }),
      });
      toast.success("Booking updated");
      setEditing(null);
      await load();
    } catch (err: any) {
      toast.error(err?.message || "Failed to update booking");
    }
  };

  const removeBooking = async (id: string) => {
    if (!window.confirm("Delete this booking permanently?")) return;
    try {
      await apiFetch(`/api/v1/bookings/${id}`, { method: "DELETE" });
      toast.success("Booking deleted");
      await load();
    } catch (err: any) {
      toast.error(err?.message || "Failed to delete booking");
    }
  };

  if (loading) return <LoadingState label="Loading bookings..." />;

  return (
    <div className="fade-up p-4 sm:p-6 space-y-5">
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-white">Bookings</h1>
          <p className="text-xs text-[#8892a4]">
            Manage appointments with automatic conflict prevention.
          </p>
        </div>
        <Button onClick={() => setShowNew(true)}>+ New Booking</Button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5">
          {["all", "pending", "confirmed", "completed", "no_show", "cancelled"].map((f) => (
            <button
              key={f}
              onClick={() => { setStatusFilter(f); setPage(1); }}
              className={`px-3 py-1.5 rounded-full text-xs font-medium capitalize border transition ${
                statusFilter === f
                  ? "bg-[#4f6ef7] border-[#4f6ef7] text-white"
                  : "bg-[#1e2535] border-[#2a3348] text-[#8892a4] hover:text-white"
              }`}
            >
              {f.replace("_", " ")}
            </button>
          ))}
        </div>
        <input
          placeholder="Search client or service..."
          value={search}
          onChange={(e) => { setSearch(e.target.value); setPage(1); }}
          className="sm:w-64 text-xs py-2"
        />
      </div>

      {bookings.length === 0 ? (
        <EmptyState
          title="No bookings found"
          description="Create your first appointment or adjust your filters."
          action={<Button onClick={() => setShowNew(true)}>+ New Booking</Button>}
        />
      ) : (
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl overflow-x-auto">
          <table className="w-full min-w-[720px] border-collapse">
            <thead>
              <tr className="border-b border-[#2a3348] text-left text-[11px] text-[#8892a4]">
                <th className="py-3 px-4 font-medium">Customer</th>
                <th className="py-3 px-4 font-medium">Service</th>
                <th className="py-3 px-4 font-medium">Staff</th>
                <th className="py-3 px-4 font-medium">Date & Time</th>
                <th className="py-3 px-4 font-medium">Price</th>
                <th className="py-3 px-4 font-medium">Status</th>
                <th className="py-3 px-4 font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {bookings.map((b, i) => {
                const dt = new Date(b.scheduled_at);
                return (
                  <tr
                    key={b.id}
                    className="border-b border-[#2a3348] last:border-0 hover:bg-white/[0.03] transition"
                  >
                    <td className="py-3 px-4">
                      <div className="flex items-center gap-2.5">
                        <Avatar name={b.contact_name} index={i} size={30} />
                        <div>
                          <div className="text-xs sm:text-sm font-medium text-white">
                            {b.contact_name}
                          </div>
                          <div className="text-[11px] text-[#8892a4]">
                            {b.contact_phone || b.contact_email}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="py-3 px-4 text-xs text-[#e8ecf4]">
                      {b.service_name}
                      <div className="text-[10px] text-[#8892a4]">{b.duration_min} min</div>
                    </td>
                    <td className="py-3 px-4 text-xs text-[#c9d1e0]">{b.staff_name}</td>
                    <td className="py-3 px-4 text-xs text-[#e8ecf4]">
                      {dt.toLocaleDateString("en-US", { month: "short", day: "numeric" })} ·{" "}
                      {dt.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" })}
                    </td>
                    <td className="py-3 px-4 text-xs text-white font-medium">${b.price}</td>
                    <td className="py-3 px-4">
                      <StatusBadge status={b.status} />
                    </td>
                    <td className="py-3 px-4">
                      <div className="flex flex-wrap gap-1.5">
                        {b.status === "pending" && (
                          <Button size="sm" variant="secondary" onClick={() => updateStatus(b.id, "confirmed")}>
                            Confirm
                          </Button>
                        )}
                        {b.status === "confirmed" && (
                          <Button size="sm" variant="secondary" onClick={() => updateStatus(b.id, "completed")}>
                            Complete
                          </Button>
                        )}
                        {!["completed", "cancelled", "no_show"].includes(b.status) && (
                          <>
                            <Button size="sm" variant="danger" onClick={() => updateStatus(b.id, "no_show")}>
                              No Show
                            </Button>
                            <Button size="sm" variant="ghost" onClick={() => updateStatus(b.id, "cancelled")}>
                              Cancel
                            </Button>
                          </>
                        )}
                        <Button size="sm" variant="ghost" onClick={() => openEdit(b)}>
                          Edit
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => removeBooking(b.id)}>
                          Delete
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <PaginationControls pagination={pagination} onPage={setPage} />

      {showNew && (
        <Modal title="New Booking" onClose={() => setShowNew(false)}>
          {services.length === 0 || contacts.length === 0 ? (
            <div className="text-xs text-[#8892a4] space-y-2">
              <p>You need at least one Service (Settings) and one Contact (Contacts) to create a booking.</p>
            </div>
          ) : (
            <form onSubmit={createBooking} className="space-y-3.5">
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Customer *</label>
                <select
                  value={form.contact_id}
                  onChange={(e) => setForm({ ...form, contact_id: e.target.value })}
                >
                  {contacts.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="grid sm:grid-cols-2 gap-3">
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Service *</label>
                  <select
                    value={form.service_id}
                    onChange={(e) => setForm({ ...form, service_id: e.target.value })}
                  >
                    {services.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name} ({s.duration_min}m · ${s.price})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Assign Staff</label>
                  <select
                    value={form.staff_id}
                    onChange={(e) => setForm({ ...form, staff_id: e.target.value })}
                  >
                    <option value="">Any / Unassigned</option>
                    {staffList.map((st) => (
                      <option key={st.id} value={st.id}>
                        {st.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="grid sm:grid-cols-2 gap-3">
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Date *</label>
                  <input
                    required
                    type="date"
                    value={form.date}
                    onChange={(e) => setForm({ ...form, date: e.target.value })}
                  />
                </div>
                <div>
                  <label className="text-xs text-[#8892a4] block mb-1">Time *</label>
                  <input
                    required
                    type="time"
                    value={form.time}
                    onChange={(e) => setForm({ ...form, time: e.target.value })}
                  />
                </div>
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Notes</label>
                <textarea
                  rows={2}
                  value={form.notes}
                  onChange={(e) => setForm({ ...form, notes: e.target.value })}
                  placeholder="Optional appointment notes"
                />
              </div>
              <div className="flex gap-2 pt-2">
                <Button type="button" variant="secondary" className="flex-1" onClick={() => setShowNew(false)}>
                  Cancel
                </Button>
                <Button type="submit" className="flex-1">
                  Create Booking
                </Button>
              </div>
            </form>
          )}
        </Modal>
      )}
      {editing && (
        <Modal title={`Edit Booking — ${editing.contact_name}`} onClose={() => setEditing(null)}>
          <form onSubmit={saveEdit} className="space-y-3.5">
            <div className="grid sm:grid-cols-2 gap-3">
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Service *</label>
                <select
                  value={editForm.service_id}
                  onChange={(e) => setEditForm({ ...editForm, service_id: e.target.value })}
                >
                  {services.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.duration_min}m · ${s.price})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Assign Staff</label>
                <select
                  value={editForm.staff_id}
                  onChange={(e) => setEditForm({ ...editForm, staff_id: e.target.value })}
                >
                  <option value="">Any / Unassigned</option>
                  {staffList.map((st) => (
                    <option key={st.id} value={st.id}>
                      {st.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="grid sm:grid-cols-2 gap-3">
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Date *</label>
                <input
                  required
                  type="date"
                  value={editForm.date}
                  onChange={(e) => setEditForm({ ...editForm, date: e.target.value })}
                />
              </div>
              <div>
                <label className="text-xs text-[#8892a4] block mb-1">Time *</label>
                <input
                  required
                  type="time"
                  value={editForm.time}
                  onChange={(e) => setEditForm({ ...editForm, time: e.target.value })}
                />
              </div>
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Notes</label>
              <textarea
                rows={2}
                value={editForm.notes}
                onChange={(e) => setEditForm({ ...editForm, notes: e.target.value })}
              />
            </div>
            <div className="flex gap-2 pt-2">
              <Button type="button" variant="secondary" className="flex-1" onClick={() => setEditing(null)}>
                Cancel
              </Button>
              <Button type="submit" className="flex-1">
                Save Changes
              </Button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
