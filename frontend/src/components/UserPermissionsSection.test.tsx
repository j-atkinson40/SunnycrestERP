/**
 * The permissions screen says WHO made an exception for this person.
 *
 * James, 2026-12-08: *"Show it on the user's permissions screen as 'Granted by
 * James, Dec 8'."*
 *
 * ⚠️ **THE LINE ALREADY EXISTED AND SAID HALF OF IT.** It rendered
 * "Granted 12/8/2026" — a date, with no name, because only
 * `granted_by_user_id` came back from the server and an id is not something an
 * admin can read. The missing half is the half that matters: the date tells you
 * an exception was made, the name tells you who to ask about it.
 *
 * ⚠️ This component had NO test at all before this file. It is the screen an
 * admin will use to grant Tom `payroll.hours_answer`.
 */
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import UserPermissionsSection from "./UserPermissionsSection";

const svc = vi.hoisted(() => ({
  permissionService: {
    getUserPermissions: vi.fn(),
    getCustomPermissions: vi.fn(),
    getAuditLog: vi.fn(),
    grantPermission: vi.fn(),
    revokePermission: vi.fn(),
    resetPermission: vi.fn(),
    createCustomPermission: vi.fn(),
    deleteCustomPermission: vi.fn(),
  },
}));
vi.mock("@/services/permission-service", () => svc);
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const GRANT = {
  permission_key: "payroll.hours_answer",
  granted_by_user_id: "u-james",
  granted_by_name: "James Atkinson",
  notes: "Tom answers the hours questions",
  granted_at: "2026-12-08T15:04:00Z",
};

const DETAILS = {
  role_slug: "production",
  role_name: "Production",
  is_admin: false,
  role_permissions: ["production_log.view"],
  explicit_grants: [GRANT],
  explicit_revokes: [],
  effective_permissions: ["production_log.view", "payroll.hours_answer"],
};

beforeEach(() => {
  vi.clearAllMocks();
  svc.permissionService.getUserPermissions.mockResolvedValue(DETAILS);
  svc.permissionService.getCustomPermissions.mockResolvedValue([]);
  svc.permissionService.getAuditLog.mockResolvedValue([]);
});

describe("who granted this permission", () => {
  it("names the grantor and the date — 'Granted by James, Dec 8'", async () => {
    render(<UserPermissionsSection userId="u-tom" canEdit />);

    // ⚠️ Asserted on the whole LINE, not via a text matcher. The sentence is
    // built from several JSX expressions, so it lives in several text nodes
    // inside one <p> — `findByText(/…/)` cannot span them and fails with
    // "the text is broken up by multiple elements", which looks like the
    // feature is missing when it is the query that cannot see.
    const line = await screen.findByTestId(
      "override-provenance-payroll.hours_answer");
    expect(line).toHaveTextContent("Granted by James Atkinson");
    expect(line).toHaveTextContent("Dec 8");
    // The reason travels with it; an exception with no stated reason is the
    // thing an admin has to go and ask about.
    expect(line).toHaveTextContent("Tom answers the hours questions");
  });

  it("⚠️ a missing grantor says so rather than leaving a gap", async () => {
    /* `granted_by_name` is null when the granting user's row is gone. Rendering
       "Granted by , Dec 8" reads as a bug; naming the absence reads as a fact. */
    svc.permissionService.getUserPermissions.mockResolvedValue({
      ...DETAILS,
      explicit_grants: [{ ...GRANT, granted_by_name: null }],
    });
    render(<UserPermissionsSection userId="u-tom" canEdit />);

    const line = await screen.findByTestId(
      "override-provenance-payroll.hours_answer");
    expect(line).toHaveTextContent("Granted by someone no longer listed");
    expect(line).toHaveTextContent("Dec 8");
  });

  it("a revoked permission says Revoked by, not Granted by", async () => {
    svc.permissionService.getUserPermissions.mockResolvedValue({
      ...DETAILS,
      explicit_grants: [],
      explicit_revokes: [{ ...GRANT, notes: null }],
      effective_permissions: ["production_log.view"],
    });
    render(<UserPermissionsSection userId="u-tom" canEdit />);

    const line = await screen.findByTestId(
      "override-provenance-payroll.hours_answer");
    expect(line).toHaveTextContent("Revoked by James Atkinson");
    expect(line).not.toHaveTextContent("Granted by");
  });
});

describe("the change history", () => {
  it("⚠️ renders a RESET as neither granted nor revoked", async () => {
    /* `granted: null` is the third state. Folding it into the red "Revoked"
       badge would say the opposite of what happened half the time — a reset
       hands the answer back to the role, and the role's answer may be either. */
    svc.permissionService.getAuditLog.mockResolvedValue([
      {
        permission_key: "payroll.hours_answer",
        permission_name: "Answer payroll questions",
        granted: null,
        effect: "reset_to_role_default",
        change: "Reset to role default",
        granted_by: "James Atkinson",
        granted_at: "2026-12-08T16:00:00Z",
        notes: "back to his role",
        previous: { granted: true, reason: "week 49", granted_by_user_id: "u-james" },
      },
      {
        permission_key: "payroll.hours_answer",
        permission_name: "Answer payroll questions",
        granted: true,
        effect: "granted",
        change: "Granted",
        granted_by: "James Atkinson",
        granted_at: "2026-12-08T15:04:00Z",
        notes: "week 49",
        previous: null,
      },
    ]);
    render(<UserPermissionsSection userId="u-tom" canEdit />);

    await waitFor(() =>
      expect(screen.getByText("Permission Change History")).toBeInTheDocument(),
    );
    const reset = screen.getByText("Reset to role default");
    expect(reset).toBeInTheDocument();
    // Not the revoked colour.
    expect(reset.className).not.toMatch(/bg-red-100/);
    expect(screen.getByText("Granted").className).toMatch(/bg-green-100/);
    // The reason column carries both reasons.
    expect(screen.getByText("back to his role")).toBeInTheDocument();
    expect(screen.getByText("week 49")).toBeInTheDocument();
  });

  it("⚠️ an EMPTY history is not rendered as a table of nothing", async () => {
    /* Every change made before the audit rows existed has no history. An empty
       table with headers reads as "nothing ever happened"; absence of the
       section reads as "there is nothing recorded", which is the truth. */
    render(<UserPermissionsSection userId="u-tom" canEdit />);
    await screen.findByTestId("override-provenance-payroll.hours_answer");
    expect(screen.queryByText("Permission Change History")).toBeNull();
  });
});
