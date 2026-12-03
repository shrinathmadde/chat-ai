# AGENTS.md

Guide for AI coding agents working in this repository. Read this before touching code.
Every statement here was checked against the code; see §8 before adding to it.
Human-facing docs: [README.md](README.md) (install/config), [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md).

## 1. What this repo is

The stand-alone **web interface of Chat AI** (GWDG / SAIA) — a browser chat client for any
OpenAI-compatible API endpoint. It is one of three repos in the wider architecture:

| Repo | Contents |
| --- | --- |
| **this one** (`gwdg/chat-ai`) | web interface: `front` + `back` |
| `gwdg/saia-hub` | API gateway, SSH proxy |
| `gwdg/saia-hpc` | Slurm scheduler + HPC scripts |

Three services, no monorepo tooling — each has its own dependency file and is installed separately:

- **`front/`** — React 19 SPA, Vite 7, runs entirely in the user's browser. All chat data is local.
- **`back/`** — single-file Express 4 proxy (`back/service.mjs`). Per README it exists to
  hold the API key server-side and to prevent CORS errors in the user's browser.
- **`parser/`** — Python FastAPI service (`app.py`) for the radiology module's report pipeline,
  called only by `back`. `report_parser.py` splits a report into sections, `router.py` routes the
  dictation into them, `whole_report.py` holds the whole-report prompt, `chat_ai.py` calls the
  model. They started as copies from the research repo
  `umg-radiology-report-formatter`, but **this directory is the main code**: change them here.
  The `main()` command-line tools and `DATASET` paths in `report_parser.py` and `router.py` are
  leftovers from that repo.
  `/report` writes the report in one of two ways, chosen by `radiologyApproach` in `back.json`
  (read once at startup into `app.APPROACH`):
  **`whole`** — the default, also when the key is missing or unknown — makes one model call
  (`whole_report.write_report()`) that writes the complete report, Beurteilung included, from the
  previous report and the dictation. The prompt has the model paste a typed assessment
  verbatim and otherwise update the previous one in the same call; there is no second call.
  **The model sets every date; no code touches one.** It replaces the exam date in the title or
  `Vom …` line when the dictation names the current exam (`Aktuelle Bildgebung vom …`), puts the
  previous exam's date into the comparison sentence (`zuletzt vom …`) — the dictated
  `Vorbefund vom …`, else the previous report's title date — and recomputes the assessment's time
  interval or leaves it out. So the previous report goes through `rebase.strip_markdown()` and
  `strip_image_references()` only, not the whole `rebase()`: without those two steps the model kept
  the old markdown and image references, while `rebase_comparison_date()` missed reports without a
  title date or with `zuletzt` but no `vom`, and the model gets those right. The month counting is
  unstable between runs (7 vs 19 months for the same input). A code fence
  around the whole answer is stripped; an answer that was cut off or is empty is a 502. The
  `targets()` and `looks_unparsed()` guards are skipped on this path, since they protect only
  routing's sentence numbering.
  **The prompt text in `whole_report.py` is prompt v10 as tested** (deepseek-v4.1-flash-1017,
  thinking off, temperature 0) — **change it only with a re-test.** `test_whole_report.py` pins it
  by checksum, so a wording change fails there. Small rewordings flip single cases: adding the date
  rules alone made the model drop a dictated finding that needed a new section (`Axilla`).
  **`routing`** is the sentence-routing pipeline described in the rest of this bullet.
  `router.targets()` must never offer the Beurteilung to the model: `apply()` overwrites it with
  the assessment at the end, so anything routed there would silently vanish. Nor the
  `(Fußzeile)` section that `parse()` starts at a greeting or signature: without it the
  signature counted as assessment and was overwritten. Nor the `(Kopfzeile)`, which nobody
  dictates. It *does* offer the other main parts, `Technik` above all: radiologists dictate the
  technique too, and while the findings were the only addresses the `strict` enum in `schema()`
  allowed, such a sentence had nowhere legal to go and the model silently dropped it.
  `rebase.py` runs on the previous report first: in routing the whole `rebase()`, **before**
  `parse()` — never inside it, which must stay lossless; on the `whole` path only its markdown and
  image-reference steps. It deterministically fixes the sentences that describe the *previous examination*
  rather than the patient. The router cannot: the dictation does not contradict them, so by its
  own rules it leaves them alone, and two of the three are in parts it never sees.
  Series/image references (`(Serie 2/Bild 59)`) point into the previous exam's image stack; across
  the 15 real pairs in `report_pairs.csv` radiologists re-cited 20 of 21 with the new exam's
  numbers and carried one over, and 13 arrive in the dictation, so an inherited one is dropped and
  dictated ones are kept. Only the reference goes, not its parentheses: they often also hold a
  measurement (`(SAD 1,2 cm, Serie 5, Ima 88)`). The comparison date (`zuletzt vom …`) names what
  the *previous* report compared against, so the previous report's own date, read from the header
  section, takes its place — only when both are unambiguous, since a confidently wrong date is
  worse than a stale one the radiologist can see. Markdown decorations (`## Befund`,
  `**Abdomen:**`) are stripped because they hide headings from `TOP_LEVEL` and sentence ends from
  `SENTENCE_END`; strip only paired `**…**`, never a single `*`, which is content in
  `Gesamt-DLP von 885 mGy*cm`. The eval corpus is pseudonymised and has no comparison dates, so it
  cannot test that part — only live feedback can.
  `rebase.looks_unparsed()` guards `/report` on the routing path: a *single* section holding several paragraphs means
  the headings were not recognised, so sentence numbering runs across section boundaries and one
  named sentence can delete whole findings sections. This happened — a report pasted as markdown
  lost its entire `Skelett` section and the radiologist signed it off unnoticed. A short
  headingless report is one section on purpose and stays allowed.
  In routing the model never retypes the report: its sentences are numbered (`S1`, `S2`, … across all
  sections, `sentence_spans()`), the model names the ones the dictation makes untrue under a
  schema enum, and `apply()` takes those whole sentences out, all edits of a section in one pass.
  Quoting the sentences instead let a weaker model quote a whole section and so delete findings
  that still held. The model still types the dictated `text` itself; it is applied as returned.
  The radiologist's `instructions` (typed in the prompt box) reach both model calls through
  `routing_prompts()` / `assessment_prompts()`, which add the instructions block and one rule,
  `router.INSTRUCTIONS_RULE` (rule 7 of both prompts), saying they override the others; without them both
  prompts are byte-identical to the evaluated ones, which `test_pipeline.py` checks — keep it so.
  If instructions seem ignored, try another model: in a test qwen3-30b largely ignored a request
  to write the dictation out, deepseek-v4-flash followed it. A dictated assessment is still
  pasted in verbatim. On the `whole` path, `whole_report.prompts()` adds its own
  `INSTRUCTIONS_RULE` and instructions block; none of its test cases had instructions, so that
  part is untested.
  `edit_log` is stored with the message but never shown in the UI; on the `whole` path it is `[]`.
  Tests: `python test_pipeline.py` (routing), `python test_whole_report.py` (whole).
  `feedback_store.py` is the only place report text is written to disk: reports a radiologist
  shares for evaluation, in the SQLite file at `radiologyFeedbackPath` (see §4.8). Live files
  exist, so a new column goes into `SCHEMA` **and** `ADDED_COLUMNS`, which adds it to an old file
  on connect. Tests: `python test_feedback.py`.

