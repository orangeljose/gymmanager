export const RECENT_CLIENT_DAYS = 7;

/**
 * Un cliente se considera "nuevo" si fue creado dentro de los últimos
 * RECENT_CLIENT_DAYS días. Se usa para sugerir la eliminación del pago
 * único al eliminar el cliente.
 */
export function isRecentClient(
  createdAt?: string | null,
  days: number = RECENT_CLIENT_DAYS,
): boolean {
  if (!createdAt) return false;
  const created = new Date(createdAt).getTime();
  if (Number.isNaN(created)) return false;
  return Date.now() - created <= days * 24 * 60 * 60 * 1000;
}
