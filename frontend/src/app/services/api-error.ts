export function apiErrorMessage(error: { status?: number; error?: unknown }, action: string): string {
  const status = error.status;
  if (status !== undefined && status >= 200 && status < 300) return `${action}: the response could not be read as API JSON (HTTP ${status}). The proxy may have returned the app page instead of an API response.`;
  if (status === 0) return `${action}: the server could not be reached. Check your connection and retry.`;
  if (status === 401) return `${action}: your session has expired. Sign in again.`;
  if (status !== undefined && status >= 500) return `${action}: the backend failed (HTTP ${status}). Retry later; this does not by itself mean your broker credentials are missing.`;
  const body = error.error;
  if (body && typeof body === 'object' && 'detail' in body && typeof body.detail === 'string') return `${action}: ${body.detail}`;
  return `${action}${status ? ` (HTTP ${status})` : ''}. Refresh status and check the backend response before retrying.`;
}
