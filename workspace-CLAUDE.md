# ~/git/ai — Private AI Cluster Workspace

This directory holds the projects that together implement a self-hosted, multi-node AI cluster:
a wire-protocol router with RAG and MCP tool support, the MCP libraries it's built on, an
autonomous coding agent, a document-ingestion pipeline, and a GPU-accelerated reranker. Each
project has its own detailed `CLAUDE.md` — this file is the map connecting them.
An illustrated architecture overview (hosts, request/routing flow, RAG, build dependencies,
config, deploys) is `cluster-build/docs/private-ai-cluster.html`; keep it in step with this file.

**This file is not in git — keep a copy in cluster-build.** `~/git/ai` itself is not a repository,
so whenever this file changes, copy it to `cluster-build/workspace-CLAUDE.md` in the same step
(`cp ~/git/ai/CLAUDE.md ~/git/ai/cluster-build/workspace-CLAUDE.md`) so it is committed with
cluster-build. The copy is named `workspace-CLAUDE.md`, not `CLAUDE.md`, so Claude Code doesn't load
it a second time when working in cluster-build. To restore: copy it back to `~/git/ai/CLAUDE.md`.

## Projects at a glance

| Project | What it is | Type |
|---|---|---|
| [mcp-api](mcp-api/README.md) | Framework-free tool model: `ToolDefinition`, `ToolParameter` (typed), `ToolExecutor`, `ToolErrors` | Java lib `net.blantz:mcp-api:1.0.3-SNAPSHOT` (1.0.2 on Maven Central, Java 17+) |
| [mcpclient](mcpclient/CLAUDE.md) | MCP client library — connects to external MCP servers (stdio/HTTP), aggregates tools | Java lib `net.blantz:mcpclient:2.0.1-SNAPSHOT` |
| [mcpserver](mcpserver/CLAUDE.md) | MCP server library — Streamable HTTP + stdio transport, JSON-RPC 2.0 | Java lib `net.blantz:mcpserver:2.1.3-SNAPSHOT` (2.1.2 on Maven Central, Java 17+) |
| [rag-common](rag-common/README.md) | Qdrant RAG contract shared by writer and reader: payload keys, embedding model + splitter, payload decoder, searcher, collection check; since ingest-watcher#12 any number of declared collections (`CollectionSpec`: the name readers search as an alias, version, embedding model, dimension, chunking; `documents` is the default), `CollectionSearcher` for a declared collection through its alias, and `QueryEmbedder`, which embeds a question as a query (Qwen3's `Instruct: ...\nQuery: ` line) and never a chunk | Java lib `net.blantz:rag-common:1.0.1-SNAPSHOT` |
| [cloud-chat](cloud-chat/README.md) | Framework-free chat clients: OpenAI-compatible `/chat/completions` and Anthropic Messages (`CloudChatProvider`, `CloudChatRequest`, `ChatTurn`, `CloudHttp`) | Java lib `net.blantz:cloud-chat:1.0.1-SNAPSHOT` |
| [app-commons](app-commons/README.md) | What the small public apps share (cluster-build#49): `Makers` (a browser key, no accounts), `HomeNetwork`, `AddressLimiter`, `GuardedFetcher` (public links only, the checked address is the one connected to; the router's `fetch_page` and image sources use it too, Ai-router#42), `ArtPainter` (the router's `/v1/images/art`), `Uploads` (pictures read within a memory limit), `Words.clean` (drops format and control characters), what opens Music Maker and Poster Maker to the outside for demonstrations only (`Retention`, `DemoMark`, `DailyBudget`, `ProofOfWork`; app-commons#1), `Library` and `ArticleTitles` (the wiki articles in Qdrant that Word Search and Trivia Quiz draw on), and test fixtures (`TestNet`, `DirectExecutorService`); a new app builds on it, not on a copy of another app | Java lib `net.blantz:app-commons:1.0.0-SNAPSHOT` |
| [frontend-protocols](frontend-protocols/CLAUDE.md) | Wire-format protocol library — Anthropic/OpenAI/Ollama/Gemini translation | Java lib `net.blantz:frontend-protocols:3.3.2-SNAPSHOT` |
| [mcpsample](mcpsample/CLAUDE.md) | Reference MCP server (weather tool); bundled into Ai-router | Java app |
| [Ai-router](Ai-router/CLAUDE.md) | The router — routes all AI client traffic to cluster nodes, RAG, MCP tools, skills, plugins; the read-only MCP tool `search_reference` and `GET /api/reference/search` (home network only) search the declared collection `reference` (language references and release notes), asked for by name only: chat does not retrieve from it by itself, and when the collection is not declared, not there yet, empty or out of reach the answer says so and `documents` is never searched instead (ingest-watcher#12) | Java app (Spring Boot) |
| [git-agent](git-agent/CLAUDE.md) | Autonomous coding agent exposed as MCP tools | Java app (Spring Boot, port 8082) |
| [ingest-watcher](ingest-watcher/CLAUDE.md) | Parses + embeds + upserts documents into Qdrant for RAG; every source goes to the default collection (`documents_v4`, read as `documents`) unless `cluster.rag.sources.<source>` maps it to a declared collection (`cluster.rag.collections.<name>.*` in `cluster.properties`, with the same lines in its `application.properties` as the jar's fallback): `reference` (`reference_v1`, Qwen3-Embedding-0.6B through the reranker's `/embed`) holds the language references and release notes, nine weekly mirrors (OpenJDK JEPs and JDK feature lists, Python's What's New and the PEPs, MDN's JavaScript reference, the finished ECMAScript proposals, react.dev and React's changelog, Node.js changelogs); it refuses to start on a source mapped to an undeclared collection or a collection with other vector settings, and a file whose embedding service is down waits and is retried (ingest-watcher#12) | Java app (Spring Boot) |
| [spock](spock/README.md) | Chat web app (React) + saved-conversation API; talks to the router's OpenAI API. Coding: file attachments, side-by-side diffs, projects (repo + branch read through git-agent via the router's `/mcp`), "Apply to branch" (git-agent `git_apply_files`, which opens a pull request), a list of git-agent's pull requests with Revise and Close (`git_list_pulls`, `revise_pr`, `git_close_pull`); dictation (`/api/stt` WebSocket to stt-serve); also served at `https://www.blantz.net/spock/` (signed in; relative paths, the router at `/router/v1/` there), with conversations kept per signed-in name (`X-Remote-User`, `conversations.owner=brian` for the LAN) since 2026-12-13; a container on `mini2` since 2026-12-31, dictation off (its microphone hidden) until stt-serve is opened to the LAN, ai/spock#21 | Java app (Spring Boot, port 8083) |
| [mealie-helper](mealie-helper/README.md) | Recipe Helper page + API: recipes from videos (yt-dlp, Whisper, vision), websites or a description into Mealie; was the router's `/mealie`; since 2026-12-29 also a page behind a sign-in handed over by a Share shortcut (`/api/import-page`: Mealie's scraper on the HTML, then the page's embedded schema.org Recipe, then the text through the model; the page's "Chef notes" kept as notes), a PDF (`/api/import-pdf`) and a video shared from an app such as Facebook (`/api/transcribe-url` takes the shared text and finds the link); the README has the shortcut steps for iPhone, iPad and Mac; its recipes are written by `brainiac` through the router's Ollama pass-through (`OllamaChat`), not a chat route | Java app (Spring Boot, port 8084) |
| [music-maker](music-maker/README.md) | Music Maker page + API: a few questions about someone (names, occasion, how you met, style, voice, tone) become a song; lyrics from the router's `brainiac` (through the Ollama pass-through since 2026-12-29, `OllamaChat`), music from the router's `/v1/audio/music` (ACE-Step 1.5 on the 64 GB Studio, `cluster-build/ops/music`; the router unloads that Studio's coder model meanwhile); new 2026-12-04, in Forgejo and CI and under launchd (`net.blantz.music-maker`) since 2026-12-05; song covers and slideshows (your photos or painted pictures, any audio file, MP4 export) with pictures from the router's `/v1/images/art` (art server on the 64 GB Studio since 2026-12-13, `cluster-build/ops/art`; the router unloads that Studio's planning and coding models meanwhile), built 2026-12-11; since 2026-12-13 a landing page, a three-question slideshow form (a recording from a file or a public link), gift pages, and public without a sign-in, linked everywhere as `https://www.blantz.net/demo/music/` since 2026-12-25 (the home page, the READMEs, gift and slideshow links; the plain `/music/` still answers): everyone sees everything, only its maker renames or deletes a song or slideshow (`Makers`: a browser key, no accounts; a direct request from the home network may change anything; 10 per maker, 100 overall); since 2026-12-14 a song's lyrics as a picture to print, set in a heart or wound like a record (`LyricsPicture`, drawn in Java2D when asked for, no model) | Java app (Spring Boot, port 8085) |
| [poster-maker](poster-maker/README.md) | Poster Maker page + API: a photo of one person or a few, a pet, or both, a kind of poster and a title become a poster (the maker says how many people and which animals, dog, cat, bird or other, are in it, since the painter drops an animal it isn't told about; animals since 2026-12-14); the picture from the router's `/v1/images/art` kind `poster` (FLUX.2 klein 4B on the 64 GB Studio's art server, painted from the photo, which is never kept), the words lettered by the app itself (`Lettering`, Java2D) since picture models can't spell small text; new 2026-12-13; since 2026-12-14 a three-step wizard (photo, kind of poster, words), public at `https://www.blantz.net/posters/` without a sign-in, and Music Maker's ownership (`Makers`: a browser key, only a poster's maker changes or deletes it, the home network may change anything; 10 kept and 2 in line per maker); since 2026-12-14 also other kinds of picture besides posters (painted portrait, watercolour portrait with its words under it, mug shot, postcard, old photograph, another age: painted the same way; black and white, negative, unfinished puzzle: made in the app itself by `Effects`, where the kept picture is the photo with the effect; a photo booth strip of four paintings and "Through the years", the photo beside three older paintings, put together by `Montage`; colour by number, a flat cartoon painting cut by `ColourByNumber` into a page of numbered areas with a legend of crayons, its answer made from the kept painting when asked for) and a photo from a public link (app-commons' `GuardedFetcher`, public addresses only); since 2026-12-29 a `FrontDoor` filter ahead of everything (oversized, keyless or proofless uploads refused early, four uploads at once, `nosniff` and no framing, `/actuator` 404 to a proxied request; README "The front door") | Java app (Spring Boot, port 8087) |
| [word-search](word-search/README.md) | Word Search page + API: pick a world (Star Trek, Star Wars, Marvel, the Arrowverse) and a level, and get a word search to solve on the page or print; the words are the titles of that `source`'s biggest articles in Qdrant's `documents` (a facet on `path`, most chunks first; no model writes them), with real people and episodes left out by their first chunk, and the puzzle is drawn in code from a seed, so its address brings it back; new 2026-12-14, in Forgejo and CI and under launchd (`net.blantz.word-search`) the same day | Java app (Spring Boot, port 8089) |
| [maze-maker](maze-maker/README.md) | Maze Maker page + API: pick a level and get a maze to solve on the page (drag along the passages or use the arrow keys) or print; drawn in code from a level and a seed, so its address brings it back, with no model and no other service (Easy 12 × 12 depth first, Medium 20 × 20 Wilson's, Hard 30 × 30 Kruskal's with 30 walls taken down for loops); new 2026-12-14, deployed under launchd the same day | Java app (Spring Boot, port 8092) |
| [bible](bible/README.md) | Bible page + API: a verse of the day (picked once a day by a `@Scheduled` job at 00:05 from about 2,750 verses that can stand alone, the date itself choosing; other days by `?date=`) and a search in one box: a reference is looked up, words in quotes are found exactly, anything else is searched by words and by meaning in the King James wording and the World English Bible, merged; stories known by name (`names.tsv`) and a subject's chosen passages (`topics.tsv`) come first; every result is the text itself, no model writes anything; the text is Qdrant's `bible` (45,771 points, two 1024-dim Qwen3-Embedding-0.6B vectors each, filled by `load/load_bible.py`), a question's vector comes from the reranker's `/embed`, and without it a question is searched by its words alone; recent answers are kept an hour and one address searches 30 times a minute (bible#1); new 2026-12-14, in Forgejo and CI and under launchd (`net.blantz.bible`) the same day | Java app (Spring Boot, port 8093) |
| [spot-the-difference](spot-the-difference/README.md) | Spot the Difference page + API: two pictures that look the same with a few things changed in the second, to solve on the page (tap a difference to ring it) or print; a new puzzle every day (`Daily`, a `@Scheduled` check every five minutes paints today's when it is missing, the date choosing one of 38 scenes (eight until 2026-12-25) and the level; the newest 60 days kept); the scene is painted once through the router's `/v1/images/art` kind `slide`, each change repaints it with kind `poster` (FLUX.2 klein 4B on the 64 GB Studio's art server), and only the patches that differ are pasted into a copy of the scene (`Differences`, `Assembly`), so the rest is the same pixel for pixel; a puzzle takes 3 to 8 minutes, so making one on demand and deleting are for the home network only (a request without `X-Forwarded-For`); new 2026-12-14, in Forgejo and CI, under launchd (`net.blantz.spot-the-difference`) and public at `https://www.blantz.net/spot/` since 2026-12-15 | Java app (Spring Boot, port 8094) |
| [trivia-quiz](trivia-quiz/README.md) | Trivia Quiz page + API (cluster-build#54): pick a world (Star Trek, Star Wars, Marvel, the Arrowverse) and a level, and get a multiple-choice quiz to answer on the page or print; a quiz is drawn in code from a seed, so its address brings it back, and playing asks no model and no other service. The questions are written ahead of time, one file per world in the repo (`questions/<topic>.json`): each is about one of the world's biggest articles in Qdrant's `documents` and its answer is the article's name, so the wrong answers are other articles of the same kind; the brainiac model writes a question from the article's opening chunks, and it is kept only if it doesn't give its answer away, its supporting sentence is in the text word for word, and the fast model, given the text and the question, answers with the article's name (`WriteQuestionsLiveTest`, through the router's Ollama gateway); new 2026-12-15, in Forgejo and CI, under launchd (`net.blantz.trivia-quiz`) and public at `https://www.blantz.net/trivia/` since 2026-12-16 | Java app (Spring Boot, port 8098) |
| [java-tips](java-tips/README.md) | Java Tips page + API (cluster-build#67): one Java tip a day for LinkedIn. A morning job suggests a topic from a curated pool (82 topics in five templates, plus the topics the brainiac model proposes weekly or on request, which you accept or reject; never one already vetoed, dropped or made; "too basic" in recent veto reasons raises the level); on the app page you accept or veto it (a veto gets the next suggestion at once), the brainiac model writes a before/after poster, the code is compiled in-process on Java 27 (`--enable-preview` for a preview tip, marked on the poster; Spring code is not compiled), the fast model checks every claim, and the poster is lettered in Java2D; veto the poster to redraw or drop it, then post it yourself and mark it posted. Home network only (`HomeNetwork.direct`); models through the router's Ollama gateway; first slice 2026-12-18, local only: not yet deployed, no port in `cluster.properties` (default 8100) | Java app (Spring Boot, port 8100) |
| [who-am-i](who-am-i/README.md) | Who Am I? page + API (cluster-build#77): pick a world (Star Trek, Star Wars, Marvel, the Arrowverse) and a level, and guess each character of a round from five clues in its own voice, the hardest first; a wrong guess or "Next clue" shows the next, and the fewer clues a right guess needs, the more points (5 down to 1). A round is drawn in code from a seed, so its address brings it back, and playing asks no model and no other service. The clues are written ahead of time, one file per world in the repo (`riddles/<topic>.json`), on Trivia Quiz's pattern: the brainiac model writes five clues from the opening chunks of one of the world's biggest articles that is about a character, and they are kept only if no clue uses a word of the name, the fact shown afterwards is in the text word for word, and the fast model, given the text and the clues, names the character (`WriteRiddlesLiveTest`, through the router's Ollama gateway); new 2026-12-21, in Forgejo and CI, a container on `mini1` and public at `https://www.blantz.net/whoami/` the same day | Java app (Spring Boot, port 8101) |
| [job-finder](job-finder/README.md) | Job Finder page + API (cluster-build#78): postings from the careers boards of chosen companies (`boards.tsv` in its data directory; readers for Greenhouse, Lever, Ashby and Workday, each the platform's public job-board API), kept one file per board and known by board and id, read once a day (05:30) or from the page, a failing board left alone 1, 2, 4, then 7 days; a profile (a résumé pasted or from a PDF or text file, and filters on place, remote and title words) and the open postings that pass ordered by shared words (BM25) and by meaning (vectors from the reranker's `/embed`, one per posting, kept), the two orders fused by reciprocal rank; without the embedding service the words alone decide. the best of that order graded by the brainiac model against the résumé (each requirement met, partly or missing, with evidence that must be in the résumé word for word), and your own good/bad word on postings measuring each order; an opened posting can be handed to Resume Tailor (`Tailor`, `job-finder.tailor.*`), which fits the résumé to it and gives a PDF and a Word file. Home network only (`HomeNetwork.proxied`); new 2026-12-24, in Forgejo (`ai/job-finder`) and CI, a container on `mini1` the same day, no GitHub mirror yet | Java app (Spring Boot, port 8102) |
| [java-runner](java-runner/README.md) | Java Runner page + API (cluster-build#111): a pasted Java snippet compiled and run on Java 8, 11, 17, 21, 25 and 27 side by side, with a permanent link to the stored result and the differences between versions marked; each request runs in a throwaway Tart VM cloned from its own image `java-runner-sandbox` (`deploy/sandbox`; Corretto through SDKMAN inside the image, never on the host) with no network, one read-only folder holding the snippet, and limits on time, memory, processes and output; a class with `@Benchmark` runs JMH in interleaved rounds (one JVM per version per round, shuffled) and the app pools the iterations with JMH's own error, calling a difference real only when the ranges do not overlap. Home network only; new 2027-01-01, in Forgejo and CI with a public GitHub mirror, local on defiant, not deployed; not fit to be public yet (README "Before this is public") | Java app (Spring Boot, port 8103) |
| [code-quiz](code-quiz/README.md) | Code Quiz page + API (cluster-build#118): pick a language (Java, Python, JavaScript, React), a version, a level and a length (10, 25 or 50) and get a quiz to answer on the page or print; a quiz is drawn in code from a seed, so its address brings it back, and playing asks no model and no other service. Every question about what code does was run ahead of time on the versions it names and carries that check record, from which the versions it is asked for follow (Java on JDK 8, 17, 21, 25 and 27; Python on 3.9 and 3.14; JavaScript on Node 25, asked by ECMAScript edition, which is sourced from the specification's history; React has sourced reading questions only until it can be run); after every answer, right or wrong, the page explains why the correct answer is correct and shows the real output; weak topics are remembered by browser key (`Makers`); questions in `questions/<language>.json`, written in `candidates/` and checked by `CheckQuestionsLiveTest` with a local runner for the author's own snippets; new 2027-01-01, in Forgejo and CI with a public GitHub mirror; a container on `mini1` and public at `https://www.blantz.net/codequiz/` the same day (its Prometheus targets are not installed on mini3 yet) | Java app (Spring Boot, port 8104) |
| [blantz-marketplace](blantz-marketplace/README.md) | Claude Code plugin marketplace (cluster-build#108), named `blantz`: nine Java skills, each a plugin of its own (`kill-mutants`, `flaky-test`, `ci-triage`, `api-compat`, `cve-reachability`, `concurrency-review`, `gradle-doctor`, `upgrade-rewrite`, and `modernize-java`, which exists only here: it brings a repo's code up to the Java version it builds with, from a catalogue of what each release made final and a read-only audit, and is what how-old builds with), and the bundle `java-skills`, which lists the nine as dependencies; the first eight are general forms of the skills in `cluster-build/skills` (Gradle and Maven, a project folder in place of a repo name; environment settings restore this cluster's paths); `tools/check.sh` validates the manifests, lints and runs every test. Apache-2.0, unlike the cluster repos; new 2027-01-01, Forgejo `ai/blantz-marketplace` with a public GitHub mirror `blantz777/blantz-marketplace`; not in cluster-build's CI lists; our own sessions still load the originals through `~/.claude/skills` | Claude Code plugins (Python scripts) |
| [agent-update](agent-update/README.md) | Tells a coding agent what changed in a Java project's libraries since its model's training cutoff (cluster-build#110): for a Gradle or Maven project or a list of coordinates, and a cutoff date or a model whose publisher states one (`model-cutoffs.tsv`), it finds each library's newest release on or before the cutoff (Maven Central's dates), compares its public API with the version in use (a copy of api-compat-mcp's engine, so Java 24+), and writes a briefing in Markdown and JSON ordered by what the project already refers to and cut to a token budget. One self-contained jar: a command line and an MCP server over stdio (`briefing`, `changes_since`, `model_cutoffs`, all read-only), and a Claude Code plugin whose session-start hook prints a cached briefing (its background refresh is opt-in). Version one asks no model. Apache-2.0; new 2027-01-01, Forgejo `ai/agent-update` with a public GitHub mirror; its own check (`ci/check.sh`), no CI workflow yet | Java app (plain Java 24 bytecode; stdio) |
| [forgejo-mcp](forgejo-mcp/README.md) | MCP server for Forgejo (cluster-build#86), meant for use outside the cluster too: 79 tools in 7 sets (repos, issues, pulls, actions, releases, account, projects) over stdio or Streamable HTTP, built on mcpserver; a read-only mode, deleting tools off unless asked for, every tool's effect reported as MCP annotations (`ToolEffect` in mcp-api); project boards through Forgejo 18's Project API (list, create, change, delete, add an issue, list a board's issues; no columns yet upstream), tried on the 18.0 test build; new 2026-12-22; Apache-2.0, unlike the cluster repos (since 2026-12-24); on Forgejo as `ai/forgejo-mcp` (moved from the `blantz` organization 2026-12-24) with a public GitHub mirror `blantz777/forgejo-mcp`; `v0.1.0` released 2026-12-24 (the jar on the GitHub release page); in CI and cluster-build's lists since 2026-12-23; its build is self-contained (no `build-logic`; libraries from Maven Central), so a plain clone builds; runs on Java 17+; not deployed anywhere | Java app (Spring Boot; stdio, or HTTP port 8105) |
| [pit-mcp](pit-mcp/README.md) | MCP server for PIT mutation testing (cluster-build#80), a public project of its own, not part of the cluster: one self-contained jar over stdio, no Spring and none of our libraries (official MCP Java SDK). Tools `pit_run` (changed classes, named classes or all, on a scratch copy; the project needs no PIT plugin), `pit_check` (compile and run the tests, no mutation), `pit_status`, `pit_survivors`, `pit_explain` (the changed line, the exact case that tells the two apart, the tests that run it and still pass), `pit_accept` and `pit_ledger` (`pit-accepted.tsv` in the project, its own ledger, not `ops/mutation/equivalent`), `pit_gate`; prompt `kill_survivors`. Maven and Gradle, JUnit 5 and 6; PIT is fetched by the project's own build, never bundled. Apache-2.0, unlike the cluster repos. Forgejo `ai/pit-mcp` (moved from the `blantz` org 2026-12-24) with a GitHub mirror `blantz777/pit-mcp`, private until it goes public; its own CI (`ci/check.sh`, not cluster-build's lists); `v0.1.0-beta.1` and `v0.1.0-beta.2` released 2026-12-23 as pre-releases (the jar and its checksum on the GitHub release pages, and on Forgejo's since 2026-12-31). Never use its `inPlace` on a `~/git/ai` checkout | Java app (plain Java 17 bytecode; stdio) |
| [apache-mcp](apache-mcp/README.md) | MCP server for the Apache HTTP Server (cluster-build#85), to run on a web server's own host: one self-contained jar over stdio (usually started over ssh), no Spring and none of our libraries (official MCP Java SDK), on pit-mcp's pattern. Fifteen read-only tools: `apache_info`, `apache_vhosts`, `apache_modules`, `apache_config_files`, `apache_directives` (what applies to a host and path, by kind, with file and line; its own parser of the configuration files), `apache_configtest` (`httpd -t`, or the configuration on disk plus a proposed text, with the paths of that text the site already has; this is how a snippet from `cluster-build/ops/apache/` is checked before it is installed), `apache_status` (mod_status), `apache_logs`, `apache_error_log` and `apache_access_log` (addresses masked, query strings cut, 500 lines at most, only logs the configuration names, no symbolic links; `since` reads rotated and gzipped copies; `summary` counts), `apache_certificates` (days until each site's certificate expires), `apache_backends` (whether each proxied backend accepts a connection), `apache_probe` (`APACHE_PROBE_URL`), `apache_diagnose` (all of it in one call, what needs attention first) and `apache_doctor` (the setup check, also `java -jar apache-mcp.jar doctor`: what the account cannot reach and the command that opens it); `apache_reload` only with `APACHE_ALLOW_RELOAD=true`, with a dry run and the site fetched before and after. Apache-2.0 since 2026-12-24 (v0.1.0 and v0.2.0 went out as GPL-3.0-or-later; v0.2.1 is the first under the new licence), unlike the cluster repos. Port mode (`apache-mcp serve`, since v0.2.0): the same tools over Streamable HTTP on 127.0.0.1:8642 only (the JDK's own HTTP server, stateless, one JSON body per request), for httpd to pass on over TLS; every request needs the token in `/etc/apache-mcp/token`, a host name the server goes by and no `Origin` unless allowed; each call is a line on standard error; the packages carry `apache-mcp.service`, switched off. New 2026-12-23; Forgejo `ai/apache-mcp` (moved from the `blantz` org 2026-12-24) with a GitHub mirror `blantz777/apache-mcp` (public) since the same day; its own CI (`ci/check.sh`, not cluster-build's lists); `./gradlew packages` also builds an RPM and a DEB (launcher `/usr/bin/apache-mcp`, settings `/etc/apache-mcp/apache-mcp.conf`, account `apachemcp`; built 2026-12-23, never installed anywhere); `v0.1.0` and `v0.2.0` (port mode) released 2026-12-23, `v0.2.1` (the first under Apache-2.0) 2026-12-24 (tags on Forgejo and GitHub; the jar, RPM, DEB and checksums on both release pages); not installed on www.blantz.net (the user's call) | Java app (plain Java 17 bytecode; stdio, or HTTP on loopback port 8642) |
| [api-compat-mcp](api-compat-mcp/README.md) | MCP server for Java API compatibility (cluster-build#81): the `api-compat` skill as tools, so git-agent can check a library change before it opens a pull request. `api_compare` compares a library's public API with an earlier version (a commit built in a scratch clone, a published `group:artifact:version` from the Maven repositories in its settings, or a jar or folder of classes; the later side defaults to the checkout as it is) and sorts each difference into binary break, source break, behaviour risk or safe, with the lines in the dependent repositories that each break would hit and a verdict on the last line (`SAME`, `COMPATIBLE`, `BREAKS_UNUSED`, `BREAKS_REACH_DEPENDENTS`); `api_callers` lists the uses of a type or member. Class files are read with the JDK's own class-file API, nothing is added to a library's build; paths outside its workspace and roots are refused; comparing with a commit runs that repository's own build. Over stdio or Streamable HTTP, built on mcpserver; Apache-2.0, unlike the cluster repos, and a build of its own since 2026-12-23: no `build-logic`, `mcpserver` and `mcp-api` as releases from Maven Central, so a lone clone builds (`./gradlew check`; made by `cluster-build/ops/standalone/standalone.py`, which does the same for the next server to go public); runs on Java 24 or later (its class files are for 24; mcpserver 2.1.2 and mcp-api 1.0.2 are built for 17); new 2026-12-23, Forgejo `ai/api-compat-mcp` (first in the `blantz` org, moved 2026-12-24); with a GitHub mirror `blantz777/api-compat-mcp` (public); its own CI (`ci/check.sh`, not cluster-build's lists); `v0.1.0` released 2026-12-31 (the jar and `SHA256SUMS` on the Forgejo and GitHub release pages); git-agent notes its verdict in a library's pull request (`git-agent.api-compat.*`, off until a jar is deployed; the note is never a gate) | Java app (Spring Boot; stdio, or HTTP port 8106) |
| [launchd-mcp](launchd-mcp/README.md) | MCP server for a fixed list of launchd services (cluster-build#83): one self-contained jar over stdio, no Spring and none of our libraries (official MCP Java SDK), on apache-mcp's pattern. The services are named in a file of the operator's (`~/.config/launchd-mcp/services.conf` or `LAUNCHD_MCP_CONFIG`; refused when other accounts can write it): label, domain, health address, log files, `restart = yes`, `wait`, and a `restart-hook`. No tool takes a plist path, a command or a label that is not in the file. Tools `launchd_services` (state, pid, start, last exit code, runs), `launchd_service` (one in full, with a health check and its log files), `launchd_logs` (last lines of a listed log, 500 at most, from the file's last 2 MB) and, only with `LAUNCHD_ALLOW_RESTART=true` and only for services marked `restart = yes`, `launchd_restart` (agents by `launchctl kickstart -k`; daemons by `sudo -n` kickstart or, without passwordless sudo as on defiant, SIGTERM to the pid launchd reports and KeepAlive; then the hook and a wait for the health address, as `ops/restart-service.sh` does; `dry_run`). It loads and unloads nothing. `java -jar launchd-mcp.jar check` prints the list. defiant's services file exists (21 services since Spock moved to mini2 on 2026-12-31; the four loaded ones that have a `restart.sh` are marked: ai-router, git-agent, reranker, ollama-image; its hook records the planned restart for Grafana). Apache-2.0. New 2026-12-31; Forgejo `ai/launchd-mcp` with a GitHub mirror `blantz777/launchd-mcp` (public); its own CI (`ci/check.sh`, not cluster-build's lists); `v0.1.0` released 2026-12-31 (tags on Forgejo and GitHub; the jar and its checksum on both release pages); registered in Claude Code on defiant since 2026-12-31, user scope, read-only (no `LAUNCHD_ALLOW_RESTART`; it runs a copy of the jar in `~/ai-env/launchd-mcp`, so a rebuild here doesn't change it); the daemon SIGTERM path is covered by tests with stand-ins, never run on a real daemon | Java app (plain Java 17 bytecode; stdio) |
| [atlas](atlas/README.md) | The history of Java libraries, read from their jars (cluster-build#99, first slice): one SQLite file holding, per library and release, the public types and members as runs of releases in which each is unchanged, deprecations, the Java each release needs (multi-release jars read by layer) and each method's line numbers; an indexer that is resumable, verifies each jar's SHA-1 and only parses (nothing from a library is built or run); three questions as a library, commands, a page on loopback and an MCP server over stdio (`symbol_history`, `changes_between`, `java_floor`, `stack_trace_versions`, `libraries`, all read-only): a symbol's history and what changed between two releases, the last release that runs on a given Java, and which releases produced a stack trace. **It has fetched nothing from Maven Central**: Sonatype's terms list bulk downloading as abuse, so its database so far is built from the jars already in this machine's Gradle and Maven caches (`--local`), and a full-history run waits on Sonatype's answer (`docs/CENTRAL.md`; `index` refuses to send a request without `--contact`). Central access and the comparison engine are copies of agent-update's (a third copy; they should become one library). Apache-2.0; new 2027-01-01, Forgejo `ai/atlas` with a public GitHub mirror; its own check (`ci/check.sh`), not in cluster-build's CI lists | Java app (plain Java 24 bytecode; stdio, or HTTP on loopback) |
| [reranker](reranker/README.md) | Cross-encoder reranker server (MPS), TEI-compatible `/rerank` | Python (FastAPI) |
| [build-logic](build-logic/README.md) | `net.blantz.app-conventions` Gradle plugin for the apps (Java 27, Spotless, PMD ruleset, JaCoCo 95% gate); `net.blantz.frontend-conventions` (Spock, mealie-helper: npm with a pinned, downloaded Node) | Gradle included build |
| [evals](evals/README.md) | Coding eval suite (#8): tasks from these repos' history, run against each role's model through the router's node gates; `run.py`, results in `~/ai-env/evals/` | Python (stdlib; pytest) |
| [cluster-build](cluster-build/README.md) | Umbrella composite build, `check-all.sh`, post-commit hook, canonical `config/cluster.properties` | Gradle composite |

## Dependency graph

```
mcp-api ──► mcpclient ──────────────────────────────► Ai-router, git-agent (api-compat-mcp's client)
   └──────► mcpserver ─────────────────────────────► Ai-router
                ├───────► mcpsample (bundled jar) ──► Ai-router
                ├───────► git-agent
                ├───────► forgejo-mcp
                └───────► api-compat-mcp
frontend-protocols (wire formats; ChatBackend SPI) ─► Ai-router
rag-common ─────────────► Ai-router, ingest-watcher
cloud-chat ─────────────► Ai-router, mealie-helper, music-maker, trivia-quiz, java-tips
app-commons ────────────► music-maker, poster-maker, spot-the-difference, word-search, trivia-quiz, job-finder, bible (the limit on searches); Ai-router (GuardedFetcher)
build-logic (plugin) ───► Ai-router, git-agent, mcpsample, ingest-watcher, spock, mealie-helper, music-maker, poster-maker, word-search, maze-maker, bible, spot-the-difference, trivia-quiz, java-tips, job-finder
```

The libraries (mcp-api, mcpclient, mcpserver, rag-common, cloud-chat, app-commons, frontend-protocols) each build, test and
publish on their own and keep a self-contained build file and PMD ruleset — they are meant to be
reusable outside this cluster. The apps share build conventions through `build-logic`.

The libraries are `-SNAPSHOT` versions published to the private `ai` org's Maven registry on Forgejo
(`http://synology.blantz.net:3000/api/packages/ai/maven`). CI publishes a library's snapshot when a
push to its master passes the check. Inside cluster-build Gradle uses their source; a repo built on
its own resolves `net.blantz:*` from the registry (credentials `forgejoMavenUser` /
`forgejoMavenToken` in `~/.gradle/gradle.properties`), never `~/.m2`.

Releases of `mcp-api` and `mcpserver` go to Maven Central (cluster-build#88): a pushed `v<version>`
tag starts the release job, which verifies, signs and uploads to the Central Portal, where the
upload is published by hand. `cluster-build/ops/release/README.md` has the steps, the secrets
(`~/.config/ai-secrets/central.*`) and the weekly watch that says when a release is due.

## Building

```bash
cd ~/git/ai/cluster-build
./gradlew checkAll                 # check every repo, libraries from source
./check-all.sh mcpserver           # one repo + everything that depends on it
./gradlew :ai-router:bootJar       # any task of any included build
./gradlew publishLibraries         # publish the library snapshots to the Forgejo Maven registry
./install-hooks.sh                 # per repo: post-commit re-indexes code search (CI checks every push)
```

Coverage gate: LINE ≥ 0.95 and BRANCH ≥ 0.95 in every repo (mcpsample excludes only its main
class; reranker enforces the same gate with pytest).

Topology (hosts, models per role, `num_ctx` per model) lives in
`cluster-build/config/cluster.properties`; `Ai-router/deploy.sh` installs it as
`~/ai-env/cluster/cluster.properties`, which the router, git-agent, Spock and mealie-helper import at
startup (override without a rebuild). mini3 has a copy as `~/cluster/cluster.properties`, which
ingest-watcher imports too (its Qdrant host is `cluster.qdrant.host`); `ingest-watcher/deploy.sh`
does **not** copy it (that line is commented out), so copy it by hand when it changes
(`scp cluster-build/config/cluster.properties mini3:cluster/cluster.properties`). The same file
declares the RAG collections besides `documents` and which of ingest-watcher's sources go to them
(`cluster.rag.collections.*`, `cluster.rag.sources.*`): ingest-watcher writes by those lines, the
router's `search_reference` reads by them, and `ops/qdrant/declared.py`, `alias.py` and the nightly
backup read the installed copy on defiant. Clients of the same Ollama model must send the same `num_ctx`, or Ollama reloads it.

Secrets are never in git (since 2026-12-03). The router, ingest-watcher and mealie-helper import
`optional:configtree:~/.config/ai-secrets/` last: one 0600 file per property, named after it
(`qdrant.api-key`, a symlink to `~/.config/qdrant/api-key`; `mealie.token`). mini3 has its own copy
of `qdrant.api-key` for ingest-watcher, and `ingest.embed.api-key`: the reranker's key, which
ingest-watcher sends to the reranker's `/embed` for the collections declared with the Qwen3 model
(ingest-watcher#12). A new secret property: add the file on each host that runs
the service and leave the property blank in `src/main/resources`.

The router queues every Ollama call per node and model (enhancement #9; "Node gates" in
`Ai-router/documentation/reference/backends.md`). It runs at most `cluster.node.<id>.slots-per-model` at once, and the rest
wait: interactive, then vision, then background. Defiant takes 4 per model (llama-server,
`OLLAMA_NUM_PARALLEL=4`). The M1 Ultra 64 and the M2 Max take 1 per model: their MLX runner runs
one request per model at a time, and both are short on memory. Other clients reach a node in its
line through the router's pass-through, `cluster.ollama.<id>.gateway-url` (`/ollama/<node>/api/*`).
An app that sends a visitor's free text to a model uses that pass-through too, never a chat route
(`/v1/messages`, `/v1/chat/completions`, `/api/chat`): the router's keyword step runs before the
model there, and words like "make" with "picture" get a painted image back instead of an answer
(found 2026-12-29 in mealie-helper and music-maker, each now has an `OllamaChat`). Send the role's
own `num_ctx`, or Ollama reloads the model. Structured-output requests are answered before that step.
git-agent's model calls go through it at `background` priority (since 2026-11-21, Ai-router#2
step 5), so create_app and reviews wait behind chats.

## Services: launchd, restart, deploy

| Service | Host | launchd label (plist in repo) | Restart | Deploy |
|---|---|---|---|---|
| Ai-router :8080 | defiant | `net.blantz.ai-router` system daemon (`Ai-router/deploy/`) | `Ai-router/restart.sh` | `Ai-router/deploy.sh` |
| git-agent :8082 | defiant | `net.blantz.git-agent` system daemon (`git-agent/deploy/`) | `git-agent/restart.sh` | `git-agent/deploy.sh` |
| reranker :8090 (loopback for the router; over the LAN with a key for bible on `mini2`, job-finder on `mini1` and ingest-watcher on `mini3`, the only three addresses `cluster-build/ops/pf` lets in) | defiant | `net.blantz.reranker` login agent (`reranker/`) | `reranker/restart.sh` | `reranker/deploy.sh` (releases in `~/ai-env/reranker`, venv from `requirements.lock`) |
| image Ollama :11435 | defiant | `net.blantz.ollama-image` login agent (`Ai-router/deploy/`) | `Ai-router/deploy/restart-ollama-image.sh` | — |
| main Ollama's settings (4 parallel, 3 models, keep alive) | defiant | `net.blantz.ollama-env` login agent (`Ai-router/deploy/`): sets them, then restarts the Ollama app | `launchctl kickstart gui/$(id -u)/net.blantz.ollama-env` | (install steps in its header) |
| fm serve :1976 (Apple on-device model) | defiant (loopback), shuttle (LAN) | `net.blantz.fm-serve` login agent (`cluster-build/ops/fm-serve/`) | `launchctl kickstart -k gui/$(id -u)/net.blantz.fm-serve` | `cluster-build/ops/fm-serve/install.sh loopback\|lan` |
| art server :8097 (Music Maker's and Poster Maker's pictures) and music server :8096 | `studio3` (10.0.1.245; the 64 GB Studio until 2026-12-30) | `net.blantz.art`, `net.blantz.music` login agents (`cluster-build/ops/art/`, `ops/music/`) | `ssh 10.0.1.245 'launchctl kickstart -k gui/$(id -u)/net.blantz.art'` (or `.music`) | `cluster-build/ops/art/install.sh` (from defiant, over ssh) |
| Whisper server :9000 (speech to text for Recipe Helper and Music Maker) | `studio3` (10.0.1.245) | `net.blantz.whisper` login agent (`cluster-build/ops/whisper/`) | `ssh 10.0.1.245 'launchctl kickstart -k gui/$(id -u)/net.blantz.whisper'` | `cluster-build/ops/whisper/install.sh` (from defiant, over ssh) |
| stt-serve :1977 (Apple on-device speech to text, Spock's dictation; unused since Spock moved to mini2, ai/spock#21) | defiant (loopback) | `net.blantz.stt` login agent (`cluster-build/ops/stt/`) | `launchctl kickstart -k gui/$(id -u)/net.blantz.stt` | `cluster-build/ops/stt/install.sh` |
| nightly coding evals (02:00) | defiant | `net.blantz.evals-nightly` login agent (`evals/ops/`) | `launchctl kickstart gui/$(id -u)/net.blantz.evals-nightly` (runs it now) | `evals/ops/install-nightly.sh` |
| nightly dependency scan (04:30) | defiant | `net.blantz.depscan-nightly` login agent (`cluster-build/ops/depscan/`) | `launchctl kickstart gui/$(id -u)/net.blantz.depscan-nightly` (runs it now) | `cluster-build/ops/depscan/install.sh` |
| weekly doc drift check (Mon 06:00) | defiant | `net.blantz.docdrift-weekly` login agent (`cluster-build/ops/docdrift/`) | `launchctl kickstart gui/$(id -u)/net.blantz.docdrift-weekly` (runs it now) | `cluster-build/ops/docdrift/install.sh` |
| weekly canary of git-agent's pull-request flow (Sun 05:00) | defiant | `net.blantz.git-agent-canary` login agent (`cluster-build/ops/canary/`) | `launchctl kickstart gui/$(id -u)/net.blantz.git-agent-canary` (runs it now) | `cluster-build/ops/canary/install.sh` |
| weekly mutation testing (Sat 22:00) | defiant | `net.blantz.mutation-weekly` login agent (`cluster-build/ops/mutation/`) | `launchctl kickstart gui/$(id -u)/net.blantz.mutation-weekly` (runs it now) | `cluster-build/ops/mutation/install.sh` |
| daily usage report (07:15) | defiant | `net.blantz.usage-daily` login agent (`cluster-build/ops/usage/`): mails what a public app was used for the day before (Code Quiz first), from the web server's access log and Prometheus | `launchctl kickstart gui/$(id -u)/net.blantz.usage-daily` (runs it now) | `cluster-build/ops/usage/install.sh` |
| weekly release watch (Mon 06:30) | defiant | `net.blantz.release-weekly` login agent (`cluster-build/ops/release/`) | `launchctl kickstart gui/$(id -u)/net.blantz.release-weekly` (runs it now) | `cluster-build/ops/release/install.sh` |
| Forgejo runner (CI) | defiant | `net.blantz.forgejo-runner` system daemon (`cluster-build/ops/ci/`) | `sudo launchctl kickstart -k system/net.blantz.forgejo-runner` | `cluster-build/ops/ci/install-runner.sh <uuid>` |
| monitoring watchdog (every 5 min) | defiant | `net.blantz.monitoring-watchdog` login agent (`cluster-build/ops/monitoring/watchdog/`) | `launchctl kickstart gui/$(id -u)/net.blantz.monitoring-watchdog` (runs it now) | `cluster-build/ops/monitoring/watchdog/install.sh` |
| Alloy (logs to Loki) | defiant (login agent), mini3 and studio3 (system daemon since 2026-12-31: a login agent over ssh was refused LAN connections) | `net.blantz.alloy` (`cluster-build/ops/monitoring/alloy/`) | defiant `launchctl kickstart -k gui/$(id -u)/net.blantz.alloy`; mini3, studio3 `sudo launchctl kickstart -k system/net.blantz.alloy` | `alloy/install.sh defiant`; `alloy/install-daemon.sh <host>` with sudo on mini3, studio3 |
| ingest-watcher :8081 | mini3 | `net.blantz.ingest-watcher` login agent (`ingest-watcher/scripts/`) | `ingest-watcher/restart.sh` (ssh) | `ingest-watcher/deploy.sh` |

All restart scripts use `cluster-build/ops/restart-service.sh`: `launchctl kickstart -k` (sudo -n
for system daemons, else SIGTERM to the service's own process and launchd's KeepAlive relaunches
it), then wait for the health URL. The JVM services run as system daemons because macOS Local
Network privacy drops LAN connections of processes left behind by an ended SSH session.

Every Java service's `deploy.sh` ends in `cluster-build/ops/activate.sh` (reranker's `deploy.sh` does the same for its Python release): the new jar is kept as a
release (`<home>/releases`, newest 3; on mini3 `~/ingest/releases`), the service restarts, and
`ops/smoke.sh <service>` checks it does its job (the router answers a chat on the fast model and lists
git-agent's tools, Spock lists repos, ingest-watcher's staging is writable, …). A failed smoke test
restarts the previous release and the deploy exits 1. `<repo>/deploy.sh --rollback` goes back one
release, `--list` shows them. Each Java service's repo also has a manual Forgejo Actions **deploy** workflow (Actions → deploy →
Run workflow: deploy, rollback or list) that runs the same `deploy.sh` from CI's copy at that commit
(`cluster-build/ops/ci/ci-deploy.sh`; it won't restart the router or git-agent during a git-agent
tool run unless forced). `cluster-build/deploy-all.sh [services]` runs one check-all, then deploys
git-agent → router → ingest-watcher, stopping at the first failure
(`cluster-build/README.md`, "Deploys").

Container hosts (cluster-build#56, since 2026-12-17): the small apps also build as images (Jib in
build-logic; CI pushes `synology.blantz.net:3443/ai/<app>:<commit>` after a green check on master),
one stack per app in `cluster-build/ops/containers/<host>/<app>/compose.yml`, deployed from defiant
by `cluster-build/ops/container-deploy.sh <app>` (the counterpart of `activate.sh`: checks, pull,
start, smoke test on the host, back to the previous tag on failure; `--rollback`, `--list`). On the
host everything is under `/srv/ai`, run by the user `ai` (`ssh ai@<host> docker logs <app>`).
Every container app's `deploy.sh`, `restart.sh`, plist and deploy workflow are gone (bible and mealie-helper 2026-12-18, the six on `mini1` and Spock on `mini2` 2026-12-31; their `~/ai-env/<app>` folders on defiant are deleted), so deploy them only with `container-deploy.sh`; `/srv/ai` is pulled to defiant
nightly (`ops/containers/backup`, `net.blantz.container-backup`).

Every app's boot jar carries its commit, dirty flag and build time (build-logic's `appInfo` task),
reported at `/actuator/info`; the router's dashboard shows them on each service's card
(`/api/versions`).

`changes.sh` (in this directory) checks `git status` across the repos for uncommitted work.

Git server: Forgejo on the Synology; the cluster repos are in the private `ai` organization
(`ssh://git@synology.blantz.net:2222/ai/<repo>.git`, moved from `brian/` 2026-11-14; create_app's new
apps still go under `brian/`), web `https://synology.blantz.net:3443`, which push-mirrors each repo's `master` to GitHub; GitBlit was
retired 2026-11-14 and removed 2026-11-20 (its data is archived in
`/volume1/docker/gitblit/gitblit-retired-2026-11-20.tgz` on the NAS; `cluster-build/ops/forgejo/`). Mirrors only update GitHub repos that
already exist: a new Forgejo repo stays Forgejo-only until you create it on GitHub yourself (choose
Private explicitly) and add its mirror ("New repos and GitHub" in `ops/forgejo/CUTOVER.md`). CI: every push runs that repo's `check-all.sh` on
defiant through Forgejo Actions (`net.blantz.forgejo-runner` system daemon; each repo's
`.forgejo/workflows/check.yml` is a copy of `cluster-build/ops/ci/check.yml`, edit there and copy to
all 17; see `cluster-build/ops/ci/README.md`). Checks build in `~/ai-env/ci/ai`, never here. Four repos with a build of their own (pit-mcp, apache-mcp, api-compat-mcp, launchd-mcp) have a workflow of their own instead: it runs the repo's `ci/check.sh` in a checkout at `~/ai-env/ci/<repo>` and, since 2026-12-24, sets that checkout's address on every run, so a repo that moves on Forgejo keeps its CI (their checks failed at once after the move from `blantz` to `ai`). git-agent works through pull requests (enhancement #4,
2026-11-20; `cluster-build/ops/forgejo/PULL_REQUESTS.md`): its write-back tools file an issue
labelled `git-agent`, it pushes to its own fork (`git-agent/<repo>`) and opens a PR with you as
reviewer, answers review comments, `/git-agent` comments and failed checks with new commits, and
you merge; `master` requires the PR check. Each repo's `.ua` knowledge graph is not in git
(since 2026-11-15): after a green push to `master`, CI refreshes it with Claude Code headless and
copies it into the repo here (`cluster-build/ops/ci/ua-update.sh`).

## Cluster network topology

Models per role are the `cluster.model.*` keys in `cluster.properties`; the table shows the hosts
and the values at the time of writing — check that file before relying on a model name.

| Host | Role | Address | Runs |
|---|---|---|---|
| Mac Studio M1 Ultra 128GB (`defiant`, 10.0.0.247) | Router host; brainiac (strong), fast and image node; reranker; dev machine | `defiant.blantz.net` — `:8080` router, `:11434` Ollama, `:11435` image Ollama, `:8090` reranker + code embedder (loopback only) | Ai-router (`~/ai-env/router`), git-agent (:8082), Spock (:8083); Ollama brainiac `gpt-oss:120b` + fast `qwen3.5:4b`; image-only Ollama 0.32.5 (`x/flux2-klein:4b`); `reranker` (GPU); `fm serve` (Apple on-device model, router alias `apple`) |
| Mac Studio M1 Ultra 64GB | Plan/code node (`cluster.ollama.ultra64.url`) | `10.0.1.246:11434` | Ollama: plan `qwen3.6:35b-mlx`, code `muse-glimmer-1.5:30b`, which stay loaded through songs and pictures since those moved to `studio3` (2026-12-30) |
| Mac Studio M4 Max 36GB (`studio3`) | Picture and music node (cluster-build#93, since 2026-12-30) | `studio3.blantz.net`, `10.0.1.245` — music `:8096` (control `:8196`), art `:8097`, Whisper `:9000`, Ollama `:11434` (no model in use) | music server (ACE-Step) and art server (Music Maker's songs and pictures, Poster Maker's posters, Spot the Difference's puzzles). 36 GB can't hold both servers' models (a song peaks at 38 GB), so the router has songs and pictures take turns there (`cluster.media.take-turns`, Ai-router `registry/MediaTurns`) and unloads no chat model; the art server keeps its model for a day and loses it when a song begins. About as fast as the M1 Ultras for this work, not faster. Since 2026-12-30 also the Whisper server (`cluster-build/ops/whisper`: mlx-whisper on the GPU behind the old container's `/asr` call, about 2 GB, 8 s for a 3.5 minute recording), which Recipe Helper and Music Maker call. Docker Desktop is installed but stopped |
| Mac Studio M2 Max | Critic/vision node (`cluster.ollama.m2max.url`) | `10.0.1.247:11434` | Ollama: critics + vision `qwen3.6:35b-mlx` (Whisper ran here in Docker Desktop until 2026-12-30) |
| Intel Mac Mini (`mini3`) | Ingest + web search node | `10.0.1.248` — `:8081` ingest, `:8888` SearXNG | `ingest-watcher` (`~/ingest/`), SearXNG |
| Intel Mac Minis (`mini1`, `mini2`; Fedora 44, Docker, SELinux enforcing) | Container hosts (`cluster-build/docs/Container_Hosts_Plan.md`) | `10.0.1.252` (`mini1`, the public apps), `10.0.1.253` (`mini2`, internal apps) | `mini1`, since 2026-12-17: music-maker, poster-maker, word-search, maze-maker, spot-the-difference and trivia-quiz as containers on their usual ports (and, with no original on defiant, resume-tailor :8099, java-tips :8100 and, since 2026-12-21, who-am-i :8101), **beside** the originals on defiant, which serve the public until Apache is pointed at `mini1`; Alloy (logs to Loki); Hawser (Dockhand's view). `mini2`, since 2026-12-18: bible (:8093) and mealie-helper (:8084, with yt-dlp and ffmpeg from the `ai/java-ytdlp` image) as containers, replacing the services on defiant; bible reaches the reranker over the LAN with a key (pf on defiant lets only `mini2` reach :8090); since 2026-12-31 also Spock (:8083, a container; dictation off until ai/spock#21 opens stt-serve to the LAN), Grafana (:3340), Loki (:3100) and Tempo (:3200, OTLP :4318) as the Dockhand stack `monitoring` (`cluster-build/ops/containers/mini2/monitoring`; Prometheus stays on mini3, the watchdog on defiant asks all four for their health) |
| NAS | Vector store; monitoring | `10.0.0.254:6334` (gRPC; REST/dashboard on 6333) | Grafana, Loki and Tempo ran here (Dockhand stack synology-dashboard) until 2026-12-31 and are stopped, now on `mini2` (`cluster-build/ops/monitoring`); Qdrant: `documents_v4` (RAG, written by ingest-watcher; the router reads it through the alias `documents`, rag-common#1) (384-dim cosine, AllMiniLM-L6-v2, each chunk embedded after its document's title since 2026-11-28, cluster-build#18; every file chunked again 2026-12-15 and live since 2026-12-16, ingest-watcher#8) and `code_v3` (code search over `~/git/ai`, written by Ai-router; 1024-dim cosine, Qwen3-Embedding-0.6B through the reranker's `/embed`, with summaries from the router's own local graphs, since 2026-11-28; `code_v2`, the same with Claude's `.ua` summaries, and `code_v1`, the MiniLM one, are kept for rollback) |

Chat stays on the LAN: the router's `CloudGate` refuses every call to Groq, Gemini, Anthropic,
OpenRouter or any other off-LAN model host unless `cluster.cloud.enabled=true`, and then caps
spend per day (`cluster.cloud.daily-budget-usd`) and logs each call to
`~/ai-env/router/cloud-calls.jsonl` (see `Ai-router/documentation/reference/cloud.md`). With the
gate open, the check of a local brainiac answer and the second answer to a flagged one each ask a
chain of cloud providers in order (Ai-router#54, 2026-12-27: `cluster.cloud.verify-chain`,
`escalate-chain`): one that is busy, out of its free allowance or failing is passed over for a
while, and the local path answers when none does. Keys: `groq.api-key` and `openrouter.api-key`
in `~/.config/ai-secrets`.

Music Maker and Poster Maker are open to the outside for demonstrations only (built 2026-12-16, music-maker#3, poster-maker#5): from outside things are made only through `/demo/music/` and `/demo/posters/` (Apache adds `X-Demo` there; `cluster-build/ops/apache/demo.conf`), a day's share for all outside visitors together, a moment of browser work before each, and an outside creation is kept a day for sure and a week at most (a gifted song 30 days); the home network is held to none of it.

What the public apps make is kept fit (cluster-build#51, `app-commons` `SafetyCheck`, `Reports`, `MakerRecords`; Music Maker and Poster Maker): from outside the home network a visitor's words are read by the router's `fast` model and their photos and the pictures painted for them looked at by `vision`, each against a fixed rubric (sexual, violence, hate, minor risk); a check that can't be made refuses. Every creation has a "report or remove" link that hides it at once from all but the owner; the owner is mailed by Grafana's "Creation reported" rule (`creations_reported_total`), and who made what (address, hashed key, time) is kept 30 days in `~/ai-env/<app>/records`.

Outside access (since 2026-12-13): Apache on `www.blantz.net` (the user's own server, Rocky Linux,
Let's Encrypt; not managed from here) passes `/music/` on to Music Maker, `/posters/` on to Poster Maker, `/spot/` on to Spot the Difference, `/trivia/` on to Trivia Quiz, `/whoami/` on to Who Am I? and `/codequiz/` on to Code Quiz without a sign-in, and
`/spock/` and `/router/v1/` on to Spock and the router's `/v1/` behind Basic auth
(`/spock/api/stt`, the dictation socket, is let through without it). Both apps use relative paths,
so nothing is set per site; what the proxy must send is in `spock/README.md` ("Behind a reverse
proxy, under a path") and `music-maker/README.md` ("Under a path of another site"). Music Maker
tells an outside visitor from the home network by `X-Forwarded-For`.

The M4 Mac Mini (`shuttle`) is a ChannelsDVR server first; its only cluster job is `fm serve` (Apple's
on-device model, AFM 3 Core Advanced, ~8K context) for the router's `apple` route when a job won't
fit defiant's 4K. There is no Mac Pro node. Hardware history is in `Ai-router/documentation/HISTORY.md`.

## Shared conventions

- **Java 27** (Corretto 27.0.1) across all Java projects, built with Gradle 9.9.1. Java 27 needs at
  least Gradle 9.8, Spotless 8.10 (google-java-format 1.36), PMD 7.29 and Lombok 1.18.48. Builds
  and the launchd services on defiant use SDKMAN's `current` JDK, which must be 27; ingest-watcher
  on mini3 runs `/usr/bin/java`, which picks the newest JDK in `/Library/Java/JavaVirtualMachines`;
  after installing a JDK there, grant the new `java` Full Disk Access on mini3 (see "After a JDK
  change" in `ingest-watcher/CLAUDE.md`) or every feed fetch hangs.
  Every application is on Spring Boot 4.2.0 (Spring Framework 7.1, Tomcat 11 / Servlet 6.1):
  Ai-router, git-agent, mcpsample, ingest-watcher, spock and mealie-helper since 2026-11-21 (from
  3.5.16), the makers and puzzles from their first day; `build-logic` has only Boot 4 version pins. The apps create_app generates are on Boot 4.2.0
  too since 2026-11-22 (`git-agent.create-app.spring-boot-version`, their own build; enhance_app
  moves an app generated earlier on 3.5.16 to Boot 4 in a commit of its own when that builds
  without a model, else leaves it on 3.5.16).
  The seven libraries
  (mcp-api, mcpclient, mcpserver, rag-common, cloud-chat, app-commons, frontend-protocols) are plain
  `java-library` (some take Spring Boot 4.2 / Spring 7.1 as `compileOnly` for auto-configuration).
- **Logback forced to Spring Boot's version** (1.6.6 for Boot 4.2.0) in the apps that pin it, so no
  transitive dependency can pull logback-classic out of step with logback-core.
- **Package root `net.blantz.*`, Maven group `net.blantz`** (renamed from `com.lantz` on 2026-12-22,
  cluster-build#87; blantz.net is the domain we own) — the shared tool model is
  `net.blantz.mcp.api` in the `mcp-api` artifact. The launchd labels (`net.blantz.<service>`,
  their plists, and pf's rules, `/etc/pf.blantz.conf`) and the Gradle plugin ids
  (`net.blantz.app-conventions`, `net.blantz.frontend-conventions`) followed on 2026-12-23, on
  every Mac too. evals' task files keep
  `com/lantz` paths on purpose: they name files as they were at old commits.
- **Quality gates** (every Java repo): Spotless
  (google-java-format, auto-applied on compile), PMD 7.29.0, and JaCoCo coverage verification at
  **LINE ≥ 0.95 AND BRANCH ≥ 0.95**, wired into `./gradlew check`. `bootJar`/`build` alone skips
  these on libraries that only publish; run `check` explicitly to enforce them.
  Since 2026-12-03 also: Error Prone + NullAway on every compile (NullAway warns only), ArchUnit
  architecture rules in the apps' tests (frozen per app in `src/test/resources/archunit_store`),
  and Dependency Analysis (`buildHealth`, in `check`: an unused dependency fails). CI adds a
  gitleaks secrets scan (also the pre-push hook), ShellCheck + ruff (`cluster-build/ops/lint`) and
  a mutation-score gate on the changed classes (`ops/mutation/gate.py`; deploys check the weekly
  score). A survivor no test can kill because the change doesn't alter behaviour (a float boundary,
  a `dispose()` call) is accepted, with a reason, in the repo's ledger
  `cluster-build/ops/mutation/equivalent/<repo>.tsv` (one tab-separated row: `Class.method`, PIT's
  description, how many, why; no line numbers). The weekly report and issue, CI's gate, the deploy
  gate and the scores table then leave it out of the run; a row that matches nothing is flagged
  stale in the repo's issue. Add rows only for truly equivalent survivors after trying to kill them,
  never to raise a score (the `kill-mutants` skill says how; `ops/mutation/README.md` has the
  rules). OpenRewrite is on demand only: `cluster-build/ops/rewrite/rewrite.sh <repo> [recipe]`.
- **Jackson 2 `2.21.8`, also on Boot 4** — the libraries' `jacksonVersion` (cloud-chat, mcp-api,
  mcpclient, mcpserver, frontend-protocols) equals Boot 4.2.0's managed `jackson-2-bom` 2.21.8.
  Our code and LangChain4j stay on Jackson 2 (`com.fasterxml`); Boot 4's default Jackson 3
  (`tools.jackson`) is on the classpath but unused by our code. An app whose Spring MVC binds
  Jackson 2 types or that injects a Jackson 2 `ObjectMapper` adds `spring-boot-jackson2` and sets
  `spring.http.converters.preferred-json-mapper=jackson2` (build-logic README, "Spring Boot 4 and
  Jackson"). Never set `jackson-bom.version` on Boot 4 (it is the Jackson 3 BOM).
- **Tomcat `11.0.29`** — for every Boot 4 app, `ext['tomcat.version']` in `build-logic`'s
  `net.blantz.app-conventions`, overriding Boot 4.2.0's managed 11.0.27 (Tomcat's 2026-11-13 security fixes in 11.0.29;
  cluster-build#8). Drop the override once Boot manages 11.0.29 or later.
- **LangChain4j `1.24.1`** — pinned via BOM in Ai-router, git-agent, and ingest-watcher; `mcpclient`
  pins `langchain4j-mcp` directly (not through a BOM) and must track that artifact's separate beta
  version line (`1.24.1-beta34` for this release) rather than the plain BOM version — see
  `mcpclient/CLAUDE.md`'s "MCP protocol version compatibility" section. mcpserver is built on the
  official MCP Java SDK (`io.modelcontextprotocol.sdk:mcp-core` 2.1.0), which negotiates
  2025-03-26 / 2025-06-18 / 2025-11-25 over HTTP (stdio also 2024-11-05). Keep Ai-router and ingest-watcher on the
  same LangChain4j version — they share the same Qdrant collection via the same embedding model.
- **MCP as the cross-service integration point** — mcpserver/mcpclient are used any time one
  service needs to expose or consume tools across a process boundary (Ai-router ⇄ git-agent,
  Ai-router ⇄ mcpsample, Claude Code ⇄ Ai-router). Within a single process, tools/config are
  wired directly (e.g. Ai-router's Agent Skills, Plugins) rather than going through MCP.
- **Agent Skills live in two places — change both.** git-agent calls Ollama directly, so the
  router's skill injection never reaches it; git-agent attaches its own copy to a tool's prompt
  (`git-agent.tool-skills`). A skill git-agent uses is a copy:
  `Ai-router/src/main/resources/skills/<name>/SKILL.md` (router chat) and
  `git-agent/src/main/resources/skills/<name>/SKILL.md` (git-agent tool prompts). A change in one
  location must be made in the other in the same change (`diff -r` the two `skills/<name>` folders
  to check). Today: `increase-code-coverage`, copied from
  `~/.claude/skills/increase-code-coverage`.
- **Licence headers on every new file (cluster-build#55).** Every repo is GPL-3.0-or-later (the
  libraries LGPL-3.0-or-later). A new **Java** file gets its notice from Spotless: it is added on
  compile, so write the file without one and let `./gradlew compileJava` add it. A new **shell,
  Python, JavaScript or TypeScript** file starts with two lines, after any `#!` line (and a Python
  coding line): `# SPDX-License-Identifier: GPL-3.0-or-later` and `# Copyright (C) 2026 Brian Lantz`
  (`//` instead of `#` in JS and TS; `LGPL-3.0-or-later` in a library). Run
  `python3 cluster-build/ops/lint/licence_headers.py apply <repo>` to add them; CI's lint
  (`ops/lint/lint.sh`) fails a push without them. Not for git-agent's scaffolds and templates (they
  become generated apps' code), test fixtures, or files git doesn't track.
- **A banner under every README's title.** Each repo has `docs/banner.svg` (1280 by 360, one look
  for all: a dark card, the family's colour, a label, the name, two lines, and a figure that shows
  something true of the project) and its README shows it right under the first heading, above any
  picture the README already had. A new repo gets one before its first push: add its entry to
  `cluster-build/ops/banner/banners.json`, then `ops/banner/banner.py write <repo>` and
  `banner.py readme <repo>` (`ops/banner/README.md`; `banner.py check` says what does not fit or is
  out of date). Look at the rendered result before committing.
- **`run.sh` over bare `java -jar`** for services with special JVM flags (Ai-router needs
  `--enable-native-access` and a Netty `noUnsafe` flag for ONNX/gRPC; git-agent needs none but
  still ships the same `-d [port]` remote-debug convention).

## Deploying / restarting

Deploys and restarts go through the per-repo `deploy.sh` / `restart.sh` scripts and launchd (see
"Services" above). Per this user's standing global instructions, Claude does not run `git commit`, `git push`,
deploy artifacts (`scp` to a remote host), or restart/kill remote or local services in any of
these projects — building and testing locally (`./gradlew build`, `./gradlew check`) is fine;
shipping and restarting is left to the user.
