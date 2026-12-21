import type { OctopUser } from "../api/modules/auth";
import {
  contentUpdatesApi,
  type ContentChanges,
  type UpdateStatus,
} from "../api/modules/contentUpdates";

// The reminder, skills, packages and experts share a local updater with a
// single operation lock. Scope requests to the authenticated session object.
const checks = new WeakMap<
  OctopUser,
  { pending: Promise<UpdateStatus>; completedAt?: number }
>();
const details = new WeakMap<UpdateStatus, Promise<ContentChanges | null>>();

export function invalidateContentCheck(user: OctopUser | null) {
  if (user) checks.delete(user);
}

export function checkContent(user: OctopUser | null, refresh = false) {
  if (!user) return contentUpdatesApi.check();
  const cached = checks.get(user);
  if (
    cached &&
    (cached.completedAt === undefined ||
      (!refresh && Date.now() - cached.completedAt < 30_000))
  ) {
    return cached.pending;
  }
  const pending = contentUpdatesApi.check();
  const entry = { pending, completedAt: undefined as number | undefined };
  checks.set(user, entry);
  void pending.then(
    () => {
      entry.completedAt = Date.now();
    },
    () => {
      if (checks.get(user) === entry) checks.delete(user);
    },
  );
  return pending;
}

export function isContentUpgrade(status: UpdateStatus | null) {
  return Boolean(
    status?.latest &&
      (!status.installed_version ||
        status.latest.version.localeCompare(
          status.installed_version,
          undefined,
          {
            numeric: true,
          },
        ) > 0),
  );
}

export function loadContentChanges(status: UpdateStatus) {
  const version = status.latest?.version;
  if (!version || !isContentUpgrade(status)) return Promise.resolve(null);
  const cached = details.get(status);
  if (cached) return cached;
  const pending = (async () => {
    try {
      const changes = await contentUpdatesApi.changes(version);
      if (
        changes.from_version === status.installed_version &&
        changes.to_version === version &&
        Array.isArray(changes.items)
      ) {
        return changes;
      }
    } catch {
      // Older authorities support verified whole releases without a diff.
    }
    return null;
  })();
  details.set(status, pending);
  return pending;
}
