# Repo banners

Every repo shows a banner under its README's title: `docs/banner.svg`, 1280 by 360, drawn in one
look so the repos read as one family on Forgejo and on GitHub. `banner.py` draws them from
`banners.json`.

```bash
ops/banner/banner.py list                 # the repos that have a spec
ops/banner/banner.py write <repo>         # write <repo>/docs/banner.svg (--all for every repo)
ops/banner/banner.py readme <repo>        # put the image line under the README's first heading, once
ops/banner/banner.py check                # every spec fits, every banner on disk is current
```

## A new repo

1. Add its entry to `banners.json`: `family` (which sets the colour: `library` violet, `cluster`
   sky, `mcp` teal, `app` orange, `skills` amber), a short `label`, the `title`, two `lines` that
   say what it is, the `alt` text (what the picture shows, for someone who cannot see it), and a
   `figure` of one of three kinds: `chips` (2 to 8 words), `card` (2 to 6 rows; a row is one plain
   line, or a coloured word and what it stands for) or `flow` (3 or 4 steps and an optional `note`).
2. `banner.py check` says what does not fit; shorten the words, not the type.
3. `banner.py write <repo>` and `banner.py readme <repo>`, then look at the result: render it
   (`rsvg-convert -w 1280 docs/banner.svg -o /tmp/b.png`) or open the README on Forgejo.
4. Commit `docs/banner.svg` and the README in the repo, and `banners.json` here.

The figure should show something true of the project (its real tool names, its real steps, a
real result), never decoration. A README that already has a picture keeps it; the banner goes
above it.

## Cards, and the profile page

A spec may have a `card` line and another spec may list it under `cards`: `write` then also
draws each listed repo as a card (640 by 200: the bar, the label, the name and the `card` line,
no figure) into `docs/cards/` beside the banner. Cards are for a row of several, where a full
banner's figure would be too small to read.

The one user today is the GitHub profile page (`blantz777`, whose spec has `dir` because it is
not in this workspace): its banner stands in place of a title, and its "Featured" row shows six
cards, each linked to its repo. The chips of its banner are counts (services, apps, MCP servers,
libraries, skills): **when a repo is added to the profile's tables, correct the count in
`banners.json` and run `banner.py write blantz777`.**

Three banners were drawn by hand in the same look before the tool existed (`blantz-marketplace`,
`agent-update`, `java-runner`; marked `by_hand`): `write` leaves them alone and `check` only
makes sure they are there.

The text is real text in the viewer's own system fonts, so a banner is a few kilobytes, sharp at
any size, and readable by a screen reader through its title and description.
