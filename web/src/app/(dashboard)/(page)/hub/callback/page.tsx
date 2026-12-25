import type { Metadata } from "next";

import { HubCallback } from "@/components/course/hub-callback";

export const metadata: Metadata = { title: "KSE Hub · KSE Materials" };

/** KSE Hub sends the teacher back here after they connect their account (app/kse_hub.py). */
export default async function HubCallbackPage({
  searchParams,
}: {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>;
}) {
  const params = await searchParams;
  const value = (key: string) => (typeof params[key] === "string" ? (params[key] as string) : "");
  return <HubCallback code={value("code")} state={value("state")} error={value("error")} />;
}
