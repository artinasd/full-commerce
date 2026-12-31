"use client";

export function PrintCertificate() {
  return <button type="button" className="rounded-lg bg-ice/15 px-4 py-2 text-ice print:hidden"
    onClick={() => window.print()}>چاپ یا ذخیرهٔ PDF</button>;
}
