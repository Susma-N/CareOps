import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AuthProvider } from "@/lib/auth";
import { EmptyState, LoadingState, PaginationControls, StatusBadge } from "@/components/ui";
import { LandingAuth } from "@/components/LandingAuth";
import { PublicContactView } from "@/components/PublicContactView";
import { PublicFormView } from "@/components/PublicFormView";
import { AcceptInviteView } from "@/components/AcceptInviteView";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
  },
}));

describe("Shared UI components", () => {
  it("renders StatusBadge, EmptyState, and LoadingState", () => {
    render(
      <div>
        <StatusBadge status="confirmed" />
        <StatusBadge status="unconfigured" />
        <LoadingState label="Fetching data..." />
        <EmptyState title="Nothing here" description="Add your first item" />
      </div>
    );
    expect(screen.getByText("Confirmed")).toBeInTheDocument();
    expect(screen.getByText("Unconfigured")).toBeInTheDocument();
    expect(screen.getByText("Fetching data...")).toBeInTheDocument();
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
  });

  it("handles PaginationControls navigation", () => {
    const onPage = vi.fn();
    render(
      <PaginationControls
        pagination={{ page: 2, total: 35, total_pages: 4, has_next: true, has_prev: true }}
        onPage={onPage}
      />
    );
    fireEvent.click(screen.getByText("Next →"));
    fireEvent.click(screen.getByText("← Prev"));
    expect(onPage).toHaveBeenNthCalledWith(1, 3);
    expect(onPage).toHaveBeenNthCalledWith(2, 1);
  });
});

describe("Authentication & Public Views", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it("opens Sign In modal and fills demo credentials", async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({}),
    } as any);

    render(
      <AuthProvider>
        <LandingAuth />
      </AuthProvider>
    );
    fireEvent.click(screen.getByText("Sign In"));
    expect(await screen.findByText("Sign in to CareOps")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Fill Demo"));
    expect((screen.getByPlaceholderText("you@business.com") as HTMLInputElement).value).toBe(
      "demo@careops.app"
    );
  });

  it("submits PublicContactView inquiry and renders confirmation", async () => {
    global.fetch = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          workspace: { name: "CareOps Clinic", business_type: "Clinic", address: "123 Main", is_active: true },
        }),
      } as any)
      .mockResolvedValueOnce({
        ok: true,
        status: 201,
        json: async () => ({ message: "Received" }),
      } as any);

    render(<PublicContactView slug="careops-clinic" />);
    expect(await screen.findByText("Contact CareOps Clinic")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Full Name/i), { target: { value: "Jane Guest" } });
    fireEvent.change(screen.getByLabelText(/Email/i), { target: { value: "jane@example.com" } });
    fireEvent.change(screen.getByLabelText(/How can we help/i), { target: { value: "Hours?" } });
    fireEvent.click(screen.getByText("Send Inquiry"));

    expect(await screen.findByText("Message Received!")).toBeInTheDocument();
  });

  it("renders PublicFormView custom fields and submits answers", async () => {
    global.fetch = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          workspace: { name: "CareOps Clinic", slug: "careops-clinic" },
          form: {
            id: "f1",
            name: "Intake Form",
            description: "Quick intake",
            form_type: "intake",
            fields: [
              { key: "consent", label: "I agree to terms", type: "checkbox", required: true },
            ],
          },
        }),
      } as any)
      .mockResolvedValueOnce({
        ok: true,
        status: 201,
        json: async () => ({ submission_id: "s1", status: "completed" }),
      } as any);

    render(<PublicFormView slug="careops-clinic" formId="f1" />);
    expect(await screen.findByText("Intake Form")).toBeInTheDocument();

    const inputs = screen.getAllByRole("textbox");
    fireEvent.change(inputs[0], { target: { value: "Alex Client" } });
    fireEvent.change(inputs[1], { target: { value: "alex@example.com" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByText("Submit Form"));

    expect(await screen.findByText("Thank You!")).toBeInTheDocument();
  });

  it("validates password mismatch on AcceptInviteView", async () => {
    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        name: "Jordan",
        email: "jordan@example.com",
        role: "staff",
        workspace_name: "CareOps Clinic",
      }),
    } as any);

    render(
      <AuthProvider>
        <AcceptInviteView token="tok123" />
      </AuthProvider>
    );
    expect(await screen.findByText("Join CareOps Clinic")).toBeInTheDocument();
    const pwInputs = document.querySelectorAll('input[type="password"]');
    fireEvent.change(pwInputs[0], { target: { value: "Password123!" } });
    fireEvent.change(pwInputs[1], { target: { value: "Different999!" } });
    fireEvent.click(screen.getByText("Accept Invitation & Join"));

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
  });
});
