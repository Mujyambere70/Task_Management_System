# TaskFlow 1.5 verification

These are local results. The test data is fictional. No production database, microphone recording, personal transcript or private API key was used.

- [SQLite](sqlite.txt) and [PostgreSQL](postgresql.txt) contain the verbose discovery output. The real notification test needs PostgreSQL. The two file upgrade tests need SQLite.
- The full PostgreSQL run started before I added cleanup for temporary file streams and extra connections in the older tests. Its log includes resource warnings. I ran [the affected module](postgres-cleanup.txt) again after that change. The full SQLite rerun also includes the cleanup.
- [Route crawl](routes.txt) records the user ID, language, number of requests and number of cumulative errors. The roles are guest, member, workspace admin and site admin. The crawler restores the demo workspace before following internal links. It skips identity provider flows, logout, static files and off-site links.
- [Browser checks](browser.txt) cover generated notes, a subtitle file, duplicate detection, thread summaries and responsive layouts. [Light](axe-light.txt) and [dark](axe-dark.txt) scans use axe-core 4.10.2. The public pages use their normal public theme. The checks cover selected application states and automated WCAG rules. They do not certify every possible user input or screen reader experience.
- [Local HTTP](local-http.txt) includes the estimate results and server version. The report's references and page layout were checked separately in [report.txt](report.txt).
- [Bandit](bandit.json) covers the Python application, client, console and release tools. It excludes unit tests with known fixtures. The remaining four inline exceptions cover two published demo credentials, reproducible demo content and the HTTP client after its URL scheme check. [Pyflakes](pyflakes.txt) also includes tests.

Run the commands in the [project README](../../README.md#tests). Always use an empty disposable database for PostgreSQL tests.
