"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  FileArchive,
  GitBranch,
  Link2,
  Upload,
} from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import {
  fetchMe,
  importMarkdownBundle,
  MarkdownImportResult,
  User,
} from "@/lib/api";

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

export default function ImportPage() {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const [zipBase64, setZipBase64] = useState<string | null>(null);
  const [mdFiles, setMdFiles] = useState<{ path: string; content: string }[] | null>(
    null,
  );
  const [sourceLabel, setSourceLabel] = useState<string>("");

  const [visibility, setVisibility] = useState<"private" | "public">("private");
  const [createBooks, setCreateBooks] = useState(true);
  const [onConflict, setOnConflict] = useState<"rename" | "skip">("rename");

  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [preview, setPreview] = useState<MarkdownImportResult | null>(null);
  const [imported, setImported] = useState<MarkdownImportResult | null>(null);

  useEffect(() => {
    fetchMe().then((res) => {
      if (res.authenticated && res.user) {
        setUser(res.user);
      }
      setLoading(false);
    });
  }, []);

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const fileList = e.target.files;
    if (!fileList || fileList.length === 0) return;

    setErrorMsg(null);
    setPreview(null);
    setImported(null);

    try {
      const filesArr = Array.from(fileList);
      if (filesArr.length === 1 && filesArr[0].name.toLowerCase().endsWith(".zip")) {
        const zipFile = filesArr[0];
        if (zipFile.size > 4 * 1024 * 1024) {
          setErrorMsg("ZIP file exceeds 4 MB limit.");
          return;
        }
        const buf = await zipFile.arrayBuffer();
        setZipBase64(arrayBufferToBase64(buf));
        setMdFiles(null);
        setSourceLabel(`${zipFile.name} (${Math.max(1, Math.round(zipFile.size / 1024))} KB)`);
        return;
      }

      const mdOnly = filesArr.filter((f) => f.name.toLowerCase().endsWith(".md"));
      if (mdOnly.length === 0) {
        setErrorMsg("Select a .zip archive or one or more .md files.");
        return;
      }
      if (mdOnly.length > 200) {
        setErrorMsg("Maximum 200 Markdown files per import.");
        return;
      }
      const loaded = await Promise.all(
        mdOnly.map(async (f) => ({
          path: (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name,
          content: await f.text(),
        })),
      );
      setMdFiles(loaded);
      setZipBase64(null);
      setSourceLabel(`${loaded.length} Markdown file${loaded.length === 1 ? "" : "s"}`);
    } catch {
      setErrorMsg("Could not read selected file(s).");
    }
  };

  const runImport = async (dryRun: boolean) => {
    if ((!zipBase64 && !mdFiles) || busy) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await importMarkdownBundle({
        zip_base64: zipBase64,
        files: mdFiles,
        dry_run: dryRun,
        default_visibility: visibility,
        create_books: createBooks,
        on_conflict: onConflict,
      });
      if (dryRun) {
        setPreview(res);
      } else {
        setImported(res);
        setPreview(null);
      }
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Import failed. Check your files and try again.",
      );
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="py-12 text-center text-sm text-text-tertiary">
        Loading importer...
      </div>
    );
  }

  if (!user) {
    return (
      <Card variant="ghost" className="mx-auto my-12 max-w-md p-6 text-center">
        <p className="mb-4 text-sm text-text-secondary">
          Sign in to import Obsidian or Markdown notes onto your desk.
        </p>
        <Button asChild size="sm" variant="primary">
          <Link href="/login" className="hover:no-underline">
            Sign in with GitHub
          </Link>
        </Button>
      </Card>
    );
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6 py-2">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight text-text-primary">
          <Upload className="h-5 w-5 text-accent" />
          Import Markdown &amp; Obsidian
        </h1>
        <p className="mt-1 text-sm text-text-secondary">
          Upload a ZIP archive (Obsidian vault or Cairn export) or Markdown files.
          Folders become Books, frontmatter tags are preserved, and internal{" "}
          <code className="font-mono text-xs">[[wikilinks]]</code> resolve automatically.
        </p>
      </div>

      {errorMsg && (
        <div className="rounded-md border border-status-danger/30 bg-surface-1 px-4 py-2.5 text-xs text-status-danger">
          {errorMsg}
        </div>
      )}

      {/* Upload & Options Card */}
      <Card variant="flat" className="space-y-5 p-5">
        <div className="space-y-2">
          <label
            htmlFor="markdown-import-input"
            className="block text-xs font-medium text-text-secondary"
          >
            Choose a .zip archive or .md files (max 4 MB compressed, 200 files)
          </label>
          <div className="flex flex-wrap items-center gap-3 rounded-sm border border-dashed border-border-strong bg-surface-1 p-4">
            <FileArchive className="h-5 w-5 shrink-0 text-accent" />
            <input
              id="markdown-import-input"
              type="file"
              accept=".zip,.md,text/markdown,application/zip"
              multiple
              onChange={handleFileChange}
              className="text-xs text-text-primary file:mr-3 file:rounded-sm file:border file:border-border-default file:bg-surface-0 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-text-primary hover:file:bg-surface-2"
            />
            {sourceLabel && (
              <Badge variant="info" size="sm">
                {sourceLabel}
              </Badge>
            )}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div>
            <label
              htmlFor="import-visibility"
              className="mb-1 block text-xs font-medium text-text-secondary"
            >
              Default visibility
            </label>
            <select
              id="import-visibility"
              value={visibility}
              onChange={(e) =>
                setVisibility(e.target.value as "private" | "public")
              }
              className="h-9 w-full rounded-sm border border-border-default bg-surface-0 px-2.5 text-xs text-text-primary focus:border-accent focus:outline-none"
            >
              <option value="private">Private (recommended)</option>
              <option value="public">Public (desk only)</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="import-conflict"
              className="mb-1 block text-xs font-medium text-text-secondary"
            >
              Duplicate note titles
            </label>
            <select
              id="import-conflict"
              value={onConflict}
              onChange={(e) =>
                setOnConflict(e.target.value as "rename" | "skip")
              }
              className="h-9 w-full rounded-sm border border-border-default bg-surface-0 px-2.5 text-xs text-text-primary focus:border-accent focus:outline-none"
            >
              <option value="rename">Rename with suffix</option>
              <option value="skip">Skip duplicate</option>
            </select>
          </div>

          <div className="flex items-end pb-2">
            <label className="inline-flex items-center gap-2 text-xs text-text-primary">
              <input
                type="checkbox"
                checked={createBooks}
                onChange={(e) => setCreateBooks(e.target.checked)}
                className="accent-accent"
              />
              <span>Map folders to Books</span>
            </label>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            type="button"
            variant="primary"
            size="sm"
            loading={busy}
            disabled={!zipBase64 && !mdFiles}
            onClick={() => runImport(true)}
          >
            Preview import
          </Button>
          {preview && preview.created_count > 0 && (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              loading={busy}
              onClick={() => runImport(false)}
            >
              Confirm &amp; import {preview.created_count} note
              {preview.created_count === 1 ? "" : "s"}
            </Button>
          )}
        </div>
      </Card>

      {/* Preview Table */}
      {preview && (
        <Card variant="flat" className="space-y-4 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-text-primary">
              Import Preview
            </h2>
            <div className="flex flex-wrap gap-2 text-xs">
              <Badge variant="success" size="sm">
                {preview.created_count} to create
              </Badge>
              {preview.books_to_create.length > 0 && (
                <Badge variant="info" size="sm">
                  <BookOpen className="mr-1 h-3 w-3" />
                  {preview.books_to_create.length} new book
                  {preview.books_to_create.length === 1 ? "" : "s"}
                </Badge>
              )}
              <Badge variant="outline" size="sm">
                <Link2 className="mr-1 h-3 w-3" />
                {preview.resolved_links}/{preview.total_links} links resolved
              </Badge>
              {preview.skipped_count > 0 && (
                <Badge variant="warning" size="sm">
                  {preview.skipped_count} skipped
                </Badge>
              )}
            </div>
          </div>

          {preview.warnings.length > 0 && (
            <div className="space-y-1 rounded-sm border border-status-warning/30 bg-surface-1 p-3 text-xs text-status-warning">
              {preview.warnings.slice(0, 6).map((w, idx) => (
                <p key={idx} className="flex items-center gap-1.5">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                  <span>{w}</span>
                </p>
              ))}
            </div>
          )}

          <div className="max-h-80 overflow-auto rounded-sm border border-border-subtle">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="sticky top-0 bg-surface-1 text-text-tertiary">
                <tr>
                  <th className="border-b border-border-subtle px-3 py-2 font-medium">
                    Title
                  </th>
                  <th className="border-b border-border-subtle px-3 py-2 font-medium">
                    Book
                  </th>
                  <th className="border-b border-border-subtle px-3 py-2 font-medium">
                    Links
                  </th>
                  <th className="border-b border-border-subtle px-3 py-2 font-medium">
                    Action
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {preview.notes.map((n) => (
                  <tr key={n.path}>
                    <td className="px-3 py-2">
                      <div className="font-medium text-text-primary">{n.title}</div>
                      <div className="font-mono text-[10px] text-text-tertiary">
                        {n.path}
                      </div>
                    </td>
                    <td className="px-3 py-2 text-text-secondary">
                      {n.book_title || "Standalone"}
                    </td>
                    <td className="px-3 py-2 font-mono text-text-secondary">
                      {n.resolved_link_count}/{n.link_count}
                    </td>
                    <td className="px-3 py-2">
                      <Badge
                        variant={n.action === "create" ? "success" : "warning"}
                        size="sm"
                      >
                        {n.action}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex justify-end">
            <Button
              type="button"
              variant="primary"
              size="md"
              loading={busy}
              disabled={preview.created_count === 0}
              onClick={() => runImport(false)}
            >
              Import {preview.created_count} note
              {preview.created_count === 1 ? "" : "s"}
            </Button>
          </div>
        </Card>
      )}

      {/* Completion Summary */}
      {imported && (
        <Card variant="flat" className="space-y-4 border-status-success/40 p-5">
          <div className="flex items-center gap-2 text-status-success">
            <CheckCircle2 className="h-5 w-5" />
            <h2 className="text-base font-semibold">
              Imported {imported.created_count} note
              {imported.created_count === 1 ? "" : "s"}
            </h2>
          </div>

          <p className="text-xs text-text-secondary">
            Resolved {imported.resolved_links} of {imported.total_links} wikilinks
            {imported.books_created.length > 0
              ? ` and created ${imported.books_created.length} book(s).`
              : "."}
          </p>

          <div className="flex flex-wrap gap-2">
            <Button asChild size="sm" variant="primary">
              <Link
                href={`/u/${user.username}/graph`}
                className="hover:no-underline"
              >
                <GitBranch className="h-3.5 w-3.5" />
                Explore Knowledge Graph
              </Link>
            </Button>
            <Button asChild size="sm" variant="secondary">
              <Link href={`/u/${user.username}`} className="hover:no-underline">
                View my desk
              </Link>
            </Button>
          </div>

          {imported.notes.filter((n) => n.slug).length > 0 && (
            <ul className="max-h-48 space-y-1 overflow-auto border-t border-border-subtle pt-3 text-xs">
              {imported.notes
                .filter((n) => n.slug)
                .map((n) => (
                  <li key={n.path}>
                    <Link
                      href={`/u/${user.username}/${n.slug}`}
                      className="text-accent hover:underline"
                    >
                      {n.title}
                    </Link>
                    {n.book_title && (
                      <span className="ml-2 text-text-tertiary">
                        ({n.book_title})
                      </span>
                    )}
                  </li>
                ))}
            </ul>
          )}
        </Card>
      )}
    </div>
  );
}
