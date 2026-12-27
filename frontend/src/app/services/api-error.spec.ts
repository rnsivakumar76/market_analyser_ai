import { apiErrorMessage } from './api-error';

describe('API error messages', () => {
  it('distinguishes a backend outage from missing account configuration', () => {
    expect(apiErrorMessage({ status: 502, error: 'Internal Server Error' }, 'Cannot verify automation status')).toContain('HTTP 502');
    expect(apiErrorMessage({ status: 502 }, 'Cannot verify automation status')).not.toContain('must be configured');
  });

  it('explains an HTTP 200 JSON parsing failure without showing raw HTML', () => {
    const message = apiErrorMessage({ status: 200, error: { text: '<html>app shell</html>' } }, 'Cannot verify automation status');
    expect(message).toContain('could not be read as API JSON');
    expect(message).toContain('proxy');
    expect(message).not.toContain('<html>');
  });

  it('shows actionable owner-access errors', () => {
    expect(apiErrorMessage({ status: 403, error: { detail: 'Practice execution is restricted to the configured account owner' } }, 'Cannot verify automation status')).toContain('configured account owner');
  });

  it('asks for sign-in when the app session expires', () => {
    expect(apiErrorMessage({ status: 401 }, 'Report generation failed')).toContain('Sign in again');
  });

  it('distinguishes an unreachable server', () => {
    expect(apiErrorMessage({ status: 0 }, 'Report generation failed')).toContain('could not be reached');
  });

  it('shows a validated diagnostic reference and stable failure code', () => {
    const reference = 'b'.repeat(32);
    const message = apiErrorMessage({ status: 422, error: { detail: 'Quote identity rejected', diagnostic_id: reference, error_code: 'QUOTE_IDENTITY_FAILED' } }, 'Cannot enable plan');
    expect(message).toContain('Quote identity rejected');
    expect(message).toContain(reference);
    expect(message).toContain('QUOTE_IDENTITY_FAILED');
  });

  it('does not echo arbitrary diagnostic metadata or malformed references', () => {
    const message = apiErrorMessage({ status: 500, error: { diagnostic_id: 'private-payload', error_code: 'private-payload' } }, 'Cannot enable plan');
    expect(message).not.toContain('private-payload');
  });

  it('does not display raw server tracebacks', () => {
    expect(apiErrorMessage({ status: 500, error: { detail: 'Traceback: private internal data' } }, 'Report generation failed')).not.toContain('private internal');
  });
});
