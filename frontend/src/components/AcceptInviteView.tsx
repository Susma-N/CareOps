"use client";
import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { apiFetch, setStoredToken } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Button, LoadingState } from "./ui";

export function AcceptInviteView({ token }: { token: string }) {
  const router = useRouter();
  const { refresh } = useAuth();
  const [invite, setInvite] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    apiFetch(`/api/v1/public/invitations/${token}`, { skipAuth: true })
      .then((d) => {
        setInvite(d);
        setFullName(d.name || "");
      })
      .catch((err) => setError(err?.message || "Invalid or expired invitation"))
      .finally(() => setLoading(false));
  }, [token]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password.length < 6) {
      toast.error("Password must be at least 6 characters.");
      return;
    }
    if (password !== confirm) {
      toast.error("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      const res = await apiFetch(`/api/v1/public/invitations/${token}/accept`, {
        method: "POST",
        skipAuth: true,
        body: JSON.stringify({ full_name: fullName.trim(), password }),
      });
      setStoredToken(res.access_token);
      await refresh();
      toast.success(`Welcome to ${invite?.workspace_name || "CareOps"}!`);
      router.push("/");
    } catch (err: any) {
      toast.error(err?.message || "Unable to accept invitation");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) return <LoadingState label="Validating invitation..." />;
  if (error || !invite) {
    return (
      <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-6 text-center">
        <div className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-8 max-w-md space-y-3">
          <h1 className="text-lg font-bold text-white">Invitation Unavailable</h1>
          <p className="text-xs text-[#8892a4]">{error || "Please request a new invitation."}</p>
          <Button variant="secondary" onClick={() => router.push("/")}>Go to CareOps</Button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#0f1117] flex items-center justify-center p-4 sm:p-6">
      <div className="w-full max-w-md">
        <div className="text-center mb-6">
          <div className="grad-btn w-11 h-11 rounded-2xl flex items-center justify-center text-white font-bold text-xl mx-auto mb-2.5">
            C
          </div>
          <h1 className="text-xl font-bold text-white">Join {invite.workspace_name}</h1>
          <p className="text-xs text-[#8892a4] mt-1">
            {invite.email} · Role: <span className="capitalize text-white">{invite.role}</span>
          </p>
        </div>
        <form onSubmit={submit} className="bg-[#1e2535] border border-[#2a3348] rounded-2xl p-6 space-y-4 shadow-2xl">
          <div>
            <label className="text-xs text-[#8892a4] block mb-1">Full Name *</label>
            <input required value={fullName} onChange={(e) => setFullName(e.target.value)} />
          </div>
          <div>
            <label className="text-xs text-[#8892a4] block mb-1">Create Password *</label>
            <input required type="password" minLength={6} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Minimum 6 characters" />
          </div>
          <div>
            <label className="text-xs text-[#8892a4] block mb-1">Confirm Password *</label>
            <input required type="password" minLength={6} value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          </div>
          <Button type="submit" disabled={submitting} className="w-full py-2.5">
            {submitting ? "Creating account..." : "Accept Invitation & Join"}
          </Button>
        </form>
      </div>
    </div>
  );
}
