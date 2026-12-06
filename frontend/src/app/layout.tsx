import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "VeriRAG | Document Intelligence",
  description: "Ask questions about your PDFs and trace answers back to the source.",
};

export const viewport: Viewport = {
  themeColor: "#132d26",
  viewportFit: "cover",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