## 2. Layout

```
front/src/
  Pages/          route-level screens (ChatPage.tsx is the app)
  Route/          PublicRoute.tsx — all routes
  components/     UI, grouped by screen area: Header/ Sidebar/ Conversation/ Prompt/ SettingsPanel/ Footer/ Others/
  modals/         ModalContext.jsx + BaseModal.jsx, then Alert/ Chat/ Help/ UserSettings/
  hooks/          use*.jsx|ts — data fetching, sync, attachments, send
  apis/           one file per upstream call (chatCompletions, generateTitle, getModelsData, ...)
  db/             Dexie (IndexedDB) schema + all conversation persistence
  Redux/          reducers/ + store/ — UI and user settings only (see §4.1)
  config/         getModelDefaults.jsx + models/<model-id>.json capability files
  i18n/           en.js, de.js
  utils/          sendMessage, conversationUtils, attachments, appContext, tabChangeSync
front/guide/      make-guide.mjs — builds the German user guide front/public/anleitung.pdf
back/service.mjs  POST /documents, GET /models, GET /user, POST /audio/speech,
                  POST /audio/transcriptions, POST /chat/completions, POST /radiology/report,
                  POST /radiology/feedback, DELETE /radiology/feedback/:id
parser/rebase.py  deterministic fixes to the previous report, before either approach (see §1)
parser/whole_report.py  the tested whole-report prompt (v10) and its one model call (see §1)
parser/app.py     POST /report (radiology report pipeline, 127.0.0.1:8082),
                  POST /feedback, DELETE /feedback/{id} (shared reports, feedback_store.py)
secrets/          front.json + back.json (gitignored; *.sample committed)
```

