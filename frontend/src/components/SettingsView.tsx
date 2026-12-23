"use client";
import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { apiFetch, setStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Avatar, Button, LoadingState, Modal } from "./ui";

export function SettingsView() {
  const { workspace, setWorkspace, user, refresh } = useAuth();
  const [wsForm, setWsForm] = useState({
    name: workspace?.name || "",
    business_type: workspace?.business_type || "",
    contact_email: workspace?.contact_email || "",
    phone: workspace?.phone || "",
    address: workspace?.address || "",
    timezone: workspace?.timezone || "America/New_York",
  });
  const [profileName, setProfileName] = useState(user?.full_name || "");
  const [pwForm, setPwForm] = useState({ current_password: "", new_password: "", confirm_password: "" });
  const [services, setServices] = useState<any[]>([]);
  const [staff, setStaff] = useState<any[]>([]);
  const [invitations, setInvitations] = useState<any[]>([]);
  const [integrations, setIntegrations] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingProfile, setSavingProfile] = useState(false);
  const [savingPw, setSavingPw] = useState(false);
  const [lastInviteLink, setLastInviteLink] = useState<string | null>(null);

  const [newSvc, setNewSvc] = useState({ name: "", duration_min: 60, price: 100, location: "Office" });
  const [newStaff, setNewStaff] = useState({ name: "", email: "", title: "Staff Member" });
  const [editingInt, setEditingInt] = useState<any>(null);
  const [intConfig, setIntConfig] = useState<Record<string, string>>({});

  useEffect(() => {
    if (workspace) {
      setWsForm({
        name: workspace.name || "",
        business_type: workspace.business_type || "",
        contact_email: workspace.contact_email || "",
        phone: workspace.phone || "",
        address: workspace.address || "",
        timezone: workspace.timezone || "America/New_York",
      });
    }
  }, [workspace]);

  useEffect(() => {
    if (user?.full_name) setProfileName(user.full_name);
  }, [user]);

  const isAdmin = user?.role === "owner" || user?.role === "admin";

  const load = useCallback(async () => {
    try {
      const promises: Promise<any>[] = [
        apiFetch("/api/v1/workspace/services"),
        apiFetch("/api/v1/workspace/staff"),
      ];
      if (isAdmin) {
        promises.push(apiFetch("/api/v1/workspace/integrations"));
        promises.push(apiFetch("/api/v1/workspace/invitations"));
      }
      const results = await Promise.all(promises);
      setServices(results[0].services || []);
      setStaff(results[1].staff || []);
      if (isAdmin) {
        setIntegrations(results[2]?.integrations || []);
        setInvitations(results[3]?.invitations || []);
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to load settings");
    } finally {
      setLoading(false);
    }
  }, [isAdmin]);

  useEffect(() => {
    load();
  }, [load]);

  const saveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!profileName.trim()) return;
    setSavingProfile(true);
    try {
      await apiFetch("/api/v1/auth/me", {
        method: "PATCH",
        body: JSON.stringify({ full_name: profileName.trim() }),
      });
      await refresh();
      toast.success("Profile updated");
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setSavingProfile(false);
    }
  };

  const changePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (pwForm.new_password.length < 6) {
      toast.error("New password must be at least 6 characters");
      return;
    }
    if (pwForm.new_password !== pwForm.confirm_password) {
      toast.error("New passwords do not match");
      return;
    }
    setSavingPw(true);
    try {
      const res = await apiFetch("/api/v1/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: pwForm.current_password,
          new_password: pwForm.new_password,
        }),
      });
      if (res.access_token) {
        setStoredToken(res.access_token);
      }
      setPwForm({ current_password: "", new_password: "", confirm_password: "" });
      toast.success("Password updated. Previous sessions have been invalidated.");
    } catch (err: any) {
      toast.error(err.message);
    } finally {
      setSavingPw(false);
    }
  };

  const saveWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const updated = await apiFetch("/api/v1/workspace", {
        method: "PATCH",
        body: JSON.stringify(wsForm),
      });
      setWorkspace(updated);
      toast.success("Workspace settings saved");
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const addService = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/workspace/services", {
        method: "POST",
        body: JSON.stringify({
          ...newSvc,
          duration_min: Number(newSvc.duration_min),
          price: Number(newSvc.price),
        }),
      });
      toast.success("Service added");
      setNewSvc({ name: "", duration_min: 60, price: 100, location: "Office" });
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const archiveService = async (svc: any) => {
    if (!window.confirm(`Archive "${svc.name}"? Historical bookings will be preserved.`)) return;
    try {
      await apiFetch(`/api/v1/workspace/services/${svc.id}`, { method: "DELETE" });
      toast.success("Service archived");
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const addStaff = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/v1/workspace/staff", {
        method: "POST",
        body: JSON.stringify({ ...newStaff, permissions: ["inbox", "bookings"] }),
      });
      toast.success("Staff member added");
      setNewStaff({ name: "", email: "", title: "Staff Member" });
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const sendInvite = async (st: any) => {
    try {
      const res = await apiFetch(`/api/v1/workspace/staff/${st.id}/invite?role=staff`, {
        method: "POST",
      });
      if (res.dev_invite_path && typeof window !== "undefined") {
        setLastInviteLink(`${window.location.origin}${res.dev_invite_path}`);
      }
      toast.success(
        res.email_queued
          ? `Invitation queued for ${st.email}`
          : "Invitation created (email unconfigured — use dev link shown below)"
      );
      await load();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  const saveIntegration = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingInt) return;
    try {
      await apiFetch("/api/v1/workspace/integrations", {
        method: "PUT",
        body: JSON.stringify({
          type: editingInt.type,
          provider: editingInt.provider,
          config: intConfig,
          is_active: true,
        }),
      });
      toast.success(`${editingInt.label} updated`);
      setEditingInt(null);
      setIntConfig({});
      await load();
      await refresh();
    } catch (err: any) {
      toast.error(err.message);
    }
  };

  if (loading) return <LoadingState label="Loading settings..." />;

  const origin = typeof window !== "undefined" ? window.location.origin : "";
  const publicBookingUrl = workspace?.slug ? `${origin}/book/${workspace.slug}` : "";
  const publicContactUrl = workspace?.slug ? `${origin}/contact/${workspace.slug}` : "";

  return (
    <div className="fade-up p-4 sm:p-6 max-w-4xl space-y-5">
      <div>
        <h1 className="text-xl sm:text-2xl font-bold text-white">Settings & Integrations</h1>
        <p className="text-xs text-[#8892a4]">
          Account: {user?.email} · Role: <span className="capitalize">{user?.role}</span>
        </p>
      </div>

      {/* Public Links */}
      <div className="grid sm:grid-cols-2 gap-3">
        <div className="bg-emerald-500/5 border border-emerald-500/20 rounded-2xl p-4 space-y-2">
          <div className="text-xs font-semibold text-emerald-400">Public Booking Page</div>
          <div className="text-xs text-[#e8ecf4] break-all">{publicBookingUrl}</div>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => { navigator.clipboard?.writeText(publicBookingUrl); toast.success("Booking link copied!"); }}>
              Copy Link
            </Button>
            <a href={`/book/${workspace?.slug || ""}`} target="_blank" rel="noreferrer" className="px-3 py-1.5 text-xs rounded-lg bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25 font-medium">
              Open ↗
            </a>
          </div>
        </div>
        <div className="bg-[#4f6ef7]/5 border border-[#4f6ef7]/20 rounded-2xl p-4 space-y-2">
          <div className="text-xs font-semibold text-[#7c9ef7]">Public Contact Page</div>
          <div className="text-xs text-[#e8ecf4] break-all">{publicContactUrl}</div>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => { navigator.clipboard?.writeText(publicContactUrl); toast.success("Contact link copied!"); }}>
              Copy Link
            </Button>
            <a href={`/contact/${workspace?.slug || ""}`} target="_blank" rel="noreferrer" className="px-3 py-1.5 text-xs rounded-lg bg-[#4f6ef7]/15 text-[#7c9ef7] hover:bg-[#4f6ef7]/25 font-medium">
              Open ↗
            </a>
          </div>
        </div>
      </div>

      {/* My Profile & Password (All Roles) */}
      <div className="grid sm:grid-cols-2 gap-4">
        <form onSubmit={saveProfile} className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5 space-y-3">
          <h2 className="text-sm font-semibold text-white">My Profile</h2>
          <div>
            <label htmlFor="prof-name" className="text-xs text-[#8892a4] block mb-1">Full Name</label>
            <input id="prof-name" required value={profileName} onChange={(e) => setProfileName(e.target.value)} />
          </div>
          <div>
            <label className="text-xs text-[#8892a4] block mb-1">Email</label>
            <input disabled value={user?.email || ""} className="opacity-60" />
          </div>
          <Button type="submit" disabled={savingProfile} size="sm">
            {savingProfile ? "Saving..." : "Save Profile"}
          </Button>
        </form>

        <form onSubmit={changePassword} className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5 space-y-3">
          <h2 className="text-sm font-semibold text-white">Change Password</h2>
          <input required type="password" placeholder="Current password" value={pwForm.current_password} onChange={(e) => setPwForm({ ...pwForm, current_password: e.target.value })} />
          <input required type="password" minLength={6} placeholder="New password (min 6 chars)" value={pwForm.new_password} onChange={(e) => setPwForm({ ...pwForm, new_password: e.target.value })} />
          <input required type="password" minLength={6} placeholder="Confirm new password" value={pwForm.confirm_password} onChange={(e) => setPwForm({ ...pwForm, confirm_password: e.target.value })} />
          <Button type="submit" disabled={savingPw} size="sm">
            {savingPw ? "Updating..." : "Update Password"}
          </Button>
        </form>
      </div>

      {/* Workspace Profile (Owner / Admin) */}
      {isAdmin && (
        <form onSubmit={saveWorkspace} className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5 space-y-4">
          <h2 className="text-sm font-semibold text-white">Business Profile</h2>
          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Business Name</label>
              <input value={wsForm.name} onChange={(e) => setWsForm({ ...wsForm, name: e.target.value })} />
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Business Type</label>
              <input value={wsForm.business_type} onChange={(e) => setWsForm({ ...wsForm, business_type: e.target.value })} />
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Contact Email</label>
              <input type="email" value={wsForm.contact_email} onChange={(e) => setWsForm({ ...wsForm, contact_email: e.target.value })} />
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Phone</label>
              <input value={wsForm.phone} onChange={(e) => setWsForm({ ...wsForm, phone: e.target.value })} />
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Address</label>
              <input value={wsForm.address} onChange={(e) => setWsForm({ ...wsForm, address: e.target.value })} />
            </div>
            <div>
              <label className="text-xs text-[#8892a4] block mb-1">Timezone</label>
              <select value={wsForm.timezone} onChange={(e) => setWsForm({ ...wsForm, timezone: e.target.value })}>
                <option value="America/New_York">Eastern (ET)</option>
                <option value="America/Los_Angeles">Pacific (PT)</option>
                <option value="Asia/Kolkata">India (IST)</option>
                <option value="Europe/London">London (GMT)</option>
                <option value="UTC">UTC</option>
              </select>
            </div>
          </div>
          <Button type="submit">Save Business Profile</Button>
        </form>
      )}

      {/* Services */}
      <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5 space-y-3">
        <h2 className="text-sm font-semibold text-white">Services ({services.length})</h2>
        <div className="space-y-2">
          {services.map((s) => (
            <div key={s.id} className="flex justify-between items-center gap-2 bg-[#161b27] border border-[#2a3348] rounded-xl px-4 py-2.5 text-xs">
              <div>
                <div className="text-white font-medium">{s.name}</div>
                <div className="text-[#8892a4]">{s.duration_min} min · {s.location}</div>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-white font-semibold">${s.price}</span>
                {isAdmin && (
                  <Button size="sm" variant="ghost" onClick={() => archiveService(s)}>
                    Archive
                  </Button>
                )}
              </div>
            </div>
          ))}
        </div>
        {isAdmin && (
          <form onSubmit={addService} className="grid sm:grid-cols-4 gap-2 pt-2">
            <input required placeholder="Service name" value={newSvc.name} onChange={(e) => setNewSvc({ ...newSvc, name: e.target.value })} />
            <input type="number" min={15} placeholder="Minutes" value={newSvc.duration_min} onChange={(e) => setNewSvc({ ...newSvc, duration_min: Number(e.target.value) })} />
            <input type="number" min={0} placeholder="Price" value={newSvc.price} onChange={(e) => setNewSvc({ ...newSvc, price: Number(e.target.value) })} />
            <Button type="submit" variant="secondary">+ Add Service</Button>
          </form>
        )}
      </div>

      {/* Staff & Invitations */}
      <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5 space-y-3">
        <h2 className="text-sm font-semibold text-white">Staff ({staff.length})</h2>
        {lastInviteLink && (
          <div className="bg-amber-500/10 border border-amber-500/25 rounded-xl p-3 text-xs space-y-1">
            <div className="font-semibold text-amber-400">Development Invitation Link</div>
            <div className="text-[#e8ecf4] break-all">{lastInviteLink}</div>
            <Button size="sm" variant="secondary" onClick={() => { navigator.clipboard?.writeText(lastInviteLink); toast.success("Invite link copied"); }}>
              Copy Invite Link
            </Button>
          </div>
        )}
        <div className="space-y-2">
          {staff.map((st, idx) => (
            <div key={st.id} className="flex flex-wrap items-center gap-3 py-2 border-b border-[#2a3348] last:border-0 text-xs">
              <Avatar name={st.name} index={idx} size={32} />
              <div className="flex-1 min-w-[160px]">
                <div className="text-white font-medium">{st.name}</div>
                <div className="text-[#8892a4]">{st.email} · {st.title}</div>
              </div>
              <span className="tag bg-[#2a3348] text-[#c9d1e0] capitalize">{st.invite_status}</span>
              {isAdmin && st.invite_status !== "active" && (
                <Button size="sm" variant="secondary" onClick={() => sendInvite(st)}>
                  Send Invite
                </Button>
              )}
            </div>
          ))}
        </div>
        {isAdmin && (
          <form onSubmit={addStaff} className="grid sm:grid-cols-3 gap-2 pt-2">
            <input required placeholder="Name" value={newStaff.name} onChange={(e) => setNewStaff({ ...newStaff, name: e.target.value })} />
            <input required type="email" placeholder="Email" value={newStaff.email} onChange={(e) => setNewStaff({ ...newStaff, email: e.target.value })} />
            <Button type="submit" variant="secondary">+ Add Staff</Button>
          </form>
        )}
        {isAdmin && invitations.length > 0 && (
          <div className="pt-2 border-t border-[#2a3348] space-y-1.5 text-xs">
            <div className="text-[#8892a4] font-medium">Invitation History</div>
            {invitations.map((inv) => (
              <div key={inv.id} className="flex justify-between items-center text-[11px]">
                <span className="text-[#e8ecf4]">{inv.email} ({inv.role})</span>
                <span className="tag bg-[#2a3348] text-[#c9d1e0] capitalize">{inv.status}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Integrations (Owner / Admin) */}
      {isAdmin && (
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-5 space-y-2">
          <h2 className="text-sm font-semibold text-white mb-2">Integrations</h2>
          {integrations.map((ig) => (
            <div key={ig.type} className="flex flex-wrap items-center justify-between gap-2 py-2.5 border-b border-[#2a3348] last:border-0 text-xs">
              <div>
                <div className="text-white font-medium">{ig.label}</div>
                <div className="text-[#8892a4]">
                  {ig.description} · Source: {ig.source}
                </div>
              </div>
              <div className="flex items-center gap-2">
                {ig.supported === false ? (
                  <span className="tag bg-slate-500/10 text-slate-400">Not yet supported</span>
                ) : (
                  <>
                    <span
                      className={`tag ${
                        ig.is_configured ? "bg-emerald-500/10 text-emerald-400" : "bg-[#2a3348] text-[#8892a4]"
                      }`}
                    >
                      {ig.is_configured ? "Configured" : "Not configured"}
                    </span>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setEditingInt(ig);
                        setIntConfig({});
                      }}
                    >
                      Configure
                    </Button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {editingInt && (
        <Modal title={`Configure ${editingInt.label}`} onClose={() => setEditingInt(null)}>
          <form onSubmit={saveIntegration} className="space-y-3">
            {editingInt.type === "email" && (
              <>
                <input required type="password" placeholder="SendGrid API Key" onChange={(e) => setIntConfig({ ...intConfig, api_key: e.target.value })} />
                <input required type="email" placeholder="Verified From Email" onChange={(e) => setIntConfig({ ...intConfig, from_email: e.target.value })} />
              </>
            )}
            {editingInt.type === "sms" && (
              <>
                <input required placeholder="Twilio Account SID" onChange={(e) => setIntConfig({ ...intConfig, account_sid: e.target.value })} />
                <input required type="password" placeholder="Twilio Auth Token" onChange={(e) => setIntConfig({ ...intConfig, auth_token: e.target.value })} />
                <input required placeholder="Twilio From Phone (+1...)" onChange={(e) => setIntConfig({ ...intConfig, from_phone: e.target.value })} />
              </>
            )}
            {editingInt.type === "ai" && (
              <input required type="password" placeholder="Google Gemini API Key" onChange={(e) => setIntConfig({ ...intConfig, api_key: e.target.value })} />
            )}
            <p className="text-[11px] text-[#8892a4]">
              Credentials are encrypted at rest (Fernet) on the server and masked in all API responses.
            </p>
            <Button type="submit" className="w-full">Save Credentials</Button>
          </form>
        </Modal>
      )}
    </div>
  );
}
