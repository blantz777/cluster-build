// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 Brian Lantz

// Renovate's whole configuration for the ai org (cluster-build#22): one global file here, no
// renovate.json in the repos (requireConfig optional, no onboarding PRs). run.sh runs it on
// Saturdays (launchd agent net.blantz.renovate-weekly); the Forgejo account is `renovate`.
module.exports = {
  platform: 'forgejo',
  endpoint: 'http://synology.blantz.net:3000/api/v1',
  // The token comes from RENOVATE_TOKEN (run.sh reads ~/.config/renovate/token).
  gitAuthor: 'Renovate <renovate@synology.blantz.net>',
  repositories: [
    'ai/Ai-router', 'ai/app-commons', 'ai/build-logic', 'ai/cloud-chat', 'ai/cluster-build', 'ai/evals',
    'ai/frontend-protocols', 'ai/git-agent', 'ai/ingest-watcher', 'ai/mcp-api', 'ai/mcpclient',
    'ai/bible', 'ai/maze-maker', 'ai/mcpsample', 'ai/mcpserver', 'ai/mealie-helper', 'ai/music-maker', 'ai/poster-maker', 'ai/rag-common', 'ai/spot-the-difference', 'ai/trivia-quiz', 'ai/java-tips', 'ai/resume-tailor', 'ai/who-am-i', 'ai/job-finder', 'ai/java-runner', 'ai/code-quiz',
    'ai/reranker', 'ai/spock', 'ai/word-search',
    // The MCP servers with builds of their own (no build-logic, so their plugin pins are theirs).
    'ai/forgejo-mcp', 'ai/api-compat-mcp', 'ai/pit-mcp', 'ai/apache-mcp',
  ],
  // Updating the Gradle wrapper runs the repo's own gradlew (our repos, so trusted).
  allowedUnsafeExecutions: ['gradleWrapper'],
  onboarding: false,
  requireConfig: 'optional',
  baseDir: process.env.HOME + '/ai-env/renovate/work',

  // CI's one runner checks a PR at a time: at most 3 Renovate PRs open across the org, 2 new an
  // hour (run.sh runs hourly 10:05-13:05 on Saturdays, so up to 8 a week while slots are free).
  prConcurrentLimit: 3,
  prHourlyLimit: 2,
  branchConcurrentLimit: 3,
  branchPrefix: 'renovate/',
  labels: ['dependencies'],
  // Nothing merges itself: CI's check gates, you merge. Deploys stay by hand.
  automerge: false,
  // A new release waits 3 days (a bad release is usually pulled by then).
  minimumReleaseAge: '3 days',
  dependencyDashboard: false,
  // Plain update PRs; the vulnerability ones come from depscan's issues.
  osvVulnerabilityAlerts: false,

  // The understand-anything Claude Code plugin isn't a package Renovate knows: its version is pinned
  // in cluster-build's ops/ci/understand-anything.version and read here from its GitHub releases
  // (cluster-build#25). Merging the bump is the update: ua-update.sh installs and builds the pinned
  // version on its next run (ops/ci/install-ua-plugin.sh).
  customManagers: [
    {
      customType: 'regex',
      managerFilePatterns: ['/^ops/ci/understand-anything\\.version$/'],
      matchStrings: ['^(?<currentValue>\\d+\\.\\d+\\.\\d+)\\s*$'],
      depNameTemplate: 'Egonex-AI/Understand-Anything',
      datasourceTemplate: 'github-releases',
      extractVersionTemplate: '^v(?<version>.*)$',
    },
  ],

  packageRules: [
    // Minor and patch bumps: one PR per repo; majors one each (the default).
    {
      matchUpdateTypes: ['minor', 'patch'],
      groupName: 'minor and patch updates',
      groupSlug: 'minor-patch',
    },
    // Families move together, whatever the update type.
    {
      matchPackageNames: ['/^org\\.springframework\\.boot([:.]|$)/'],
      groupName: 'Spring Boot',
      groupSlug: 'spring-boot',
      prBodyNotes: [
        "The libraries' `jacksonVersion` must equal this Boot's managed `jackson-2-bom`: Renovate leaves it alone, so set it by hand in the same change (cluster-build#22). Drop build-logic's Tomcat override once Boot manages a newer Tomcat than it pins.",
      ],
    },
    { matchPackageNames: ['/^dev\\.langchain4j[:.]/'], groupName: 'LangChain4j', groupSlug: 'langchain4j' },
    { matchPackageNames: ['/^org\\.(junit|mockito|assertj)[:.]/'], groupName: 'test libraries', groupSlug: 'test-libs' },
    { matchManagers: ['gradle-wrapper'], groupName: 'Gradle wrapper', groupSlug: 'gradle-wrapper' },
    { matchManagers: ['npm'], matchUpdateTypes: ['minor', 'patch'], groupName: 'npm minor and patch', groupSlug: 'npm-minor-patch' },
    {
      matchManagers: ['pip_requirements', 'pep621'],
      matchUpdateTypes: ['minor', 'patch'],
      groupName: 'Python minor and patch',
      groupSlug: 'python-minor-patch',
    },

    // Our own libraries on Maven Central (cluster-build#88): their own PR, and no waiting, since we
    // publish them ourselves. `ops/release/release.py bump <library>` does the same by hand.
    {
      matchPackageNames: ['/^net\\.blantz[:.]/'],
      groupName: 'our libraries',
      groupSlug: 'net-blantz',
      minimumReleaseAge: '0 days',
    },

    // Kept by hand (cluster-build#22):
    // - Jackson 2: the libraries' jacksonVersion follows Boot's jackson-2-bom (see the Boot note).
    { matchPackageNames: ['/^com\\.fasterxml\\.jackson[:.]/'], enabled: false },
    // - langchain4j-mcp (mcpclient, mcpserver) stays on the -betaNN line, not the BOM's stable one.
    {
      matchPackageNames: ['dev.langchain4j:langchain4j-mcp'],
      matchCurrentValue: '/-beta\\d+$/',
      allowedVersions: '/-beta\\d+$/',
    },
    // - git-agent's scaffolds are what every generated app starts from: change them on purpose,
    //   with create_app runs, not as a bump (git-agent#24).
    { matchFileNames: ['src/main/resources/scaffolds/**'], enabled: false },
    // - ingest-watcher forces DJL 0.28.0: later releases have no osx-x86_64 build, and mini3 is an
    //   Intel Mac.
    { matchPackageNames: ['/^ai\\.djl[:.]/'], enabled: false },
    // - the understand-anything plugin: its own PR, so its release notes are read on their own
    //   and a bump is tried on one repo's graph before it's merged.
    { matchPackageNames: ['Egonex-AI/Understand-Anything'], groupName: 'understand-anything plugin' },
    // - build-logic's pins with reasons (tomcat.version, Logback) are ext[] properties Renovate
    //   doesn't read, so it can't move or drop them.
  ],
};
