# Chat-first design (v2 direction)

Vision from Timothy, 2026-12-09: "like a chat app, almost, that can take in
information and then adapt it to search."

## Hard rule: never ask for more information

(Timothy, 2026-12-09) The AI does not ask for nicknames, extra dates,
spelling variants, or anything else. It searches with whatever the user
gave — a name alone is enough — and presents what it finds. If the user
volunteers more in chat, it uses it; it never solicits it. Ambiguity is
handled by searching more variants, not by questioning the user.

## The simplest build for an older person

One window, three things on it:

1. **One big text box** — "Type a name, or drop a family tree file here."
   Whatever they type is enough. No form, no required fields.
2. **One big button** — "Find photos."
3. **Results as a conversation** — one person at a time, big photo,
   big "That's them / Not them" buttons.

Everything else is hidden from them:

- No API key screens. Whoever sets it up (family/helper) puts the search
  and AI keys in a config file once; the user never sees them.
- No settings, no file-format choices, no export dialogs. Progress saves
  itself; the finished tree is written automatically as a new file.
- No questions from the AI (see hard rule above).

Tech: keep the single-file Python program already built (standard
library only, Tkinter window, works on a Mac with Python 3), strip its
window down to the three elements above, and package that one file as a
double-click Mac .app (PyInstaller or Platypus) so there is no Terminal
and nothing to install. That is the whole build — anything more is
features, not simplicity.

## How a session feels for the older person using it

1. They drop the .ged file onto the window (or pick it). No settings first.
2. The assistant speaks in plain sentences, one person at a time:

   > I found 41 people in your tree. 5 already have photos, 36 do not.
   > Shall we start with John Henry Miller (1904-1961)?

3. They can type — or dictate, using the Mac's built-in dictation — anything
   they remember, in ordinary words:

   > "Everyone called him Bud. He lived in Springfield most of his life.
   >  His wife was Mary. I think there is a yearbook photo somewhere."

4. If the user happens to mention extras in chat, the AI quietly turns
   them into search hints: nicknames and alternate spellings,
   spouse/parent/child anchor names, extra places, occupation, military
   unit, school. It does not ask about any of this, and it does not ask
   permission to search — it just searches, using every name shape that
   fits the words given (first+last, first+middle+last, and so on).

5. Results come back as chat cards, one at a time, big photo, big buttons:
   - the candidate photo (thumbnail from the search API)
   - why it might match, in words: "Name matches. Born 1904, died 1961,
     Springfield. Wife Mary is named in the obituary on the same page."
   - AI match estimate with the *reasons*, never just a number
   - Buttons: **That's him** / **Not him** / **Not sure — save for later**

6. "Not him" teaches it: that source/result is hidden, the reason is noted
   ("wrong dates — that's his son"), and the next search adapts.
   "That's him" saves the photo, records where it was found (source
   citation), and — only at the end, or on demand — writes a NEW .ged
   with the verified photos attached. The original file is never changed.

7. Progress is saved automatically. They can close it, come back tomorrow,
   and it says: "We finished 9 people last time. Ready to pick up with
   Mary Ellen Miller?"

## What the AI is for (and not for)

For: understanding chat clues, generating name/spelling variants,
building and adapting queries, ranking text candidates with reasons,
summarising obituaries and pages, spotting likely duplicate people in
the tree, explaining everything in plain language.

Not for: facial recognition, identifying living people, auto-attaching
anything. A human always confirms a photo, using at least three matching
facts (name + a date + a place or a relative).

## Built-in safeguards

- People who may be living (no death record, born within 100 years) are
  skipped by default; the assistant explains why if asked.
- Same-name traps are called out: real trees routinely contain two
  different men with the same name a generation apart, and duplicate
  entries for one and the same person.
- Every accepted photo keeps its source, so the tree stays trustworthy.

## Suggested build phases

- Phase 1 (done): parser, missing-photo report, search links, optional
  search API + AI scoring, verified-photo attach that writes a new .ged.
- Phase 2: the chat window above — one person at a time, clue intake,
  query variants, That's him / Not him cards, resume-where-you-left-off.
- Phase 3: wrap as a proper Mac .app (double-click, no Terminal at all),
  macOS dictation + read-aloud, family-group searches (spouses and
  siblings searched together, which finds group photos), and a
  yearbook/newspaper deep-search mode.
