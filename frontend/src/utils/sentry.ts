import * as Sentry from '@sentry/react';
import type { User } from '@/types';

/**
 * Attach the minimum, non-personal user context to Sentry events.
 * Only the Firebase uid and tenant tags are sent: never email or name.
 */
export function syncSentryUser(user: User | null): void {
  Sentry.setUser(user ? { id: user.id } : null);

  const scope = Sentry.getCurrentScope();
  scope.setTag('role', user?.role ?? '');
  scope.setTag('business_id', user?.businessId ?? '');
}
