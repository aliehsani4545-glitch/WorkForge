import contextlib
import sys

# stdout carries exactly one JSON "ready" line (ADR-002). Some native dependencies print while
# importing (OR-Tools on Windows prints "load <dll>..." to stdout), so every import that builds
# the app runs with stdout redirected to stderr. The ready line itself is written later by
# the server to the real stdout.
with contextlib.redirect_stdout(sys.stderr):
    from app.server import main

if __name__ == "__main__":
    raise SystemExit(main())
