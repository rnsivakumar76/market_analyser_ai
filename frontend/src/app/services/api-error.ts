export function apiErrorMessage(error: { status?: number; error?: unknown }, action: string): string {
  const status = error.status;
  const body = error.error;
  const diagnostic = body && typeof body === 'object' && 'diagnostic_id' in body && typeof body.diagnostic_id === 'string' && /^[a-f0-9]{32}$/.test(body.diagnostic_id)
    ? ` Diagnostic reference: ${body.diagnostic_id}${'error_code' in body && typeof body.error_code === 'string' && /^[A-Z_]{1,80}$/.test(body.error_code) ? ` · ${body.error_code}` : ''}.` : '';
  let message: string;
  if (status !== undefined && status >= 200 && status < 300) message = `${action}: the response could not be read as API JSON (HTTP ${status}). The proxy may have returned the app page instead of an API response.`;
  else if (status === 0) message = `${action}: the server could not be reached. Check your connection and retry.`;
  else if (status === 401) message = `${action}: your session has expired. Sign in again.`;
  else if (status !== undefined && status >= 500) message = `${action}: the backend failed (HTTP ${status}). Retry later; this does not by itself mean your broker credentials are missing.`;
  else if (body && typeof body === 'object' && 'detail' in body && typeof body.detail === 'string') message = `${action}: ${body.detail}`;
  else message = `${action}${status ? ` (HTTP ${status})` : ''}. Refresh status and check the backend response before retrying.`;
  return message + diagnostic;
}
