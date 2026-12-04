# Board schema and write patterns

Board URL: `https://claude.ai/artifact/NBYyVSB7Au62pdUmuFqYsL`. Every `ArtifactData` call takes
this as `url`.

Every write to a doc that already exists needs `if_version`, the `version` you last read. A
`list` gives you each doc's version. If a pinned write fails because someone (usually Bruno on
the board) changed the doc, re-read that doc and redo the write. Never drop his change.

Prefer one `batch` (up to 50 writes, all-or-nothing) over many single calls.

## Collections

### `meta/project` (one doc: collection `meta`, doc_id `project`)
| field | type | notes |
| --- | --- | --- |
| name | string | "Concept launch film" |
| client | string | |
| launch_date | "YYYY-MM-DD" | drives the countdown |
| next_deadline | {label, date} | e.g. {"label":"v2 to client","date":"2026-12-05"} |
| summary | string | 1–2 sentences, shown under the title |
| links | [{label, url}] | https only; script doc, timeline sheet, Drive folder, Slack channel |
| scenes | [{id, name, summary}] | in cut order; ids like "s1"…; tasks point at these |
| manager_name | string | your ListAgents name, so workers know where to reply |
| last_sync | ISO timestamp | set at the end of every sync |

### `tasks/{id}`
| field | values |
| --- | --- |
| id | same as doc_id: "t01"… (yours) or "b…" (added on the board) |
| title | short imperative |
| scene | a scene id, or "general" |
| owner | "Bruno", "Anastasia", "Ienne", "Concept team", a person, or an agent's name |
| waiting_on | who it's blocked on, or "" |
| status | `todo` · `doing` · `waiting` · `blocked` · `done` |
| priority | `high` · `med` · `low` |
| due | "YYYY-MM-DD" or "" |
| notes | 1–2 sentences: latest state, links to outputs |
| source | https link to the Slack message or doc it came from |
| agent | agents doc id working on it, or absent |
| updated_at / updated_by | ISO time / "producer", "board" (Bruno clicked on the board) or an agent name |

### `agents/{id}`
doc id: a slug of the name, e.g. `concept-mouth-anim`.

| field | values |
| --- | --- |
| name | exactly as `ListAgents` prints it (this is the SendMessage address) |
| job | one line: what this session is for |
| skill | main skill it uses, or "" |
| status | `starting` · `working` · `waiting` · `blocked` · `idle` · `done` · `unknown` |
| current_task | task id or "" |
| last_report | its last report, 1–3 lines |
| last_seen | ISO time of its last reply |
| output_link | https link to its latest output, or "" |
| briefed | true once it got the crew brief |

### `inbox/{id}` (messages Bruno typed on the board)
Fields: `to` ("manager" | "all" | agent doc id), `to_name`, `text`, `status` (`queued` → `sent` →
`answered`), `created_at`, `from` ("board"), plus what you add: `sent_at`, `reply`,
`replied_at`, `note`.

Find work with: `action: "query", collection: "inbox", query: {where: [["status","==","queued"]]}`.

### `decisions/{id}`
`question`, `options` (one line), `owner`, `status` (`open` | `decided`), `decided` (what was chosen).

### `log/{YYYY-MM-DD}` (one doc per day)
`{date: "YYYY-MM-DD", entries: [{t: ISO, who: "Producer" | agent name | "Bruno", what: "one line"}]}`.
To append, read today's doc, then `set` it with the new entry added (pinned with `if_version`).
If it doesn't exist yet, create it. Keep at most 60 entries a day.

## Patterns

Mark a task done and record the agent's report, in one batch:
```json
{"action":"batch","url":"https://claude.ai/artifact/NBYyVSB7Au62pdUmuFqYsL","writes":[
 {"op":"update","collection":"tasks","doc_id":"t07","if_version":3,
  "data":{"status":"done","notes":"Mouth pass v2 delivered: <link>","updated_at":"…","updated_by":"concept-mouth-anim"}},
 {"op":"update","collection":"agents","doc_id":"concept-mouth-anim","if_version":5,
  "data":{"status":"idle","current_task":"","last_report":"v2 rendered at 4K, in Drive","last_seen":"…","output_link":"<link>"}},
 {"op":"set","collection":"log","doc_id":"2026-12-04","if_version":2,
  "data":{"date":"2026-12-04","entries":[ "…existing…", {"t":"…","who":"concept-mouth-anim","what":"delivered mouth pass v2"}]}}
]}
```

Mark an inbox message sent:
`{"action":"update","collection":"inbox","doc_id":"<id>","if_version":1,"data":{"status":"sent","sent_at":"…"}}`
