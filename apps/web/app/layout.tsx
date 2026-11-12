import type { Metadata } from "next";
import "./globals.css";

import { copy } from "./copy";

export const metadata: Metadata = {
  title: copy.title,
  description: copy.tagline,
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
