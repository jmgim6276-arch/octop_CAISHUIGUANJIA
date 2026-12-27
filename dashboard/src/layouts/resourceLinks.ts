import type { OctopUser } from "../api/modules/auth";
import { navAllowed, userCan } from "../utils/permissions";

export const resourceShortcuts = new Set([
  "connectors",
  "knowledge-bases",
  "skill-packages",
]);

export function resourceLinks(user: OctopUser | null) {
  return [
    {
      path: "/skill-library",
      label: "nav.skills",
      enabled: userCan(user, "skills"),
    },
    {
      path: "/skill-packages",
      label: "nav.skillPackages",
      enabled: navAllowed(user, "skill-packages"),
    },
    {
      path: "/knowledge-bases",
      label: "nav.knowledgeBases",
      enabled: navAllowed(user, "knowledge-bases"),
    },
    {
      path: "/connectors",
      label: "nav.connectors",
      enabled: navAllowed(user, "connectors"),
    },
    {
      path: "/tool-access",
      label: "resources.tools",
      enabled: userCan(user, "tools"),
    },
  ].filter((link) => link.enabled);
}