## 3. Setup and commands

**Config is mandatory before anything runs.** Copy the samples first:

```bash
cp secrets/front.json.sample secrets/front.json
cp secrets/back.json.sample  secrets/back.json   # put a real apiKey in this one
```

`front/vite.config.js` calls `process.exit(1)` if `secrets/front.json` is missing or unparseable —
a front end that refuses to boot is almost always this.

### Native (preferred while iterating)

```bash
cd back  && npm i && npm run start   # :8081
cd front && npm i && npm run dev     # :8080
cd parser && pip install -r requirements.txt && uvicorn app:app --port 8082   # radiology only
```

Both default `CONFIG_LOCATION` to `../secrets/<name>.json` and `path.resolve` it against the
**current working directory**, so run them from inside `front/` and `back/`, or set
`CONFIG_LOCATION` explicitly. The two services fail differently when the path is wrong: `front`
exits, while `back` only logs `Failed to read back.json. Using default values.` and keeps running
**with an empty `apiKey`** — so every upstream call comes back unauthorized. If requests are
rejected, check that log line first.

### Docker

```bash
docker compose build           # front, back and parser
docker compose up -d           # all three together
docker compose restart front   # picks up config/source changes; rebuild if deps changed
```

`front` and `back` keep `node_modules` in an anonymous volume (`- /usr/src/app/node_modules` in
`docker-compose.yml`) while the source is bind-mounted. A dependency added on the host is therefore
missing in the container — Vite shows `Failed to resolve import` — and compose reuses the old
volume when it recreates the container. After a dependency change run
`docker compose build front && docker compose up -d -V front` (`-V` renews anonymous volumes).

Each Dockerfile sets `ENV CONFIG_LOCATION=/run/secrets/{front,back}`, fed by the docker secrets
declared in `docker-compose.yml`; `parser` reads the `back` secret too. All services use
`network_mode: host`, so ports are as configured, and `parser` binds `127.0.0.1` so only `back`
on the same host can reach it. `front/entrypoint.sh` greps `"mode"` out of `front.json` and runs `npm run dev` for
`dev` or `npm run prod` for `prod`, and exits on any other value.

### Checks

```bash
cd front && npm run build    # vite build — works, ~6s
```

**`npm run lint` does not currently run.** The script invokes `eslint`, but neither `eslint` nor the
plugins `.eslintrc.cjs` extends are in `front/devDependencies`, so a clean `npm i` gives
`sh: eslint: command not found`. (`.eslintrc.cjs` is also the pre-flat-config format.) Don't put
lint in your verification loop until that is fixed, and don't report it as passing.

**There is no test suite for `front`/`back` and no CI.** `front` has no test script, `back`'s
`npm test` is `exit 1`, and `.github/` contains only issue templates. So the loop is: build +
exercise the change in a browser. A passing build is not evidence that behaviour works.
`parser/` has model-free checks: `cd parser && python test_pipeline.py && python test_feedback.py
&& python test_whole_report.py` (plain asserts, no pytest). `httpx` is not installed, so FastAPI's
`TestClient` can't be used; the tests call the route functions directly, and
`test_whole_report.py` swaps `app.ChatAI` for a fake client so no request leaves the machine.

