import type { Metadata } from "next";

import { NotebookCallback } from "@/components/course/notebook-callback";

export const metadata: Metadata = { title: "NotebookLM · KSE Notes" };

/** Google sends the teacher back here after they connect an account for NotebookLM
 * (app/notebooklm.py). */
export default async function NotebookCallbackPage({
  searchParams,
}: {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>;
}) {
  const params = await searchParams;
  const value = (key: string) => (typeof params[key] === "string" ? (params[key] as string) : "");
  return <NotebookCallback code={value("code")} state={value("state")} error={value("error")} />;
}
