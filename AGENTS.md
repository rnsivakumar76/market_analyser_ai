# Project verification

- On Windows, use the repository-root `.venv/Scripts/python.exe` for backend tests. The separate `backend/.venv` has incompatible NumPy binary extensions on this workstation.
- From `backend`, run `../.venv/Scripts/python.exe -m pytest tests/app/test_live_execution.py tests/app/test_execution.py tests/app/test_automation.py tests/app/test_practice_broker.py tests/app/test_lambda_handler.py tests/domain -q` for trading automation and domain verification. Broker requests in these tests are mocked; this is not an OANDA integration test.
- From `frontend`, run `npm test -- --watch=false --browsers=ChromeHeadless` and `npm run build`. Tests use Angular zoneless change detection.
- From `infrastructure/terraform`, run `terraform validate -no-color`. Deploy only through the git pipeline, never by applying locally.
- The deployment pipeline selects the live account for read-only status and pins both `LIVE_TRADING_ENABLED` and `AUTO_PRACTICE_ENABLED` false. Live credentials reuse the existing `OANDA_ACCOUNT_ID` and `OANDA_API_TOKEN` GitHub secrets. `AUTOMATION_OWNER_ID` must match the exact signed-in subject, not an assumed email. Never include credential values in chat, source, logs, or browser storage.
- Live allocation is capped at SGD 1,000 by domain constants; non-SGD accounts are blocked rather than converted implicitly. Live risk percentages use allocation, not total NAV. Existing practice/legacy plans cannot be armed in live mode.
- Broker execution is restricted to the configured owner. Plans begin as drafts and live arming requires explicit real-money authorisation bound to the account ID. Never arm a plan or place an order as part of development verification.