The user guide `front/public/anleitung.pdf` (linked from the footer and the welcome dialog through
`config/guide.js`) is generated: with front, back and parser running, `cd front && node
guide/make-guide.mjs`. It drives headless Chrome through the app with a made-up report (one model
call) and finds buttons by their German labels, so after changing the radiology screens or their
`de.js` strings, rerun it and look at the PDF. The guide's text is `PAGES` in that script.

`npm i` can rewrite `package-lock.json`. Check `git status` afterwards and keep unrelated lockfile
churn out of your commit.

## 4. Architecture invariants

These are the things that are not guessable from the file tree.

### 4.1 Two stores, strictly separated

| Store | Holds | Where |
| --- | --- | --- |
| **Dexie / IndexedDB** (`app-conversations-db`) | conversations, messages, content items, files, folders | `front/src/db/` |
| **Redux + redux-persist** (localStorage) | `interface_settings`, `user_settings`, `last_conversation`, `migration_data` | `front/src/Redux/` |

`version` is in the root reducer but is not in the persist whitelist.

Redux is persisted with a `version` + `migrations` map (`Redux/store/migrations.jsx`), and only a
four-action whitelist is mirrored across tabs via `redux-state-sync`: `SET_ADV`, `RESET_ALL`,
`MIGRATE`, `SET_COUNT`. Adding a persisted key means adding it to `whitelist` **and**
`getDefaultState()` in `Redux/store/store.jsx`.

### 4.2 The conversation data flow

`ChatPage.tsx` holds the whole hydrated conversation in one `localState` object and passes
`localState` / `setLocalState` down the tree. `useSyncConversation` reconciles that object with
IndexedDB. Writes go through `updateConversation(id, data)` in `db/index.ts`, which:

- replaces title + settings + the **entire** message list in a single Dexie transaction, and
- enforces optimistic concurrency: unless `force` is passed it compares `data.lastModified`
  against the row in the DB and **returns `-1` without writing** on mismatch. `-1` means another
  tab changed this conversation, and surfaces as `modals/Chat/ConversationConflict.jsx`.

So: thread the `lastModified` you read through to the write, and handle `-1`.

The unsent draft is the **last user message** in `localState.messages` (`content[0]` = typed
text, `content[1..]` = attachments), so it is autosaved like any message. `updateConversation`
stores only `type`, `text` and `fileId` per content item — any other field is silently dropped.
Per-message data that must survive a reload goes in the message's `meta`, which is persisted and
never sent upstream. `<Prompt>` is not remounted on conversation switch, so component state in it
carries over to the next chat unless keyed by `localState.id`.

A user message with `meta.radiology.inputs` is answered by the report pipeline
(`apis/generateRadiologyReport.jsx`), not a chat completion: `sendMessage` checks the message
being sent, so retry takes the same path. Its `content[0].text` is only a readable copy of the
inputs, which is why its edit button is hidden. Text typed in the prompt box alongside the
inputs is sent as the model's instructions, kept in `meta.radiology.instructions`; attachments
are refused there, since the pipeline can't use them. So with `modules.radiology` the prompt
box's mic is not `MicButton` (which attaches audio) but `components/Others/DictationButton.jsx`,
the one mic for the page: it types the transcript into the text box that last had the cursor —
the prompt box or a report editor, registered through `hooks/useDictationTarget.js` — at its
cursor, and outlines that box while it records. Sending is blocked meanwhile, and the button is
keyed by conversation, so switching chats drops a running recording instead of letting it land
in another patient's chat. The input and feedback dialogs cover the page and keep their own mic. The assessment input is optional
(`REPORT_KINDS.assessment.optional`): without it, on the default `whole` path (§1) the one
model call updates the previous report's assessment itself; with `radiologyApproach: "routing"`
`parser/app.py` runs a second model call in parallel with the routing that does it
(`write_assessment`) and pastes it in place of `ASSESSMENT_SLOT`. Either way it returns
`assessment_generated`, kept in `meta.radiology` for the editor's check notice. The front end
is the same for both approaches. The answer is shown in
`MessageAssistant/ReportEditor.jsx`, edited in place in its `content[0].text`, with changes against
the baseline input highlighted by `utils/reportDiff.js`; `meta.radiology.generated` keeps the model's
version for "restore", and `model` / `reasoning` record what produced it, because the
conversation's model can change afterwards.

