import apiClient from "@/lib/api-client";

/** The permission registry's own account of itself, from
 *  `GET /api/v1/permissions`, keyed by category.
 *
 *  ⚠️ `display_name` IS CURATED OR IT IS THE SLUG — there is no third option,
 *  and the backend has a test refusing one. It used to be a generated title
 *  ("users.delete" -> "Delete Users") which read as authoritative and was
 *  invented, for the 141 of 209 keys that carry no curated name. Render it as
 *  given; do not prettify it here. */
export interface PermissionCategory {
  [category: string]: Array<{
    slug: string;
    display_name: string;
    category: string;
    admin_grants_only: boolean;
  }>;
}

export interface CustomPermission {
  id: string;
  slug: string;
  name: string;
  description: string | null;
  category: string;
  notification_routing: boolean;
  access_gating: boolean;
  created_at: string | null;
}

/** One explicit grant or revoke sitting on a user, as the screen shows it. */
export interface PermissionOverrideInfo {
  permission_key: string;
  granted_by_user_id: string | null;
  /** ⚠️ Added 2026-12-08. Only the id came back before, and an id is not
   *  something an admin can read — the line said "Granted 12/8/2026" and could
   *  not say by whom. */
  granted_by_name: string | null;
  notes: string | null;
  granted_at: string | null;
}

export interface UserPermissionDetails {
  role_slug: string | null;
  role_name: string | null;
  is_admin: boolean;
  role_permissions: string[];
  explicit_grants: PermissionOverrideInfo[];
  explicit_revokes: PermissionOverrideInfo[];
  effective_permissions: string[];
}

export interface PermissionAuditEntry {
  permission_key: string;
  permission_name: string;
  /** ⚠️ `null` for a reset, which is NEITHER granted nor revoked — it hands the
   *  answer back to the role, and the role's answer may be either. */
  granted: boolean | null;
  effect: "granted" | "revoked" | "reset_to_role_default" | string;
  change: string;
  granted_by: string;
  granted_at: string | null;
  notes: string | null;
  /** Only a reset carries this: the override it deleted. That row is gone, so
   *  this is the only remaining record of what was overridden. */
  previous: {
    granted: boolean;
    reason: string | null;
    granted_by_user_id: string | null;
  } | null;
}

export interface RoleWithPermissions {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  is_system: boolean;
  default_permissions: string[];
}

export const permissionService = {
  async getPermissionsByCategory(): Promise<PermissionCategory> {
    const res = await apiClient.get<PermissionCategory>("/permissions");
    return res.data;
  },

  async getCustomPermissions(): Promise<CustomPermission[]> {
    const res = await apiClient.get<CustomPermission[]>("/permissions/custom");
    return res.data;
  },

  async createCustomPermission(data: {
    name: string;
    description?: string;
    notification_routing?: boolean;
    access_gating?: boolean;
  }): Promise<CustomPermission> {
    const res = await apiClient.post<CustomPermission>("/permissions/custom", data);
    return res.data;
  },

  async updateCustomPermission(
    id: string,
    data: {
      name?: string;
      description?: string;
      notification_routing?: boolean;
      access_gating?: boolean;
    }
  ): Promise<CustomPermission> {
    const res = await apiClient.patch<CustomPermission>(`/permissions/custom/${id}`, data);
    return res.data;
  },

  async deleteCustomPermission(id: string): Promise<void> {
    await apiClient.delete(`/permissions/custom/${id}`);
  },

  async getUserPermissions(userId: string): Promise<UserPermissionDetails> {
    const res = await apiClient.get<UserPermissionDetails>(`/permissions/users/${userId}`);
    return res.data;
  },

  async grantPermission(
    userId: string,
    permissionSlug: string,
    notes?: string
  ): Promise<void> {
    await apiClient.post(`/permissions/users/${userId}/grant`, {
      permission_slug: permissionSlug,
      notes,
    });
  },

  async revokePermission(
    userId: string,
    permissionSlug: string,
    notes?: string
  ): Promise<void> {
    await apiClient.post(`/permissions/users/${userId}/revoke`, {
      permission_slug: permissionSlug,
      notes,
    });
  },

  async resetPermission(userId: string, slug: string): Promise<void> {
    await apiClient.delete(`/permissions/users/${userId}/${slug}`);
  },

  async getAuditLog(userId: string): Promise<PermissionAuditEntry[]> {
    const res = await apiClient.get<PermissionAuditEntry[]>(
      `/permissions/users/${userId}/audit-log`
    );
    return res.data;
  },

  async getRolesWithPermissions(): Promise<RoleWithPermissions[]> {
    const res = await apiClient.get<RoleWithPermissions[]>("/permissions/roles");
    return res.data;
  },
};
