import type { Metadata } from "next";
import { cookies } from "next/headers";
import { notFound } from "next/navigation";
import KnowledgeGraphView from "@/components/KnowledgeGraphView";
import { UserGraphData } from "@/lib/api";

interface GraphPageProps {
  params: Promise<{ user: string }>;
}

async function loadGraph(user: string, cookieHeader: string) {
  const backendUrl =
    process.env.BACKEND_INTERNAL_URL ||
    process.env.BACKEND_URL ||
    "http://127.0.0.1:8000";
  try {
    const res = await fetch(
      `${backendUrl}/api/v1/users/${encodeURIComponent(user)}/graph`,
      {
        headers: cookieHeader ? { Cookie: cookieHeader } : {},
        cache: "no-store",
      },
    );
    return {
      status: res.status,
      ok: res.ok,
      data: res.ok ? ((await res.json()) as UserGraphData) : null,
    };
  } catch {
    return { status: 503, ok: false, data: null };
  }
}

export async function generateMetadata({
  params,
}: GraphPageProps): Promise<Metadata> {
  const { user } = await params;
  return {
    title: `@${user} · Knowledge Graph`,
    description: `Prerequisite knowledge graph for @${user} on Cairn.`,
  };
}

export default async function UserGraphPage({ params }: GraphPageProps) {
  const { user } = await params;
  const cookieStore = await cookies();
  const { status, ok, data } = await loadGraph(user, cookieStore.toString());

  if (status === 404 || !data) {
    notFound();
  }
  if (!ok) {
    throw new Error(`Failed to load knowledge graph: ${status}`);
  }

  return <KnowledgeGraphView initialGraph={data} />;
}