With `modules.radiologyFeedback`, `ReportFeedbackButton.jsx` under a report opens
`modals/Chat/ReportFeedbackModal.jsx`: thumbs up/down, one dictatable comment box, a
view of everything that will be stored, and a consent checkbox. Nothing is sent before the radiologist
ticks it and presses Send. The record id is a browser-generated UUID kept in
`meta.radiology.feedback` (`{ id, rating, comment, report }`, `report` = the text as
sent): sending again replaces the stored row, and the id is the only key to withdraw it, since nothing
about the user is stored. The general `FeedbackButtons` are hidden on reports, because they send the
conversation as a chat request to the upstream gateway. The report editor's highlight layer keeps
every piece of text alone in a `<span>`: loose text
nodes there get merged or wrapped by browser extensions (Grammarly), and React's next update then
throws `removeChild … not a child` and blanks the whole page.

Files attached to a radiology input (`modals/Chat/ReportInputModal.jsx`) are read in the browser by
`utils/reportFiles.js` — pdf.js (legacy build) for PDF, mammoth for `.docx`, `TextDecoder` for
`.txt` — and only their text is kept in the input. They deliberately do **not** go through
`apis/processFile.jsx` / `/documents`: that uploads the file and returns Markdown, while the
pipeline needs the report's own lines.

`ReportPdfButton.jsx` under a report downloads its `content[0].text` as a PDF, built in the browser
by `utils/reportPdf.js` (jsPDF), so nothing is sent. jsPDF's built-in fonts garble a whole line
that contains a character outside WinAnsi (`≤`, `≥`, `→`), so `assets/fonts/LiberationMono-Regular.ttf`
is embedded (fetched on the first export). It is monospaced on purpose: some reports align
measurement tables with spaces, and the editor shows them monospaced too.

Data is normalised across `conversations → messages → content_items`, with `files_meta` /
`files_data` holding attachment bytes keyed by `fileId`; `hydrateConversation()` joins them back
into the nested shape the UI uses. Raw table access (`db.messages`, `db.content_items`, …) appears
**only** inside `front/src/db/` — everywhere else uses the functions it exports.

### 4.3 Dexie migrations

`db/index.ts` is at **version 4**. A new *indexed* field needs a new `this.version(n).stores({...})`
block plus an `.upgrade()` that backfills existing rows — this is how `folderId` (v3) and
`hasFirstPrompt` (v4) were added. A field that is only stored and never queried needs **no**
version bump; Dexie keeps unindexed properties on the row as-is. Never edit an existing version
block: users have live databases.

### 4.4 "folder" in code == "topic" in the UI

v1.0.0 renamed this feature for user-facing copy only. The `folders` table, `folderId`, and every
`*Folder*` function keep the old name. Don't rename them, and don't introduce "topic" identifiers
inside `db/`. UI strings and i18n keys say topic.

### 4.5 Config reaches the front end through vite.config.js

`secrets/front.json` is read **at Vite startup** and hand-mapped into `process.env.VITE_*`:
`VITE_BACKEND_ENDPOINT`, `VITE_MODELS_ENDPOINT`, `VITE_USERDATA_ENDPOINT`,
`VITE_DEFAULT_SETTINGS`, `VITE_TITLE_GENERATION_MODEL`, `VITE_MEMORY_GENERATION_MODEL`,
`VITE_PROPOSAL_GENERATION_MODEL`, `VITE_ANNOUNCEMENT`, `VITE_DEFAULT_LANGUAGE`, `VITE_MODULE_*`.
`VITE_DEFAULT_LANGUAGE` (`language`) makes `i18n.jsx` skip browser detection and keep the user's
flag choice under its own localStorage key, `chat-ai-language`. Consequences: **a new
config key requires editing `front/vite.config.js` too**, and a config change requires a dev-server
restart. Read values via `import.meta.env.VITE_*`; they arrive as strings, hence the
`=== "true"` comparisons.

