import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AI Technical Vendor Intelligence",
  description: "Define a technical decision before researching the evidence.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
