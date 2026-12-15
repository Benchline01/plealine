import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Firm Memory",
  description: "Your firm's documents and calls, searchable, by role, on record.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
