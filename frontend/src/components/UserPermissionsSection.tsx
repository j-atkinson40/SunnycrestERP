import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Check, Minus, RotateCcw, Plus, Shield } from "lucide-react";
import { permissionService } from "@/services/permission-service";
import type {
  CustomPermission,
  PermissionAuditEntry,
  PermissionCategory,
  UserPermissionDetails,
} from "@/services/permission-service";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

interface Props {
  userId: string;
  canEdit: boolean;
}

// ⚠️ THE HAND-MAINTAINED `TOGGLE_SECTIONS` LIST WAS DELETED 2026-12-11.
//
// It listed 46 slugs. The registry holds 209. So **163 permissions could not be
// seen or toggled on this screen**, and an override on any of them rendered as
// nothing at all: no row, no "granted by" line, no sign it existed. A note
// added here on 2026-12-08 had already flagged the shape — "a hand-maintained
// list that silently omits every permission added after it was written" — and
// deferred deciding which of the rest belonged. James ruled on 2026-12-11:
// render the screen from the registry.
//
// ⚠️ THE REGISTRY-DRIVEN PATH WAS ALREADY BUILT AND UNCONSUMED.
// `GET /api/v1/permissions` has served all 209 the whole time, and
// `permissionService.getPermissionsByCategory()` existed with exactly ONE
// reference in the codebase: its own definition. This component is now its
// caller — CLAUDE.md §11's "complete machinery behind an unprovisioned
// entrance", entrance finally provisioned.

