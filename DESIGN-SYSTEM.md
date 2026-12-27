# BPM Tagger design system

How the web UI is put together, and how to add to it without it drifting apart again.

Where things live:

| What | Where |
|---|---|
| Colours, type sizes, corners, spacing, timings | `frontend/src/styles/tokens.css` (the only file with raw values) |
| Shared controls and page patterns | `frontend/src/styles/design-system.css` |
| Sidebar, bottom tabs, player bar, sheets | `frontend/src/styles/shell.css` |
| Run, Listen, strobe, ruler, tap pad | `frontend/src/styles/player.css` |
| Home, sign-in | `home.css`, `login.css` in the same folder |
| Primitives (`Icon`, `Segmented`, `Sheet`, `Strobe`, `TempoRuler`, `QrCode`) | `frontend/src/ui/` |
| Components that know about songs | `frontend/src/components/` |

`src/ui/tokens.test.ts` fails when a component writes its own font size, corner radius, colour or
uppercase label. If a token is missing, add it to `tokens.css` and say what it means there.

## The idea

The app does one unusual thing: it holds a song to your feet. A turntable does the same with its pitch
slider and the strobe dots on the platter's rim, which stand still when the speed is right. The interface
borrows those two parts and keeps everything else quiet.

- **The strobe** says whether the lock is holding. Still and lit: on pace. Drifting: off pace, faster the
  further away. It is the one bold element; nothing else competes with it.
- **The tempo ruler** is how a pace is set. Your library stands on it as bars, so choosing a pace and
  seeing whether you own the music for it are one action.
- **The tempo figure** is the largest thing on a page that has one.

## Rules

1. **The accent means playing, locked, or the thing to press.** Not links, not headings, not decoration,
   not "selected". One filled accent button per page.
2. **Selection is tone, not colour.** A chosen tab, chip or menu item gets a raised surface.
3. **Lists are rows on the page, not cards.** A hairline between rows is enough. Panels are for a group
   that acts as one thing, and never go inside another panel.
4. **Show the exception.** A row says "Missing" or "review"; it doesn't say "In library" or "ok" on every
   line. A count of zero is left out.
5. **Row actions appear on hover or focus**, and are always there on a touch screen.
6. **Status has its own colours** (`--ok-*`, `--warn-*`, `--err-*`, `--info-*`), always beside a word or an
   icon, never colour alone.

## Type

One variable typeface, **Archivo**, self-hosted. Its width axis does what a second typeface usually does:
normal width for reading, condensed and heavy (`font-stretch: 62–76%`, weight 750–800) for tempo figures.
Digits are tabular everywhere. `--font-code` is for file paths, keys and code only, never for
numbers or labels.

| Token | Size | Use |
|---|---|---|
| `--fs-2xs` | 11 | axis ticks, counters |
| `--fs-xs` | 12 | secondary lines |
| `--fs-sm` | 13 | controls, hints, table cells |
| `--fs-md` | 14 | body, song titles in rows |
| `--fs-lg` | 17 | section headings |
| `--fs-xl` | 21 | sheet titles, BPM in a row |
| `--fs-2xl` | 28 | page titles |
| `--fs-3xl` | 40 | tempo figures |
| `--fs-4xl` | 64 | the page's one big figure |

## Colour

OKLCH, a petrol ground with a hi-vis accent, in a dark and a light theme (`<html data-theme="light">`).

| Group | Tokens |
|---|---|
| Ground | `--bg`, `--surface`, `--surface-2`, `--thumb` (raised), `--border`, `--border-strong`, `--row-hover` |
| Text | `--text`, `--muted` |
| Accent | `--accent` (fills), `--accent-2` (text), `--on-accent` (ink on a fill), `--accent-soft`, `--accent-soft-strong`, `--accent-border` |
| Charts | `--bar`, `--bar-dim`, `--wave` |

People can change the accent's hue (`--accent-h`, 50 by default) and nothing else, so lightness and
contrast hold for every hue. Check both themes: `--thumb` is lighter than its surroundings in both, which
makes it wrong for bars on a light panel. That is what `--bar` is for.

## Shape

A corner says what a thing is: `--radius-mark` (3) for bars and badges, `--radius-control` (8) for what you
press or type in, `--radius-surface` (14) for panels and covers, `--radius-sheet` (22) for what arrives
over the page, `--radius-round` for chips, switches and play buttons. Shadows only under things that float.

## Motion

Things move because someone did something, or because a beat is playing. Pages don't fade in and lists
don't cascade.

| Token | Time | For |
|---|---|---|
| `--dur-press` | 110ms | feedback under the finger (buttons sink slightly) |
| `--dur-move` | 220ms | something changed place or state: the switch's thumb, a lock closing, a colour |
| `--dur-sheet` | 320ms | a surface arriving; up from the edge on a phone, in place on a desktop |
| `--beat` | set per song | anything that loops: the strobe's flash, the BPM dot |

`--ease-out` for nearly everything, `--ease-snap` where something clicks into place. With *reduced motion*
nothing travels or loops, and each state still reads from colour and shape.

## Parts

**Buttons** `btn` + `btn-primary` (one per page), `btn-ghost` (the usual one), `btn-soft`, `btn-danger`,
`btn-bare`; sizes `btn-sm`, `btn-md`, `btn-lg`. Icon only: `icon-btn` with an `aria-label`. Wrap a label
in `btn-label` if it may drop on a phone, and give the button an `aria-label` then.

**Choosing one of a few** `<Segmented kind="tabs | radio | toggle">` where the options swap what you see;
`filter-pill` chips where they narrow a list or there are more than four.

**Over the page** `<Sheet title onClose wide>` for every dialog. It traps focus, closes on Escape and on
the scrim, and puts focus back. Leave `onClose` out for a question that must be answered.

**Songs** `<SongRow>` in album order, `tracks-row` in the Library, `pl-track-row` in a playlist. BPM sits
at the right in `bpm-figure`. `<QueueActions>` for Play, Shuffle and Add to queue on any list.

**Pace** `PaceDial`, `PaceRuler` and `PacePresets` from `components/Pace.tsx`, shared by Home and Run.

**Detection** `<DetectorBar>`: each detector's reading as a dot on one scale, with the BPM in use marked.

**Page furniture** `<PageHeader title subtitle tabs actions>`, `section-label` for a heading with a note,
`<Pagination>`, `<EmptyState>` (says what to do next), `<LoadError>` (has a retry), `badge` and `chip` for
status.

**Icons** `<Icon name>` only. New ones go in `ui/Icon.tsx`, drawn on 24×24 with a 1.9 stroke. No emoji and
no typed symbols (♪ ★ ✕ →) as icons.

## Layout

- Above 1100px a sidebar, grouped by what people come to do: Play, Organize, Detect, System. Below it,
  tabs along the bottom and a **More** sheet.
- Run and Listen fit one screen on a phone and never scroll. Test them at 390×844 and 360×640, with a song
  playing and without.
- Nothing scrolls sideways except chip rows and the ruler. Touch targets are at least 42px on phones.

## Words

Sentence case. Plain verbs. Buttons say what happens ("Save for offline", "Use this BPM") and keep the
same name all the way through. Say *songs* when playing and *tracks* when managing files. Join facts with
commas, not dots or dashes. Errors say what went wrong and what to do about it.
