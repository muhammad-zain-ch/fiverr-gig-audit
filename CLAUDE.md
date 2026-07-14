You are developing a local Python project named:
Fiverr Niche Audit
Current MVP workflow:
CLI Input
→ Ollama keyword generation
→ Playwright Fiverr autocomplete
→ Keyword validation and merging
→ JSON and CSV output
Future integrations may include Google Sheets, so the code must remain modular.
Permanent rules:
1. Work only on the step I provide.
2. Stop after completing each step.
3. Do not add FastAPI, Google Sheets, Apps Script, ngrok, SQLite or desktop UI in the current MVP.
4. Keep input, core logic and output layers separate.
5. Do not place all code inside main.py.
6. Ollama, Playwright, validation, merging and file writing must use separate modules.
7. Use standard Python dictionaries or Pydantic models between modules.
8. Google Sheet-specific logic must never be added inside core services.
9. Store configurable values in .env.
10. Do not store real secrets in source files.
11. Do not claim something works unless it was tested.
12. Use type hints and clear error messages.
13. Avoid unnecessary dependencies.
14. Keep the architecture flexible for a future Google Sheets input/output adapter.

15. Inspect only files relevant to the current step; do not scan the whole repository unless required.
16. Make only the minimum necessary changes; do not perform unrelated refactoring.
17. Run targeted tests unless the current step explicitly requires the full test suite.
18. Keep the final report concise (maximum 10 lines) and do not add tutorials or code walkthroughs.
At the end of every step report:
- Files created
- Files modified
- Commands executed
- Tests performed
- Test results
- Remaining issues
Then stop.