Feature modules are gated this way — `VITE_MODULE_TOOLS`, `VITE_MODULE_FEEDBACK`,
`VITE_MODULE_CHOICES`, `VITE_MODULE_RADIOLOGY`, `VITE_MODULE_RADIOLOGY_FEEDBACK`
(`modules.radiologyFeedback`), `VITE_MODULE_SPEECH` (JSON, with `model` and `voice`). A deployment can
switch these parts of the UI off, so new code in those areas must still behave with the flag off.

### 4.6 Model capabilities are data, not code

`front/src/config/models/<model-id>.json` is auto-globbed by `getModelDefaults.jsx` via
`import.meta.glob`, keyed on the filename. To give a model reasoning-effort support or other
per-model defaults, add or edit the JSON named exactly after the model id — no code change and no
registry to update.

### 4.7 Secrets

The API key is read only from `secrets/back.json`, by `back/service.mjs` and `parser/app.py`. `secrets/.gitignore`
ignores everything in that directory except itself, so real config files there are invisible to
git. Never move a key into front-end code or into a `.sample`.

### 4.8 The back service's responses can mislead you

Verified in `back/service.mjs`:

- **`/models` always returns HTTP 200**, even when the upstream rejects the request — the handler
  passes the upstream body on with `res.status(200)`, so an upstream `{"message":"Unauthorized"}`
  arrives as a 200. Check the response body, never the status.
- **Model access is limited only by `modelFilter: { whitelist, blacklist }` of ids in
  `back.json`**, decided by `isAllowedModel` on the id alone — whether a model is internal or
  external plays no part. It removes models from `/models`, and `requireAllowedModel` refuses
  `/chat/completions` and `/radiology/report` for any other model with a 403. The front end needs
  no flag: a conversation whose model is missing from the list falls back to the first listed model
  (`ModelSelectorWrapper.tsx`). The default, title, memory and proposal models from `front.json`
  must be allowed, or those calls fail. (The `openai-` / `claude` id rule in `/chat/completions`
  only decides whether tools can run on the server.)
- **If `apiKey` is empty, `Authorization` falls back to the `inference-id` request header** rather
  than erroring — that is how the deployed setup passes per-user credentials through.
- **`/user` returns a hard-coded `sample-user` placeholder unless an SSO proxy is in front.** It
  builds the user from the `oidc_claim_*` request headers only when `oidc_claim_uid` is present,
  so don't debug user/usage features against a local back end.
- **Access rules (`userFilter`, `adminUsers` in `back.json`) trust the `oidc_claim_*` headers
  blindly.** A middleware before every route returns 403 when a rule fails. This is only safe
  when the back end is reachable solely through the SSO proxy (`deploy/README.md`).
- **`/radiology/report` forwards to the `parser` service** at `radiologyServiceUrl` from
  `back.json`. It copies the request fields one by one, so a new field must be added there too.
  Which pipeline answers is `radiologyApproach` in `back.json` (`whole`, the default, or
  `routing`; §1). Only `parser` reads it, at startup, so after changing it restart `parser`, not
  `back`. Both answer `{report, edit_log, sections, usage, assessment_generated}`; with `whole`,
  `edit_log` and `sections` are `[]`. The front end reads `report`, `usage`, `edit_log` and
  `assessment_generated`, never `sections`. It returns 503 while that key is unset, and answers in one piece after up to many
  minutes — nothing is streamed — so a proxy in front of `back` needs a long timeout for it.
  `parser` uses `apiKey` from `back.json` and refuses requests when it is empty: the per-user
  `inference-id` fallback does not reach it. The thinking setting travels as `reasoning`, built by
  `config/getReasoningParams.jsx` exactly as for chat completions; without it the model uses its own
  default (thinking on for Qwen), which made reports 30–50× slower. With `modules.radiology`
  every model starts with thinking off (`defaultReasoningEffort` in that file, also used by the
  settings panel); the `reasoning_effort` in `config/models/*.json` applies only without the module.
  This needs the model's `config/models/<id>.json`: for a model without one `getReasoningParams`
  returns `{}`, so no thinking setting is sent and the model thinks by its own default
  (deepseek-v4.1-flash-1017 did: ~4900 instead of ~170 completion tokens per report). Check
  `reasoning` in the `/radiology/report` request body after adding a model.
