# Project verification

- On Windows, use the repository-root `.venv/Scripts/python.exe` for backend tests. The separate `backend/.venv` has incompatible NumPy binary extensions on this workstation.
- From `backend`, run `../.venv/Scripts/python.exe -m pytest tests/app/test_execution.py tests/app/test_automation.py tests/app/test_practice_broker.py tests/domain -q` for practice automation and domain verification. Broker requests in these tests are mocked; this is not an OANDA integration test.
- From `frontend`, run `npm test -- --watch=false --browsers=ChromeHeadless` and `npm run build`. Tests use Angular zoneless change detection.
- From `infrastructure/terraform`, run `terraform validate -no-color`. Deploy only through the git pipeline, never by applying locally.
- Practice automation is disabled by default. Deployment inputs are environment variables `AUTO_PRACTICE_ENABLED` (default false) and `AUTOMATION_OWNER_ID` in GitHub environment variables, plus `OANDA_PRACTICE_ACCOUNT_ID` and `OANDA_PRACTICE_API_TOKEN` in GitHub environment secrets. Never include credential values in chat, source, logs, or browser storage.
- Broker execution is restricted to the configured owner. Plans begin as drafts and require explicit practice authorisation to arm. Never arm a plan or place an order as part of development verification.
