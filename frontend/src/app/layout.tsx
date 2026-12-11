import type { Metadata } from "next";
import { DISCLAIMER, PAGE_TITLE } from "@/lib/copy";
import "./globals.css";

export const metadata: Metadata = {
  title: PAGE_TITLE,
  description: `${DISCLAIMER} Answers factual questions about 10 Groww-backed HDFC and ICICI Prudential schemes.`,
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
