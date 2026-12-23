import type { Metadata } from "next";
import { Toaster } from "sonner";
import { AuthProvider } from "@/lib/auth";
import "./globals.css";

export const metadata: Metadata = {
  title: "CareOps — Unified Operations Platform",
  description: "One platform to replace tool chaos for service businesses.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-[#0f1117] text-[#e8ecf4] antialiased">
        <AuthProvider>
          {children}
          <Toaster
            position="top-center"
            theme="dark"
            toastOptions={{
              style: {
                background: "#1e2535",
                border: "1px solid #2a3348",
                color: "#e8ecf4",
              },
            }}
          />
        </AuthProvider>
      </body>
    </html>
  );
}
