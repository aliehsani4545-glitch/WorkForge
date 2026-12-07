# Security policy

## Supported versions

Only the latest commit on `main` is maintained. WorkForge is a private, single-developer project; there is no
security support commitment or response-time guarantee.

## Reporting a vulnerability

Please report vulnerabilities **privately** through GitHub's "Report a vulnerability" (Security tab →
Advisories) on this repository. Do not open a public issue for a security problem, and do not include real
personal data in a report; a synthetic file that reproduces the problem is enough.

## Security model (summary)

- **Local only.** The Python backend binds `127.0.0.1` on a random port, requires a per-launch bearer token,
  rejects every request that carries an `Origin` header and checks `Host`. There is no remote API.
- **Renderer isolation.** The React renderer is sandboxed (context isolation, no Node integration, strict CSP
  `connect-src 'self'`), reaches the backend only through allow-listed, validated IPC, and cannot navigate,
  open windows or webviews, or receive permissions. Renderer requests outside the app's own protocol are cancelled.
- **No outbound network use.** No telemetry, analytics, crash reporting, auto-update or AI service. The backend
  has no network client.
- **Input is data.** Workbooks are opened without VBA (macros are never run), formulas are never evaluated,
  documents with DTDs are refused, archives are checked member by member (no absolute paths, no `..`, no links,
  size and compression-ratio limits), and imported review responses are parsed against a JSON Schema and never
  executed.
- **Source files are never written.** Exports always go to a new file chosen by the user.

## Known residual risks

See [docs/PUBLIC_RELEASE_SECURITY_AUDIT.md](docs/PUBLIC_RELEASE_SECURITY_AUDIT.md) for the full review. In short:

- Project data is stored **unencrypted** in SQLite under the user's profile.
- Builds are **not code-signed**; integrity is checked only against `SHA256SUMS.txt` by the installer.
- Two bundled Python dependencies have published advisories in code paths WorkForge does not use
  (protobuf `json_format` with nested `Any`; pyarrow Arrow-IPC-file reading). They are kept at the versions
  that load under Windows Smart App Control; see the audit for the reasoning.
- `defusedxml` is not used; workbook XML is parsed by the standard library (expat limits entity expansion and
  never fetches external entities).
