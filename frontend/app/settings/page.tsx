"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Copy, Download, KeyRound, LogOut, Trash2, Upload } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import {
  ApiTokenCreated,
  ApiTokenItem,
  createApiToken,
  deleteMyAccount,
  exportMyNotesZip,
  fetchApiTokens,
  fetchMe,
  logoutAllDevices,
  revokeApiToken,
  TokenScope,
  updateBio,
  User,
} from "@/lib/api";

export default function SettingsPage() {
  const [user, setUser] = useState<User | null>(null);
  const [bio, setBio] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [revokingSessions, setRevokingSessions] = useState(false);
  const [tokens, setTokens] = useState<ApiTokenItem[]>([]);
  const [tokenName, setTokenName] = useState("");
  const [tokenScopes, setTokenScopes] = useState<TokenScope[]>([
    "read:notes",
    "read:search",
  ]);
  const [tokenExpiry, setTokenExpiry] = useState<string>("90");
  const [creatingToken, setCreatingToken] = useState(false);
  const [newToken, setNewToken] = useState<ApiTokenCreated | null>(null);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [confirmUsername, setConfirmUsername] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    fetchMe().then((res) => {
      if (res.authenticated && res.user) {
        setUser(res.user);
        setBio(res.user.bio || "");
        fetchApiTokens().then(setTokens);
      } else {
        window.location.href = "/login";
      }
      setLoading(false);
    });
  }, []);

  const handleSaveBio = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setStatusMessage(null);
    setErrorMessage(null);

    try {
      const updated = await updateBio(bio);
      setUser(updated);
      setStatusMessage("Profile changes saved.");
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not save bio.",
      );
    } finally {
      setSaving(false);
    }
  };

  const handleExportZip = async () => {
    if (!user || exporting) return;
    setExporting(true);
    setStatusMessage(null);
    setErrorMessage(null);

    try {
      const blob = await exportMyNotesZip();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `cairn-${user.username}-export.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      setStatusMessage("Export downloaded.");
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not export notes.",
      );
    } finally {
      setExporting(false);
    }
  };

  const handleToggleScope = (scope: TokenScope) => {
    setTokenScopes((prev) =>
      prev.includes(scope) ? prev.filter((s) => s !== scope) : [...prev, scope],
    );
  };

  const handleCreateToken = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tokenName.trim() || tokenScopes.length === 0 || creatingToken) return;
    setCreatingToken(true);
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      const created = await createApiToken({
        name: tokenName.trim(),
        scopes: tokenScopes,
        expires_in_days: tokenExpiry === "never" ? null : Number(tokenExpiry),
      });
      setNewToken(created);
      setTokens((prev) => [created, ...prev]);
      setTokenName("");
      setStatusMessage("API token created. Copy it now — it will not be shown again.");
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not create API token.",
      );
    } finally {
      setCreatingToken(false);
    }
  };

  const handleRevokeToken = async (tokenId: number) => {
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      await revokeApiToken(tokenId);
      setTokens((prev) =>
        prev.map((t) =>
          t.id === tokenId ? { ...t, revoked_at: new Date().toISOString() } : t,
        ),
      );
      if (newToken?.id === tokenId) setNewToken(null);
      setStatusMessage("API token revoked.");
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not revoke API token.",
      );
    }
  };

  const handleCopyText = async (value: string, label: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setStatusMessage(`${label} copied.`);
    } catch {
      setErrorMessage(`Could not copy ${label.toLowerCase()}.`);
    }
  };

  const handleLogoutAll = async () => {
    if (revokingSessions) return;
    setRevokingSessions(true);
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      await logoutAllDevices();
      window.location.href = "/login";
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : "Could not sign out all sessions.",
      );
      setRevokingSessions(false);
    }
  };

  const handleDeleteAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!user || deleting || confirmUsername.trim() !== user.username) return;
    setDeleting(true);
    setStatusMessage(null);
    setErrorMessage(null);

    try {
      await deleteMyAccount(confirmUsername.trim());
      window.location.href = "/";
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not delete account.",
      );
      setDeleting(false);
    }
  };

  if (loading) {
    return (
      <div className="py-12 text-center text-sm text-text-tertiary">
        Loading...
      </div>
    );
  }

  if (!user) return null;

  const canConfirmDelete = confirmUsername.trim() === user.username;

  return (
    <div className="mx-auto max-w-xl space-y-8 py-4">
      <h1 className="text-2xl font-semibold tracking-tight text-text-primary">
        Settings
      </h1>

      {statusMessage && (
        <div className="rounded-md border border-status-success/30 bg-surface-1 px-4 py-2.5 text-xs text-status-success">
          {statusMessage}
        </div>
      )}
      {errorMessage && (
        <div className="rounded-md border border-status-danger/30 bg-surface-1 px-4 py-2.5 text-xs text-status-danger">
          {errorMessage}
        </div>
      )}

      {/* Profile Section */}
      <section className="border-b border-border-subtle pb-8">
        <h2 className="mb-4 text-base font-semibold text-text-primary">
          Profile
        </h2>
        <form onSubmit={handleSaveBio} className="space-y-4">
          <div>
            <label
              htmlFor="username-input"
              className="mb-1.5 block text-xs font-medium text-text-secondary"
            >
              GitHub username
            </label>
            <input
              id="username-input"
              type="text"
              disabled
              value={user.username}
              className="h-9 w-full rounded-sm border border-border-default bg-surface-1 px-3 font-mono text-sm text-text-secondary opacity-80"
            />
            <p className="mt-1 text-xs text-text-tertiary">
              Synced from your GitHub account on sign-in.
            </p>
          </div>

          <div>
            <label
              htmlFor="bio-input"
              className="mb-1.5 block text-xs font-medium text-text-secondary"
            >
              Bio
            </label>
            <textarea
              id="bio-input"
              maxLength={280}
              value={bio}
              onChange={(e) => setBio(e.target.value)}
              placeholder="Brief description (max 280 characters)"
              className="min-h-[84px] w-full rounded-sm border border-border-default bg-surface-0 p-2.5 text-sm text-text-primary focus:border-accent focus:outline-none"
            />
            <p className="mt-1 text-xs text-text-tertiary">
              Plain text, maximum 280 characters. ({280 - bio.length} remaining)
            </p>
          </div>

          <Button type="submit" variant="primary" size="md" loading={saving}>
            Save changes
          </Button>
        </form>
      </section>

      {/* Sessions & Security Section */}
      <section className="border-b border-border-subtle pb-8">
        <h2 className="mb-2 text-base font-semibold text-text-primary">
          Sessions &amp; Security
        </h2>
        <p className="mb-4 text-sm text-text-secondary">
          Cairn never stores your GitHub OAuth token. If you signed in on a
          shared device, revoke all active Cairn sessions everywhere.
        </p>
        <Button
          type="button"
          variant="secondary"
          size="md"
          loading={revokingSessions}
          onClick={handleLogoutAll}
        >
          <LogOut className="h-3.5 w-3.5" />
          Sign out of all devices
        </Button>
      </section>

      {/* API Tokens & MCP Section */}
      <section className="border-b border-border-subtle pb-8">
        <div className="mb-2 flex items-center gap-2">
          <KeyRound className="h-4 w-4 text-accent" />
          <h2 className="text-base font-semibold text-text-primary">
            API Tokens &amp; MCP
          </h2>
        </div>
        <p className="mb-4 text-sm text-text-secondary">
          Mint scoped personal access tokens to connect Cursor, Claude Code, or
          Antigravity to Cairn via <code className="font-mono text-xs">cairn-mcp</code>.
        </p>

        <form onSubmit={handleCreateToken} className="space-y-3 rounded-md bg-surface-1 p-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_130px]">
            <input
              type="text"
              maxLength={80}
              value={tokenName}
              onChange={(e) => setTokenName(e.target.value)}
              placeholder="Token name (e.g. Cursor Laptop)"
              aria-label="API token name"
              className="h-9 rounded-sm border border-border-default bg-surface-0 px-3 text-xs text-text-primary focus:border-accent focus:outline-none"
            />
            <select
              value={tokenExpiry}
              onChange={(e) => setTokenExpiry(e.target.value)}
              aria-label="Token expiration"
              className="h-9 rounded-sm border border-border-default bg-surface-0 px-2.5 text-xs text-text-primary focus:border-accent focus:outline-none"
            >
              <option value="30">30 days</option>
              <option value="90">90 days</option>
              <option value="365">1 year</option>
              <option value="never">No expiry</option>
            </select>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-xs text-text-secondary">
            {(["read:notes", "read:search", "write:notes"] as TokenScope[]).map(
              (scope) => (
                <label key={scope} className="inline-flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={tokenScopes.includes(scope)}
                    onChange={() => handleToggleScope(scope)}
                    className="accent-accent"
                  />
                  <span className="font-mono text-[11px]">{scope}</span>
                </label>
              ),
            )}
          </div>

          <Button
            type="submit"
            size="sm"
            variant="primary"
            loading={creatingToken}
            disabled={!tokenName.trim() || tokenScopes.length === 0}
          >
            Create token
          </Button>
        </form>

        {newToken && (
          <Card variant="ghost" className="mt-4 space-y-2 border border-accent/40 p-3.5 text-xs">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-text-primary">
                Copy your new token now (shown once)
              </span>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={() => handleCopyText(newToken.token, "Token")}
              >
                <Copy className="h-3 w-3" />
                Copy
              </Button>
            </div>
            <code className="block break-all rounded-sm bg-surface-0 px-2.5 py-1.5 font-mono text-[11px] text-accent">
              {newToken.token}
            </code>
          </Card>
        )}

        {tokens.length > 0 && (
          <ul className="mt-4 space-y-2">
            {tokens.map((tok) => (
              <li
                key={tok.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border-default bg-surface-0 px-3 py-2 text-xs"
              >
                <div className="min-w-0 space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-text-primary">
                      {tok.name}
                    </span>
                    <code className="font-mono text-[11px] text-text-tertiary">
                      {tok.token_prefix}...
                    </code>
                    {tok.revoked_at && (
                      <Badge variant="outline" size="sm">
                        Revoked
                      </Badge>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {tok.scopes.map((s) => (
                      <Badge key={s} variant="info" size="sm">
                        {s}
                      </Badge>
                    ))}
                  </div>
                </div>
                {!tok.revoked_at && (
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => handleRevokeToken(tok.id)}
                    className="text-status-danger hover:text-status-danger"
                  >
                    Revoke
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Export & Import Section */}
      <section className="border-b border-border-subtle pb-8">
        <h2 className="mb-2 text-base font-semibold text-text-primary">
          Export &amp; Import
        </h2>
        <p className="mb-4 text-sm text-text-secondary">
          Download a ZIP archive of all your notes as Markdown with YAML front
          matter, or import an Obsidian vault / Markdown ZIP onto your desk.
        </p>
        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            type="button"
            variant="secondary"
            size="md"
            loading={exporting}
            onClick={handleExportZip}
          >
            <Download className="h-3.5 w-3.5" />
            Export ZIP
          </Button>
          <Button asChild variant="secondary" size="md">
            <Link href="/import" className="hover:no-underline">
              <Upload className="h-3.5 w-3.5" />
              Import Markdown / Obsidian ZIP
            </Link>
          </Button>
        </div>
      </section>

      {/* Delete Account Section */}
      <section>
        <h2 className="mb-2 text-base font-semibold text-status-danger">
          Delete account
        </h2>
        <p className="mb-4 text-sm text-text-secondary">
          Permanently deletes your account, books, desk shelves, notes,
          revisions, links, and reports you filed. This action cannot be undone.
        </p>

        {!showDeleteConfirm ? (
          <Button
            type="button"
            variant="danger"
            size="md"
            onClick={() => setShowDeleteConfirm(true)}
          >
            <Trash2 className="h-3.5 w-3.5" />
            Delete account
          </Button>
        ) : (
          <Card
            variant="ghost"
            className="mt-4 border border-status-danger/40 p-4"
          >
            <form onSubmit={handleDeleteAccount} className="space-y-3">
              <label
                htmlFor="confirm-username-input"
                className="block text-sm text-text-primary"
              >
                Type{" "}
                <span className="font-mono font-semibold">{user.username}</span>{" "}
                to confirm permanent deletion:
              </label>
              <input
                id="confirm-username-input"
                type="text"
                autoComplete="off"
                value={confirmUsername}
                onChange={(e) => setConfirmUsername(e.target.value)}
                placeholder={user.username}
                className="h-9 w-full rounded-sm border border-border-default bg-surface-0 px-3 font-mono text-sm text-text-primary focus:border-accent focus:outline-none"
              />
              <div className="flex items-center gap-2">
                <Button
                  type="submit"
                  variant="danger"
                  size="md"
                  loading={deleting}
                  disabled={!canConfirmDelete}
                >
                  Permanently delete account
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="md"
                  disabled={deleting}
                  onClick={() => {
                    setShowDeleteConfirm(false);
                    setConfirmUsername("");
                  }}
                >
                  Cancel
                </Button>
              </div>
            </form>
          </Card>
        )}
      </section>
    </div>
  );
}