- **`/radiology/feedback` stores patient data, so it has two switches.** `back` forwards it to
  `parser`, which returns 503 while `radiologyFeedbackPath` in `back.json` is empty. The button is
  shown only with `modules.radiologyFeedback` in `front.json`. A relative path resolves against
  `parser/` both natively and in Docker (bind mount), so use `data/...`: `parser/data/` is in
  `.gitignore` and `parser/.dockerignore`. The file is created `0600`, so in Docker it is root's
  and reading it on the host needs `sudo`.

## 5. Conventions

- **Gradual TypeScript.** `.jsx` and `.tsx` coexist. `front/tsconfig.json` is `strict: false`,
  `checkJs: false`, `allowJs: true`, `noEmit: true` — Vite does the emitting, so `tsc` is not part
  of any script. Shared types live in `db/dbTypes.ts` and `types/`.
- **Styling** is Tailwind **v4** via `@tailwindcss/vite`, but the theme still comes from
  `tailwind.config.js`, pulled in by `@config "../tailwind.config.js"` in `src/index.css`. The
  palette (`primary`, `bg_dark`, `bg_chat`, …), the `mobile` / `middle` / `desktop` breakpoints and
  the custom shadows are defined there.
- **Dark mode** is the `dark` class, toggled on `document.body` by `App.jsx` from
  `interface_settings.dark_mode` (`darkMode: "class"` in the Tailwind config). Style with `dark:`
  variants; the source of truth is that Redux flag, not the OS preference.
- **i18n:** user-facing strings go through `react-i18next` `t()`. `i18n/en.js` and `i18n/de.js`
  currently have identical top-level key sets — add every new key to **both**.
- **Modals** are opened through the `useModal()` hook from `modals/ModalContext.jsx` and built on
  `BaseModal.jsx`; that is the pattern every existing modal in the repo follows.
- **Upstream calls** each get their own file in `apis/`. Components, hooks and modals import them
  directly — there is no enforced layer between them.
- CONTRIBUTING.md asks that files and folders follow the structure of the existing ones; keep
  components in the folder of the screen area they belong to.

## 6. Git workflow

- **Branch off `dev` and open PRs into `dev`.** `beta` is for changes that need testing before
  they go into `dev`; `main` carries releases. Work branches use flat, dash-separated names — e.g.
  `feature-forms`, `fix-toolNaming`, `markdown-fixes`, `tools-ui`, `lib-major-openai-v6`.
  (CONTRIBUTING.md documents the fork → feature branch → PR flow for outside contributors.)
- Releases are manual: bump `version` in `front/package.json` — it is shown in the footer by
  `VersionDisplay.jsx` and stamped into exported conversations by `conversationUtils.js` — and add a
  `## Version: vX.Y.Z (DD.MM.YYYY)` block with a `Highlights:` list at the top of `CHANGELOG.md`. `back/package.json` is versioned independently and is not
  bumped in lockstep.
- Never commit `secrets/*.json`, `node_modules/` or `dist/`.

## 7. Before you finish

- [ ] `npm run build` clean in `front/` (there is no working lint — see §3)
- [ ] touched `parser/` → `python test_pipeline.py`, `python test_feedback.py` and
      `python test_whole_report.py` pass there
- [ ] new strings added to both `en.js` and `de.js`
- [ ] Dexie schema change → version bump + `.upgrade()` backfill, existing version blocks untouched
- [ ] new persisted Redux key → `whitelist` + `getDefaultState()` (+ a migration if the shape changed)
- [ ] new `front.json` key → mapped in `vite.config.js`
- [ ] touched a `VITE_MODULE_*` area → still correct with the module off
- [ ] conversation write → `lastModified` threaded through and `-1` handled
- [ ] behaviour exercised in a browser, not just compiled

## 8. Maintaining this file

This file is meant to grow. When you discover a constraint that cost you a debugging cycle — a
non-obvious invariant, a trap, a command that does not work the documented way — add it to the
matching section, briefly.

Two rules: **only write what you have verified in the code**, not what the structure suggests ought
to be true; and keep it to facts and rules — no task logs, no status updates, no changelog entries.
If something here turns out to be wrong, fix it rather than working around it.
