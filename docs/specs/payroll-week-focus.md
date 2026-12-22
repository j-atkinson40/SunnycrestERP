# Payroll week Focus — spec

**James, 2026-12-21.** Committed verbatim from his paste of 2026-12-22.

⚠️ **THIS FILE IS THE AUTHORITY, NOT THE CHAT.** It lives here because the
original is in a Claude project the builder cannot read, and a spec that
cannot be opened is a spec that gets rebuilt from memory of a thread. Earlier
in this arc the same shape cost a round trip twice — a licensee spec sheet and
a prototype, both cited and both unreachable. Build from this copy; if it
disagrees with a recollection, it wins.

⚠️ **ONE CORRECTION IS ALREADY FOLDED IN**, and it is the only one: the shell.
An earlier draft said "full screen"; James withdrew it — *"what you asked for
was a Focus just like any other focus."* The shared Focus shell is unchanged.

---

Each payroll week is one self-contained Focus, like every other Focus in
Bridgeable (the shared Focus shell, unchanged). Nothing about a week lives
outside it.

1. **Entrance.** Opened from Opas ("week 44", "payroll", a date inside the
   week, "last week") or from the home note line for the week. Opens straight
   into the Focus, same shell as every other Focus (no full-bleed, no
   payroll-only chrome).

2. **Upload step.** The week's Payentry files are uploaded inside the Focus
   (Employee Hours required; Punch Location optional). If files are already
   in, show what arrived, when, and how (uploaded by whom; unknown rather than
   guessed), with "Replace this week's hours" while unapproved (server-gated).
   Later, emailed files land here automatically.

3. **Calculating.** Automatic after upload and after every answer. Says
   calculating / done / failed in plain words.

4. **Questions, one at a time.** "3 of 9", number keys, Back, Leave for now,
   Ask Tom. Each question names the person and shows: last 4 weeks' hours,
   last paid, status, union, department, rate, and one plain sentence on why
   it was flagged.

5. **Checks and approve.** Open findings, dues total, members paying; "Dues
   entered from: the workbook / Bridgeable's list"; Approve.

6. **Reports carousel.** Every report for the week as a full-page preview,
   clicked through: weekly payroll input sheet, weekly dues report; plus
   monthly dues by member and the R-115 when the week's check date closes a
   month. Each has Download (PDF), Print, Email. Email opens a draft
   (recipient, message, PDF attached) that a person reviews and sends; drafts
   are a platform layer, payroll is the first user. Every download, print and
   email is recorded as an outgoing copy.

7. **Reopening.** An approved week opens straight onto the carousel,
   read-only, with a short summary of the answers given.

**Decisions.** The week switcher stays only as a way to open another week's
Focus. No week page outside the Focus. Build order: **A+B → C+D → E → F+G**.
James looks at each on screen before the next.
