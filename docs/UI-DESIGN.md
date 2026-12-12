# UI design — Material 3 audit (web)

Guidance source: the `material-design-3-ui` skill (semantic tokens →
components → states → accessibility; adaptive layout; no “rounded = M3”).
This is a web implementation of M3 *semantics*; no claim of official library
parity. Audit rule from the skill: any 0 in component semantics, states &
feedback, or accessibility blocks release.

## Design intent

Primary job: **talk and move files between my own devices, fast, on any
network** — chat is the home surface, Files and Connect are first-class
destinations (not settings buried in menus). Visual language: calm surfaces,
one expressive primary, Telegram-familiar bubbles, M3 navigation bar on
mobile / navigation drawer-list on desktop.

## Semantic token map (light → dark)

```
surface            #fef7ff → #141218      surface-container    #f3edf7 → #211f26
on-surface         #1d1b20 → #e6e0e9      on-surface-variant   #49454f → #cac4d0
primary            #6750a4 → #d0bcff      on-primary           #fff    → #381e72
primary-container  #eaddff → #4f378b      on-primary-container #22005d → #eaddff
error / error-container …                 outline / outline-var …
bubble-other (=surface)                   bubble-mine (=primary-container)
```
Components reference roles only. Theme: follows OS by default; header toggle
forces light/dark (persisted). Wallpaper: subtle dot grid over
surface-container gradient behind bubbles.

## Component map

| Surface | M3 component | Notes |
|---|---|---|
| Chat list | navigation drawer list items (48dp avatar, one-line + supporting, trailing time/badge) | selected = primary-container |
| Composer | filled text field (rounded-26 container) + icon buttons + filled circular send | mic⇄send swap by content |
| Messages | custom bubbles (Telegram-learned, M3-contained) | own = primary-container right-aligned |
| Attach / room menu / emoji | menus & popovers (dismiss on outside tap) | |
| New chat / rename / folder | dialog with text field | promise-based, Esc cancels |
| Destructive actions | error-container buttons + confirmation dialog | delete chat/message/file, delete-all |
| Feedback | snackbar (bottom, above nav bar on mobile) | uploads, errors, copies |
| Mobile nav | navigation bar (indicator pill = primary-container) | hidden inside an open chat |
| Files | list/grid views, breadcrumb chips row, search field, sort menu | send-to-chat = tonal action |
| Connect | cards (surface, outline-variant border) + QR + URL list rows | |
| Call | full-screen scrim, PiP self-view (mirrored), filled accept / error end | |

## Adaptive behavior

- **<900px:** single pane. Chat list ↔ chat slide (display-toggle + slide-in;
  the earlier transform-off-canvas approach caused layout overflow breaking
  dialogs — caught by emulation, fixed). Bottom navigation bar; composer
  respects `safe-area-inset-bottom`; hides nav inside a chat.
- **≥900px:** list-detail — persistent 336px drawer + main pane that swaps
  Chat/Files/Connect. Width improves productivity (more context), not stretch.
- Chat max bubble width `min(74%,620px)` keeps long lines readable on desktop.

## States & feedback (each reachable by user action)

default/hover/focus-visible/pressed on interactive elements · selected room ·
unread badge · typing indicator (animated, reduced-motion off) · presence
lines · upload progress + cancel + error-retry row · empty states (chat list,
chat, folder) with next-step CTA · loading (connecting dot + optimistic
bubbles) · lock screen (401 → PIN) · call states (calling/incoming/connected
timer/ended) · drag-over drop hint · snackbar errors with recovery hint
(e.g. mic blocked → opens Connect guide). The one deliberate gap: no skeleton
screens (page is 27 KB gz over LAN; connection dot communicates loading).

## Accessibility

Targets ≥44–48px (emoji grid 44px, reactions ≥28px chips inside large bubbles
— flagged, acceptable for secondary action) · labels/`aria-label` on icon
buttons · `aria-live` for typing + snackbar status · focus-visible outlines ·
keyboard: Enter sends, Shift+Enter newline, dialogs trap natively ·
`prefers-reduced-motion` disables animations · bubbles keep ≥4.5:1 by using
paired on-/container roles · name input reachable by change-event, not only
the first-run dialog (dialog is Esc-dismissable without trapping the user).

## Self-audit (0–2 per skill)

| Category | Score | Evidence / concrete issue |
|---|---:|---|
| Task clarity | 2 | Chat is home; Files/Connect one tap away on both layouts |
| Information hierarchy | 2 | brand/presence chrome quiet; bubbles carry content |
| Component semantics | 2 | dialogs for confirm/prompt, menus for actions, nav bar for destinations |
| Token discipline | 2 | roles only; dark mirrors light set |
| Adaptive behavior | 2 | verified at 412px (Pixel) and 1440px; overflow bug found+fixed via emulation |
| States & feedback | 2 | see list above; every async op surfaces progress/result |
| Accessibility | 1 | strong basics, but no automated axe run and no screen-reader pass yet — honest 1 until rung-4 device with TalkBack |
| Expressive restraint | 2 | expression limited to brand gradient, call screen, avatar hues |

No zero in the three gating categories. The accessibility 1 is the known
pre-release gap, stated rather than inflated.

## Deliberate departures

Bubbles instead of M3 list-only messaging (Telegram-learned pattern the brief
asked for); filled circular mic/send hybrid (one-thumb chat pattern);
emoji glyphs as text (no icon font fetch — offline constraint wins).
