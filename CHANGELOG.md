# Changelog

## v1.1.0 (2026-12-29)

The server now keeps itself up to date.

- Install and update from PyPI. The client command is `uvx esoccer-battle-mcp@latest` in Claude
  Desktop, Claude Code and Codex. Every client start runs the newest release, and git is no longer
  needed on the computer.
- **If you installed an earlier version, change your client config once:** replace
  `uvx --from git+https://github.com/Jhanee01/esoccer-battle-mcp@v1.0.x esoccer-battle-mcp` with
  `uvx esoccer-battle-mcp@latest` (the arguments become just `"esoccer-battle-mcp@latest"`), then
  restart the client. After that you never have to update by hand. Your local data is kept.
- Schedule changes arrive without a release and without a restart. The server downloads the block
  schedule and the era log from the repository every hour, checks them, and reclassifies the stored
  matches when they changed. A file that fails the check is ignored.
- Several clients on one computer always use the same schedule: the newest copy is kept in the
  database, and every server process switches to it while running.
- `sync_status` shows which schedule revision is in use and when the repository was last checked.
- The first start after this update reclassifies the stored matches once.

## v1.0.3 (2026-12-23)

- Schedule update: since 2026-12-08 the Latest league (San Siro) starts turnus 3, 4, 7 and 8 one
  hour earlier (10:20, 12:30, 18:10 and 20:20). With the old schedule these blocks were stored
  without a turnus and a session, so queries filtered by turnus or session left them out. The
  server reclassifies the stored matches on the first start after the update.
- The era log has the change as a new event, so the tools warn when a query window crosses
  2026-12-08 at San Siro.

## v1.0.2 (2026-11-04)

- The server instructions now tell the assistant to answer only what was asked, using the numbers
  the tools return: no self-computed estimates or "expected" values, no extra tool calls, context
  or suggestions.

## v1.0.1 (2026-10-31)

- Fix: on Windows the schedule fingerprint did not match the one in the data snapshot, because git
  checks the schedule file out with different line endings there. The server then reclassified the
  whole history once after the first download. The fingerprint now ignores line endings.

## v1.0.0 (2026-10-31)

First public release.

- Collects Esoccer Battle 8 and 12 minute results from the public Battle API into a local SQLite
  database. History starts on 2025-11-11 (FC26), and the last two Battle days are refreshed every
  3 minutes.
- Venues: Stamford Bridge, Old Trafford, Wembley, San Siro and Bernabeu (8 min), Anfield and Etihad
  (12 min).
- Session and turnus come from the maintained block schedule. The era log starts with 8 dated events.
- 9 tools: `player_h2h`, `team_h2h`, `market_stats`, `player_form`, `query_matches`, `test_rule`,
  `export_matches`, `data_notes`, `sync_status`.
- On first start the server downloads a data snapshot (the `data-latest` release, refreshed every
  5 days). If that fails, it fetches the history from the API.
- `sync_status` and the tool notes tell you when a new version is out.
- Works with Claude Desktop, Claude Code and Codex.
