#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""The weekly doc drift check (cluster-build#15): names in the docs that the code no longer has.

Reads each repo's CLAUDE.md and README.md (the repo root's, and frontend/README.md where there is
one; also the topic files in documentation/reference/ that a CLAUDE.md points to) and checks the names written in `backticks` against every repo of the workspace (docs name
each other's files and classes). A name is drift when it **used to exist and no longer does**:

- a path (with a file extension) that some repo deleted or renamed, and that no tracked file ends
  with now;
- a type name (CamelCase) whose source file some repo deleted or renamed, and that no tracked
  source declares now; Type.member when the type exists but its file no longer names the member
  and once did;
- a property key (dotted, at least three parts) that some repo's .properties files once set and
  no tracked file mentions now.

The same goes for **values** the docs repeat (cluster-build#46), wherever they stand in a line:

- a version of a library or tool (LangChain4j, Spring Boot, Tomcat, Gradle, PMD) that a build
  file once set and none sets now;
- a collection name (documents_v2) that a .properties file once set as a collection and none
  does now;
- a model (qwen3:8b) that cluster.properties once gave a role and gives none now.

Names that never existed in any repo (library classes, runtime folders, JSON-RPC methods, files of
generated apps) can't be told from typos without a classpath, so they are left alone: the check
reports only what it can prove. No model. Lines about the past (retired, removed,
renamed, "before", "used to", …), fenced code blocks, URLs, shell variables, placeholders and
globs are skipped. A name can be allowed with a line `<!-- docdrift: ignore NAME -->` anywhere in
the same doc.

    python3 check.py <workspace>            # JSON {repo: [{file, line, name, kind}]} on stdout
    python3 check.py <workspace> --text     # the same, readable
"""

import json
import re
import subprocess
import sys
from pathlib import Path

# documentation/reference/*.md: the topic files a CLAUDE.md points to (Ai-router#46). Design notes
# elsewhere under documentation/ are about their own time and are not read.
DOCS = ["CLAUDE.md", "README.md", "frontend/README.md", "workspace-CLAUDE.md", "ops/*/README.md",
        "documentation/reference/*.md"]
EXTENSIONS = (
    ".java .kt .kts .py .js .jsx .ts .tsx .sh .properties .md .json .yml .yaml .gradle .plist "
    ".html .css .toml .txt .tsv .xml .sql .lock"
).split()
SOURCE = (".java", ".kt", ".kts", ".py", ".js", ".jsx", ".ts", ".tsx")
KEY_SOURCES = (".properties", ".yml", ".yaml", ".java", ".kt", ".py", ".sh", ".plist", ".json",
               ".js", ".jsx", ".ts", ".tsx", ".gradle", ".kts", ".toml")
PAST = re.compile(
    r"\b(retired|removed|deleted|renamed|replaced|no longer|used to|was |were |before |"
    r"until \d|gone|dropped|old |formerly|legacy|instead of)\b", re.I)
# A line that sets an old value beside the new one, or keeps it on purpose, is about the past too.
PAST_VALUE = re.compile(
    r"\b(rollback|roll back|since \d|from \d|moved? (?:to|from)|bump(?:ed)?|upgrad\w+|downgrad\w+|"
    r"then|earlier|previous(?:ly)?|history|as of \d|\d{4}-\d\d-\d\d)\b|→|->", re.I)
INLINE = re.compile(r"`([^`\n]+)`")
VERSION = r"(\d+\.\d+\.\d+(?:-beta\d+)?)"
# Values the docs repeat: (kind, how a doc line names one, the files that set it, how they set it).
# A value is drift when those files once set it (their git history) and none sets it now.
FACTS = [
    ("LangChain4j version",
     re.compile(r"langchain4j[\w:.-]*`?[\s:]*(?:BOM\s*)?`?" + VERSION, re.I),
     ["*.gradle"],
     re.compile(r"langchain4j-bom:" + VERSION + r"|langchain4jVersion\s*=\s*'" + VERSION + "'")),
    ("Spring Boot version",
     re.compile(r"\bBoot\s+`?" + VERSION),
     ["*.gradle", "*.properties"],
     re.compile(r"org\.springframework\.boot'\s+version\s+'" + VERSION
                + r"'|spring-boot-version\s*=\s*" + VERSION)),
    ("Tomcat version",
     re.compile(r"\bTomcat\s+`?" + VERSION),
     ["*.gradle"],
     re.compile(r"tomcat\.version'\]\s*=\s*'" + VERSION + "'")),
    ("Gradle version",
     re.compile(r"\bGradle\s+`?" + VERSION),
     ["*gradle-wrapper.properties"],
     re.compile(r"gradle-" + VERSION + r"-(?:bin|all)\.zip")),
    ("PMD version",
     re.compile(r"\bPMD\s+`?" + VERSION),
     ["*.gradle"],
     re.compile(r"toolVersion\s*=\s*'" + VERSION + "'")),
    ("collection",
     re.compile(r"(?<![\w/.-])([a-z][a-z0-9]*_v\d+)(?![\w-])"),
     ["*.properties"],
     re.compile(r"collection\s*=\s*([a-z][a-z0-9]*_v\d+)\s*$")),
    ("model",
     re.compile(r"`([A-Za-z0-9][\w./-]*:[\w.-]+)`"),
     ["*cluster.properties"],
     re.compile(r"^cluster\.model\.[\w.-]+\s*=\s*(\S+)\s*$")),
]
TYPE = re.compile(r"^[A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9]*$")
MEMBER = re.compile(r"^([A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9]*)[.#]([a-z][A-Za-z0-9_]*)(\(\))?$")
KEY = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z0-9][a-z0-9-]*){2,}(\.\*)?$")
DECL = re.compile(
    r"\b(?:class|record|interface|enum|@interface|object|function|const|let|type|def)\s+"
    r"([A-Z][A-Za-z0-9_]*)")
# Names that are no project's to define: libraries, the JDK, frameworks, file names of tools.
WELL_KNOWN = set("""
Spring SpringBoot JUnit Mockito AssertJ Jackson Lombok LangChain4j Ollama Qdrant Gradle Maven
Spotless JaCoCo PMD Vite Vitest React Expo Tomcat Netty Micrometer Prometheus Grafana Loki Tart
Softnet Forgejo GitHub GitBlit SearXNG Whisper Docker Synology ChannelsDVR OpenWebUI Continue
JavaParser Rome Tika DJL ONNX MLX JSON YAML HTML CSS SSE NDJSON MCP RAG API JDK JVM URL LAN
ObjectMapper JsonNode ObjectNode ArrayNode HttpClient HttpServletRequest HttpServletResponse
SseEmitter ResponseEntity RestController Component Configuration Bean Value Autowired Scheduled
ConfigurationProperties ChatModel OllamaChatModel OllamaStreamingChatModel TokenStream AiService
ChatMemory MessageWindowChatMemory TokenWindowChatMemory ChatMemoryStore ChatMemoryProvider
ContentRetriever EmbeddingModel TextSegment UserMessage AiMessage SystemMessage ChatMessage
TokenUsage ChatModelListener QdrantClient Optional List Map String Integer Long Instant Duration
Path File Thread ThreadLocal CompletableFuture ExecutorService Exception RuntimeException
IllegalStateException IOException InterruptedException UncheckedIOException Pattern Matcher
MockMvc WebMvcTest DataJpaTest SpringBootTest MockitoBean MockBean SpyBean MockitoSpyBean
JavaMailSenderImpl MimeMessage ScoringModel AllMiniLmL6V2EmbeddingModel McpServer McpSyncServer
""".split())


def removed_paths(repo):
    """Paths a repo deleted, or renamed away from, in its history."""
    out = subprocess.run(
        ["git", "-C", str(repo), "log", "--diff-filter=DR", "--name-status", "--format="],
        capture_output=True, text=True)
    gone = set()
    for line in out.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0][:1] in ("D", "R"):
            gone.add(parts[1])
    return gone


KEY_LINE = re.compile(r"^\s*([a-z][a-z0-9-]*(?:\.[a-z0-9][a-z0-9\[\]-]*){2,})\s*[=:]", re.M)


def property_keys_ever(repo):
    """Every key the repo's .properties files have set, in all of its history."""
    out = subprocess.run(
        ["git", "-C", str(repo), "log", "-p", "--format=", "--", "*.properties"],
        capture_output=True, text=True)
    keys = set()
    for line in out.stdout.splitlines():
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
            m = KEY_LINE.match(line[1:])
            if m:
                keys.add(m.group(1))
    return keys


def values_ever(repo, pathspecs, pattern):
    """Every value the repo's files matching pathspecs have set, in all of its history."""
    out = subprocess.run(
        ["git", "-C", str(repo), "log", "-p", "--format=", "--", *pathspecs],
        capture_output=True, text=True, errors="ignore")
    values = set()
    for line in out.stdout.splitlines():
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
            for m in pattern.finditer(line[1:]):
                values.update(g for g in m.groups() if g)
    return values


def values_now(repo, pathspecs, pattern):
    """Every value the repo's tracked files matching pathspecs set now."""
    out = subprocess.run(["git", "-C", str(repo), "ls-files", "--", *pathspecs],
                         capture_output=True, text=True)
    values = set()
    for rel in out.stdout.splitlines():
        try:
            text = (repo / rel).read_text(errors="ignore")
        except OSError:
            continue
        for line in text.splitlines():
            for m in pattern.finditer(line):
                values.update(g for g in m.groups() if g)
    return values


def tracked(repo):
    out = subprocess.run(["git", "-C", str(repo), "ls-files"], capture_output=True, text=True)
    return [line for line in out.stdout.splitlines() if line]


class Index:
    """Every repo's tracked files, the types they declare, and the text that holds keys."""

    def __init__(self, workspace):
        self.paths = set()
        self.dirs = set()
        self.types = {}
        self.keys_text = []
        for repo in sorted(p for p in workspace.iterdir() if (p / ".git").exists()):
            for rel in tracked(repo):
                for full in (rel, f"{repo.name}/{rel}"):
                    self.paths.add(full)
                    parts = full.split("/")
                    for i in range(1, len(parts)):
                        self.dirs.add("/".join(parts[:i]))
                f = repo / rel
                if rel.endswith(SOURCE) or rel.endswith(KEY_SOURCES):
                    try:
                        text = f.read_text(errors="ignore")
                    except OSError:
                        continue
                    if rel.endswith(SOURCE):
                        stem = Path(rel).stem
                        self.types.setdefault(stem, []).append(text)
                        for m in DECL.finditer(text):
                            self.types.setdefault(m.group(1), []).append(text)
                    if rel.endswith(KEY_SOURCES):
                        self.keys_text.append(text)
        self.keys_blob = "\n".join(self.keys_text)
        self.gone_paths = set()
        self.gone_types = set()
        self.old_keys = set()
        self.repos = {}
        for repo in sorted(p for p in workspace.iterdir() if (p / ".git").exists()):
            self.repos[repo.name] = repo
            for old in removed_paths(repo):
                self.gone_paths.add(old)
                self.gone_paths.add(f"{repo.name}/{old}")
                if old.endswith(SOURCE):
                    self.gone_types.add(Path(old).stem)
            self.old_keys |= property_keys_ever(repo)
        self.gone_types -= set(self.types)
        # Per fact: the values no file sets any more.
        self.gone_values = {}
        for kind, _, pathspecs, pattern in FACTS:
            ever, now = set(), set()
            for repo in self.repos.values():
                ever |= values_ever(repo, pathspecs, pattern)
                now |= values_now(repo, pathspecs, pattern)
            self.gone_values[kind] = ever - now

    def gone_path(self, name):
        """A path some repo once tracked (it, or one ending with it) and none tracks now."""
        name = name.strip().lstrip("./").rstrip("/")
        if self.has_path(name):
            return False
        suffix = "/" + name
        return name in self.gone_paths or any(p.endswith(suffix) for p in self.gone_paths)

    def gone_type(self, name):
        return name in self.gone_types

    def gone_key(self, key):
        key = key.removesuffix(".*")
        return key in self.old_keys and not self.has_key(key)

    def gone_member(self, type_name, member):
        """The type exists, its file no longer names the member, and its history once did."""
        texts = self.types.get(type_name)
        if not texts or self.has_member(type_name, member):
            return False
        for repo in self.repos.values():
            out = subprocess.run(
                ["git", "-C", str(repo), "log", "--format=%h", "-S", member, "--",
                 f"*{type_name}.*"], capture_output=True, text=True)
            if out.stdout.strip():
                return True
        return False

    def has_path(self, name):
        name = name.strip().lstrip("./").rstrip("/")
        if name in self.paths or name in self.dirs:
            return True
        suffix = "/" + name
        return any(p.endswith(suffix) for p in self.paths) or any(
            d.endswith(suffix) for d in self.dirs)

    def has_type(self, name):
        return name in self.types or name in WELL_KNOWN

    def has_member(self, type_name, member):
        if type_name in WELL_KNOWN:
            return True
        return any(re.search(r"\b" + re.escape(member) + r"\b", t)
                   for t in self.types.get(type_name, []))

    def has_key(self, key):
        key = key.removesuffix(".*")
        return key in self.keys_blob


def kind_of(name):
    """What a backticked name is, or None to skip it."""
    if (" " in name or name.startswith(("http", "$", "~", "-", "<", "/")) or "*" in name.strip(".*")
            or any(c in name for c in "{}<>=|()@!,;'\"\\") and not MEMBER.match(name)):
        return None
    if MEMBER.match(name):
        return "member"
    if TYPE.match(name):
        return "type"
    if KEY.match(name) and not name.endswith(tuple(EXTENSIONS)):
        return "key"
    if "/" in name or name.endswith(tuple(EXTENSIONS)):
        if re.search(r"[A-Za-z]", name) and ":" not in name:
            return "path"
    return None


def check_doc(path, rel, index):
    findings = []
    text = path.read_text(errors="ignore")
    ignored = set(re.findall(r"<!--\s*docdrift:\s*ignore\s+(\S+)\s*-->", text))
    fenced = False
    lines = text.splitlines()
    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        # A sentence about the past often wraps: look at two lines on either side too.
        around = INLINE.sub(" ", " ".join(lines[max(0, number - 3):number + 2]))
        if fenced:
            continue
        for name in ([] if PAST.search(around) else INLINE.findall(line)):
            name = name.strip()
            if name in ignored:
                continue
            kind = kind_of(name)
            gone = False
            if kind == "path":
                gone = "." in name.rsplit("/", 1)[-1] and index.gone_path(name)
            elif kind == "type":
                gone = index.gone_type(name)
            elif kind == "member":
                m = MEMBER.match(name)
                gone = index.gone_type(m.group(1)) or index.gone_member(m.group(1), m.group(2))
            elif kind == "key":
                gone = index.gone_key(name)
            if gone:
                findings.append({"file": rel, "line": number, "name": name, "kind": kind})
        # A value is checked against its own line only: versions sit in long paragraphs, where
        # two lines either side nearly always hold a date or a "was".
        here = INLINE.sub(" ", line)
        if PAST.search(here) or PAST_VALUE.search(line):
            continue
        for kind, naming, _, _ in FACTS:
            for m in naming.finditer(line):
                value = m.group(1)
                if value in index.gone_values[kind] and value not in ignored:
                    finding = {"file": rel, "line": number, "name": value, "kind": kind}
                    if finding not in findings:
                        findings.append(finding)
    return findings


def check(workspace):
    index = Index(workspace)
    result = {}
    for repo in sorted(p for p in workspace.iterdir() if (p / ".git").exists()):
        found = []
        for pattern in DOCS:
            for f in sorted(repo.glob(pattern)):
                if f.is_file():
                    found += check_doc(f, f.relative_to(repo).as_posix(), index)
        result[repo.name] = found
    return result


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    result = check(Path(argv[1]))
    if "--text" in argv:
        for repo, found in result.items():
            for f in found:
                print(f"{repo}/{f['file']}:{f['line']}  {f['kind']:<6} {f['name']}")
    else:
        print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