export default function UserPermissionsSection({ userId, canEdit }: Props) {
  const [loading, setLoading] = useState(true);
  const [catalog, setCatalog] = useState<PermissionCategory | null>(null);
  const [userPerms, setUserPerms] = useState<UserPermissionDetails | null>(null);
  const [customPerms, setCustomPerms] = useState<CustomPermission[]>([]);
  const [auditLog, setAuditLog] = useState<PermissionAuditEntry[]>([]);
  const [saving, setSaving] = useState<string | null>(null);

  // Custom permission creation
  const [showCreate, setShowCreate] = useState(false);
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newRouting, setNewRouting] = useState(true);
  const [newGating, setNewGating] = useState(false);
  const [creating, setCreating] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [perms, custom, audit, cat] = await Promise.all([
        permissionService.getUserPermissions(userId),
        permissionService.getCustomPermissions(),
        permissionService.getAuditLog(userId),
        permissionService.getPermissionsByCategory(),
      ]);
      setUserPerms(perms);
      setCustomPerms(custom);
      setAuditLog(audit);
      setCatalog(cat);
    } catch {
      toast.error("Failed to load permissions");
    } finally {
      setLoading(false);
    }
  }, [userId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  if (loading || !userPerms) {
    return <div className="py-4 text-center text-muted-foreground">Loading permissions...</div>;
  }

  if (userPerms.is_admin) {
    return (
      <div className="space-y-4">
        <div className="flex items-center gap-2 rounded-md bg-blue-50 p-4 dark:bg-blue-950/30">
          <Shield className="size-5 text-blue-600 dark:text-blue-400" />
          <div>
            <p className="font-medium text-blue-900 dark:text-blue-200">
              Administrator
            </p>
            <p className="text-sm text-blue-700 dark:text-blue-300">
              This user has full access to everything. Individual permission
              toggles are not applicable for administrators.
            </p>
          </div>
        </div>
        <CustomPermissionsBlock
          userId={userId}
          customPerms={customPerms}
          effectivePerms={new Set(userPerms.effective_permissions)}
          canEdit={canEdit}
          onReload={loadData}
          showCreate={showCreate}
          setShowCreate={setShowCreate}
          newName={newName}
          setNewName={setNewName}
          newDesc={newDesc}
          setNewDesc={setNewDesc}
          newRouting={newRouting}
          setNewRouting={setNewRouting}
          newGating={newGating}
          setNewGating={setNewGating}
          creating={creating}
          setCreating={setCreating}
        />
      </div>
    );
  }

  const rolePerms = new Set(userPerms.role_permissions);
  const effectivePerms = new Set(userPerms.effective_permissions);
  const explicitGrantSlugs = new Set(
    userPerms.explicit_grants.map((g) => g.permission_key)
  );
  const explicitRevokeSlugs = new Set(
    userPerms.explicit_revokes.map((g) => g.permission_key)
  );

  async function handleToggle(slug: string) {
    setSaving(slug);
    try {
      if (effectivePerms.has(slug)) {
        if (rolePerms.has(slug)) {
          // It's from role default — need explicit revoke
          await permissionService.revokePermission(userId, slug);
        } else {
          // It's an explicit grant — reset to role default (which doesn't have it)
          await permissionService.resetPermission(userId, slug);
        }
      } else {
        // Not currently enabled — grant it
        await permissionService.grantPermission(userId, slug);
      }
      await loadData();
      toast.success("Permission updated");
    } catch {
      toast.error("Failed to update permission");
    } finally {
      setSaving(null);
    }
  }

  async function handleReset(slug: string) {
    setSaving(slug);
    try {
      await permissionService.resetPermission(userId, slug);
      await loadData();
      toast.success("Reset to role default");
    } catch {
      toast.error("Failed to reset permission");
    } finally {
      setSaving(null);
    }
  }

  function isOverridden(slug: string): boolean {
    return explicitGrantSlugs.has(slug) || explicitRevokeSlugs.has(slug);
  }

  function getOverrideInfo(slug: string) {
    const grant = userPerms!.explicit_grants.find(
      (g) => g.permission_key === slug
    );
    if (grant) return grant;
    return userPerms!.explicit_revokes.find((g) => g.permission_key === slug);
  }

  return (
    <div className="space-y-6">
      {/* Role info */}
      <div className="rounded-md border p-4">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium text-muted-foreground">
            Current Role:
          </span>
          <Badge variant="secondary" className="text-sm">
            {userPerms.role_name}
          </Badge>
        </div>
        <p className="mt-1 text-xs text-muted-foreground">
          {userPerms.role_permissions.length} default permissions from this role
        </p>
      </div>

      {/* Permission toggles */}
      <div>
        <h3 className="text-base font-semibold">Custom Access</h3>
        <p className="text-sm text-muted-foreground">
          Override role defaults for this employee
        </p>
      </div>

      {Object.entries(catalog ?? {}).map(([category, perms]) => (
        <div key={category} className="space-y-2">
          {/* ⚠️ THE CATEGORY KEY IS RENDERED AS-IS (the CSS upper-cases it),
              not title-cased in here. Prettifying "knowledge_training" into
              "Knowledge & Training" is the same invention the display-name
              fallback refuses: it reads as a curated label and is generated.
              If these want proper labels they belong in the registry beside
              the permissions they group. */}
          <h4 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">
            {category.replace(/_/g, " ")}
          </h4>
          <div className="divide-y rounded-md border">
            {perms.map((perm) => {
              const enabled = effectivePerms.has(perm.slug);
              const overridden = isOverridden(perm.slug);
              const fromRole = rolePerms.has(perm.slug);
              const info = overridden ? getOverrideInfo(perm.slug) : null;

              return (
                <div
                  key={perm.slug}
                  className="flex items-center justify-between gap-4 px-4 py-3"
                >
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <span
                        className="text-sm font-medium"
                        data-testid={`perm-label-${perm.slug}`}
                      >
                        {perm.display_name}
                      </span>
                      {perm.admin_grants_only && (
                        // ⚠️ Only an admin may grant these four
                        // (ADMIN_GRANTS_ONLY in the registry). The mark is on
                        // the row because that is where the decision is made;
                        // an admin reading this screen should not have to
                        // know the set by heart.
                        <Badge
                          variant="outline"
                          className="text-xs border-border-strong text-content-base"
                          data-testid={`perm-admin-only-${perm.slug}`}
                        >
                          <Shield className="mr-1 size-3" />
                          Admin only
                        </Badge>
                      )}
                      {fromRole && !overridden && (
                        <Badge
                          variant="outline"
                          className="text-xs text-muted-foreground"
                        >
                          Role default
                        </Badge>
                      )}
                      {overridden && (
                        <Badge
                          variant="outline"
                          className="text-xs border-amber-300 text-amber-700 dark:border-amber-700 dark:text-amber-400"
                        >
                          Overridden
                        </Badge>
                      )}
                    </div>
                    {info?.granted_at && (
                      <p
                        className="text-xs text-muted-foreground"
                        data-testid={`override-provenance-${perm.slug}`}
                      >
                        {/* ⚠️ "Granted by James, Dec 8" — the WHO was the
                            missing half. The line said "Granted 12/8/2026",
                            which tells an admin that somebody made an
                            exception for this person and not who to ask about
                            it. The name falls back to "someone no longer
                            listed" rather than to a blank, because a missing
                            grantor is a fact and an empty gap is not. */}
                        {enabled ? "Granted" : "Revoked"}
                        {" by "}
                        {info.granted_by_name ?? "someone no longer listed"}
                        {", "}
                        {new Date(info.granted_at).toLocaleDateString(
                          undefined,
                          { month: "short", day: "numeric" },
                        )}
                        {info.notes ? ` — ${info.notes}` : ""}
                      </p>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    {overridden && canEdit && (
                      <button
                        onClick={() => handleReset(perm.slug)}
                        className="text-xs text-muted-foreground hover:text-foreground"
                        title="Reset to role default"
                      >
                        <RotateCcw className="size-3.5" />
                      </button>
                    )}
                    <button
                      onClick={() => canEdit && handleToggle(perm.slug)}
                      disabled={!canEdit || saving === perm.slug}
                      className={`flex size-8 items-center justify-center rounded-md border transition-colors ${
                        enabled
                          ? "border-green-500 bg-green-500 text-white"
                          : "border-gray-300 bg-white text-gray-400 dark:border-gray-600 dark:bg-gray-800"
                      } ${!canEdit ? "cursor-not-allowed opacity-50" : "cursor-pointer hover:opacity-80"}`}
                    >
                      {saving === perm.slug ? (
                        <span className="size-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" />
                      ) : enabled ? (
                        <Check className="size-4" />
                      ) : (
                        <Minus className="size-4" />
                      )}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ))}

      <Separator />

      {/* Custom permissions */}
      <CustomPermissionsBlock
        userId={userId}
        customPerms={customPerms}
        effectivePerms={effectivePerms}
        canEdit={canEdit}
        onReload={loadData}
        showCreate={showCreate}
        setShowCreate={setShowCreate}
        newName={newName}
        setNewName={setNewName}
        newDesc={newDesc}
        setNewDesc={setNewDesc}
        newRouting={newRouting}
        setNewRouting={setNewRouting}
        newGating={newGating}
        setNewGating={setNewGating}
        creating={creating}
        setCreating={setCreating}
      />

      <Separator />

      {/* Audit log */}
      {auditLog.length > 0 && (
        <div>
          <h3 className="mb-3 text-base font-semibold">
            Permission Change History
          </h3>
          <div className="rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Date</TableHead>
                  <TableHead>Permission</TableHead>
                  <TableHead>Change</TableHead>
                  <TableHead>By</TableHead>
                  <TableHead>Reason</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {auditLog.slice(0, 20).map((entry, i) => (
                  <TableRow key={i}>
                    <TableCell className="text-sm">
                      {entry.granted_at
                        ? new Date(entry.granted_at).toLocaleDateString()
                        : "—"}
                    </TableCell>
                    <TableCell className="text-sm">
                      {entry.permission_name}
                    </TableCell>
                    <TableCell>
                      {/* ⚠️ THREE STATES, NOT TWO. `granted === null` is a
                          reset — neither granted nor revoked — and folding it
                          into the red "revoked" badge would say the opposite of
                          what happened half the time, since a reset hands the
                          answer back to the role. */}
                      <Badge
                        className={
                          entry.granted === true
                            ? "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200"
                            : entry.granted === false
                              ? "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200"
                              : "bg-muted text-muted-foreground"
                        }
                      >
                        {entry.change}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">
                      {entry.granted_by}
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">
                      {entry.notes ?? "—"}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Custom permissions sub-component
// ---------------------------------------------------------------------------

function CustomPermissionsBlock({
  userId,
  customPerms,
  effectivePerms,
  canEdit,
  onReload,
  showCreate,
  setShowCreate,
  newName,
  setNewName,
  newDesc,
  setNewDesc,
  newRouting,
  setNewRouting,
  newGating,
  setNewGating,
  creating,
  setCreating,
}: {
  userId: string;
  customPerms: CustomPermission[];
  effectivePerms: Set<string>;
  canEdit: boolean;
  onReload: () => Promise<void>;
  showCreate: boolean;
  setShowCreate: (v: boolean) => void;
  newName: string;
  setNewName: (v: string) => void;
  newDesc: string;
  setNewDesc: (v: string) => void;
  newRouting: boolean;
  setNewRouting: (v: boolean) => void;
  newGating: boolean;
  setNewGating: (v: boolean) => void;
  creating: boolean;
  setCreating: (v: boolean) => void;
}) {
  async function handleToggleCustom(slug: string) {
    try {
      if (effectivePerms.has(slug)) {
        await permissionService.revokePermission(userId, slug);
      } else {
        await permissionService.grantPermission(userId, slug);
      }
      await onReload();
      toast.success("Permission updated");
    } catch {
      toast.error("Failed to update permission");
    }
  }

  async function handleCreate() {
    if (!newName.trim()) return;
    setCreating(true);
    try {
      await permissionService.createCustomPermission({
        name: newName,
        description: newDesc || undefined,
        notification_routing: newRouting,
        access_gating: newGating,
      });
      setNewName("");
      setNewDesc("");
      setNewRouting(true);
      setNewGating(false);
      setShowCreate(false);
      await onReload();
      toast.success("Custom permission created");
    } catch {
      toast.error("Failed to create custom permission");
    } finally {
      setCreating(false);
    }
  }

  return (
    <div>
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-base font-semibold">Specialty Permissions</h3>
          <p className="text-sm text-muted-foreground">
            Assign custom permissions created by your organization
          </p>
        </div>
        {canEdit && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => setShowCreate(!showCreate)}
          >
            <Plus className="mr-1 size-3.5" />
            Create New
          </Button>
        )}
      </div>

      {showCreate && canEdit && (
        <div className="mt-4 space-y-3 rounded-md border p-4">
          <div className="space-y-2">
            <Label>Name</Label>
            <Input
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder='e.g., "Approve Spring Burials"'
            />
          </div>
          <div className="space-y-2">
            <Label>Description</Label>
            <Input
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
              placeholder="What does this permission control or route?"
            />
          </div>
          <div className="flex gap-6">
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={newRouting}
                onChange={(e) => setNewRouting(e.target.checked)}
                className="rounded border-gray-300"
              />
              Route to morning summary
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={newGating}
                onChange={(e) => setNewGating(e.target.checked)}
                className="rounded border-gray-300"
              />
              Use as access gate
            </label>
          </div>
          <Button onClick={handleCreate} disabled={creating || !newName.trim()}>
            {creating ? "Creating..." : "Create Permission"}
          </Button>
        </div>
      )}

      {customPerms.length > 0 && (
        <div className="mt-4 divide-y rounded-md border">
          {customPerms.map((cp) => {
            const enabled = effectivePerms.has(cp.slug);
            return (
              <div
                key={cp.id}
                className="flex items-center justify-between gap-4 px-4 py-3"
              >
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium">{cp.name}</p>
                  {cp.description && (
                    <p className="text-xs text-muted-foreground">
                      {cp.description}
                    </p>
                  )}
                  <div className="mt-1 flex gap-2">
                    {cp.notification_routing && (
                      <Badge variant="outline" className="text-xs">
                        Morning summary
                      </Badge>
                    )}
                    {cp.access_gating && (
                      <Badge variant="outline" className="text-xs">
                        Access gate
                      </Badge>
                    )}
                  </div>
                </div>
                <button
                  onClick={() => canEdit && handleToggleCustom(cp.slug)}
                  disabled={!canEdit}
                  className={`flex size-8 items-center justify-center rounded-md border transition-colors ${
                    enabled
                      ? "border-green-500 bg-green-500 text-white"
                      : "border-gray-300 bg-white text-gray-400 dark:border-gray-600 dark:bg-gray-800"
                  } ${!canEdit ? "cursor-not-allowed opacity-50" : "cursor-pointer hover:opacity-80"}`}
                >
                  {enabled ? (
                    <Check className="size-4" />
                  ) : (
                    <Minus className="size-4" />
                  )}
                </button>
              </div>
            );
          })}
        </div>
      )}

      {customPerms.length === 0 && !showCreate && (
        <p className="mt-4 text-sm text-muted-foreground">
          No custom permissions created yet. Click "Create New" to add one.
        </p>
      )}
    </div>
  );
}
