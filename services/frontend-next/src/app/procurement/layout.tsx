import localFont from "next/font/local";

const inter = localFont({ src: "./Inter-Variable.ttf", weight: "400 700", display: "swap" });

export default function ProcurementLayout({ children }: { children: React.ReactNode }) {
  return <div className={`contents ${inter.className}`}>{children}</div>;
}
