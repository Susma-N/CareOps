"use client";
import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiFetch, getStoredToken, setStoredToken } from "./api";

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  role: string;
  workspace_id: string | null;
  permissions: string[];
}

export interface WorkspaceProfile {
  id: string;
  name: string;
  slug: string;
  business_type: string;
  address: string;
  timezone: string;
  contact_email: string;
  phone: string;
  operating_hours: Record<string, { enabled: boolean; open: string; close: string }>;
  booking_preferences: {
    slot_interval_min: number;
    buffer_min: number;
    auto_confirm: boolean;
    allow_public_booking: boolean;
    currency: string;
  };
  contact_form_fields: string[];
  onboarding_step: number;
  completed_steps: number[];
  is_active: boolean;
  env_integrations?: { email: boolean; sms: boolean; ai: boolean };
}

interface AuthContextValue {
  user: UserProfile | null;
  workspace: WorkspaceProfile | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (email: string, password: string, full_name: string, business_name?: string) => Promise<void>;
  logout: () => void;
  refresh: () => Promise<void>;
  setWorkspace: (ws: WorkspaceProfile | null) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [workspace, setWorkspace] = useState<WorkspaceProfile | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    const token = getStoredToken();
    if (!token) {
      setUser(null);
      setWorkspace(null);
      setLoading(false);
      return;
    }
    try {
      const data = await apiFetch("/api/v1/auth/me");
      setUser(data.user);
      setWorkspace(data.workspace);
    } catch {
      setStoredToken(null);
      setUser(null);
      setWorkspace(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    const onExpired = () => {
      setUser(null);
      setWorkspace(null);
    };
    window.addEventListener("careops:auth-expired", onExpired);
    return () => window.removeEventListener("careops:auth-expired", onExpired);
  }, [refresh]);

  const login = async (email: string, password: string) => {
    const data = await apiFetch("/api/v1/auth/login", {
      method: "POST",
      skipAuth: true,
      body: JSON.stringify({ email, password }),
    });
    setStoredToken(data.access_token);
    setUser(data.user);
    setWorkspace(data.workspace);
  };

  const signup = async (
    email: string,
    password: string,
    full_name: string,
    business_name?: string
  ) => {
    const data = await apiFetch("/api/v1/auth/signup", {
      method: "POST",
      skipAuth: true,
      body: JSON.stringify({ email, password, full_name, business_name }),
    });
    setStoredToken(data.access_token);
    setUser(data.user);
    setWorkspace(data.workspace);
  };

  const logout = () => {
    setStoredToken(null);
    setUser(null);
    setWorkspace(null);
  };

  return (
    <AuthContext.Provider
      value={{ user, workspace, loading, login, signup, logout, refresh, setWorkspace }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
