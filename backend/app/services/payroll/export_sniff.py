"""What kind of payroll export is this, decided from the BYTES.

⚠️ **THE WIRING DEFECT THIS EXISTS TO CLOSE.** `POST /weeks/upload` chose its
parser from a `format_key` form field defaulting to `"payentry"` — the key of
`column_mappings/payentry.json`, an old guessed layout for a CSV nobody
exports. The Focus never sent the field at all, so every upload Susan made took
the default and was refused by the unverified-mapping guard.

Meanwhile Payroll 3's Employee Hours PDF reader sat behind
`format_key == "payentry_employee_hours"`, a string that appeared **exactly
once in the whole tree: at its own definition.** Nothing passed it — not the
client, not a test, not a script. The parser was built, tested against the real
export (week 44: 25 people, 708.61 hours) and **unreachable from the product.**
CLAUDE.md §11, complete machinery behind an unprovisioned entrance.

⚠️ **SO THE SELECTOR MOVES TO THE CONTENT, AND NOT BECAUSE SNIFFING IS NICER.**
A client flag is a second place for the truth to live: the caller asserts what
it is sending, and a caller that says nothing — or says the wrong thing — picks
a parser for a file it does not match. The bytes cannot be wrong about
themselves. James, 2026-11-23: "chosen by file content, not by a client flag."

⚠️ **FILENAMES DECIDE NOTHING HERE.** `.pdf` is a claim by whoever named the
file, and the one case that matters is the one where it is wrong. The filename
is carried into the refusal sentence so a person can see which file was
rejected, and is never consulted to route one.

### 2026-12-07 — the container was not the report, and one case was WRONG

Payroll 6 needs each arriving attachment named as Employee Hours, Punch
Location or Payroll Register, because an email carries files nobody chose a
form field for. Until today this module answered a DIFFERENT question: it
reported the CONTAINER — pdf / workbook / text — and `%PDF-` returned
`employee_hours_pdf` unconditionally.

⚠️ **SO A PAYROLL REGISTER PDF WAS DETECTED AS EMPLOYEE HOURS.** Not a gap: a
wrong answer, stated confidently, on the most sensitive file the tenant has.
`/weeks/upload` would have handed a register to `import_hours`, which would
have raised `HoursParseError` and said "no pay lines found — is this a Payentry
Employee Hours report?" about a file that was never claimed to be one. The
refusal sentence would have been misleading rather than merely unhelpful.

⚠️ **THE MARKERS ARE THE PARSERS' OWN, IMPORTED RATHER THAN COPIED.** A
constant copied here is a second place for the truth to live, and the copy goes
stale the first time a parser's geometry moves — which is the exact defect
class this module's own history is made of. So the register test IS
`register_parser._is_header_row` over `register_parser.cluster_rows`, and the
hours test is the left-band `Employee Hours` row that `hours_parser` already
skips as a page header.

⚠️ **AND BOTH MARKERS ARE EVIDENCED TWICE, WHICH IS WHY THEY WERE CHOSEN.**
Each one is (a) relied on by a shipped parser that reproduces the real export's
figures, and (b) emitted by the anonymised fixture, so each is testable in CI.
The tempting marker — the words "Payroll Register" — is evidenced NEITHER way:
the register carries no title line, and the fixture's own `FOOTER_WORDS` are
deliberately shortened to `("Payroll", "Reg", ...)` because Courier is wider
than the register's font. A detector keyed on "Payroll Register" would pass
against the real file and fail against the fixture, or the reverse, and there
is no way to tell which from here.

⚠️ **NOT RE-VERIFIED AGAINST A REAL PDF IN THE SESSION THAT WROTE IT.** The
markers come from the shipped parsers and the fixtures, both of which were
measured against the real exports — they are not measured against one here.
`tests/test_payroll_real_files_local.py` carries the check that closes this,
behind the usual env vars, and it is a SKIP until somebody runs it with the
real files.
"""
from __future__ import annotations

from dataclasses import dataclass

#: `%PDF-`. Payentry's Employee Hours export.
_PDF = b"%PDF-"
#: OLE2 compound document — the `.xls` Punch Location export.
_OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
#: A zip, which is what a modern `.xlsx` is.
_ZIP = b"PK\x03\x04"

#: How far in a leading byte-order mark or stray whitespace may push the magic.
#: ⚠️ A REAL BOUND, NOT "SEARCH THE WHOLE FILE". A `%PDF-` occurring 40 kB into
#: a CSV is a CSV that mentions a PDF, and routing on it would be the
#: false-presence-from-a-substring defect.
_SLACK = 8

EMPLOYEE_HOURS_PDF = "employee_hours_pdf"
#: Payentry's Payroll Register. ⚠️ ALSO A PDF, which is the whole reason this
#: module had to stop answering with the container.
PAYROLL_REGISTER_PDF = "payroll_register_pdf"
PUNCH_LOCATION_WORKBOOK = "punch_location_workbook"
DELIMITED_TEXT = "delimited_text"
UNKNOWN = "unknown"

#: The three reports Payentry sends. Used by the inbound email door to decide
#: whether an attachment is one of ours; named here so the door and the upload
#: card cannot drift about what "recognised" means.
RECOGNISED_REPORTS = frozenset({
    EMPLOYEE_HOURS_PDF, PAYROLL_REGISTER_PDF, PUNCH_LOCATION_WORKBOOK})

#: How many pages of a PDF are read to identify it. ⚠️ A REAL BOUND. The
#: register runs to 256 pages and the identity is settled by page 1; reading
#: the whole document to answer "which report is this" would make the webhook's
#: own timeout the thing that decides whether mail is accepted.
_IDENTITY_PAGES = 1


@dataclass(frozen=True)
class Detected:
    """What the bytes are, and the sentence to say if we cannot use them."""

    kind: str
    #: Plain, and it NAMES WHAT WAS EXPECTED. "Unsupported file type" tells a
    #: person nothing they can act on; the whole value of a refusal is the next
    #: step it hands them.
    why: str


def _starts_with(content: bytes, magic: bytes) -> bool:
    return content[: _SLACK + len(magic)].find(magic) != -1


def _looks_like_text(content: bytes) -> bool:
    """A delimited text export — the legacy mapped-CSV path.

    ⚠️ DECIDED ON A SAMPLE, AND THE SAMPLE IS DECLARED. A NUL byte in the first
    8 kB means binary; everything else that decodes as UTF-8 is treated as
    text. A 40 MB file is not scanned to answer a question the first page
    settles.
    """
    head = content[:8192]
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


#: The row the Employee Hours export prints at the top of every page, in the
#: name band. ⚠️ NOT INVENTED HERE — `hours_parser` skips exactly this string
#: as a page header, which is the evidence the real export carries it.
_HOURS_HEADER = "Employee Hours"


def _hours_marker(rows) -> bool:
    """Does a left-band row open with `Employee Hours`?

    The name band is everything left of the Home Dept column, which is how
    `hours_parser` itself reads a name. Importing the bound rather than
    restating it keeps the two from drifting.
    """
    from app.services.payroll.hours_parser import COLUMN_TOLERANCE, X_HOME

    left = X_HOME - COLUMN_TOLERANCE
    for row in rows:
        words = [w for w in row if w["x0"] < left]
        if not words:
            continue
        text = " ".join(w["text"] for w in words).replace("\xa0", " ")
        if text.startswith(_HOURS_HEADER):
            return True
    return False


def _register_marker(rows) -> bool:
    """Does any row look like a check block's `Code … Hours … Amount` head?

    ⚠️ THE PARSER'S OWN PREDICATE, not a copy of it. `_is_header_row` is what
    `parse_register` uses to find where each check starts, so if this agrees
    with it the detector and the parser cannot disagree about what a register
    is.
    """
    from app.services.payroll.register_parser import _is_header_row

    return any(_is_header_row(row) for row in rows)


def _identify_pdf(content: bytes, name: str) -> Detected:
    """Which of Payentry's two PDF reports is this — or neither.

    ⚠️ **NEITHER IS A REAL ANSWER AND IT IS NOT AN ERROR.** A PDF that is
    neither report is the ordinary case for an email door: a cover letter, a
    signature image, a tax notice. It returns UNKNOWN with a sentence, and the
    caller decides whether that is a refusal or just an attachment to ignore.
    """
    # ⚠️ LAZY, AND DELIBERATELY SO. `pdfplumber` pulls in `pdfminer.six` and
    # costs real import time; `detect` is also called on workbooks and CSVs,
    # which must not pay for it.
    from io import BytesIO

    import pdfplumber

    from app.services.payroll.register_parser import cluster_rows

    try:
        with pdfplumber.open(BytesIO(content)) as pdf:
            if not pdf.pages:
                return Detected(UNKNOWN, f"{name} is a PDF with no pages.")
            rows = cluster_rows(pdf.pages[0].extract_words())
    except Exception:
        # ⚠️ BARE, AND THE REASON IS THE CALLER. `pdfplumber` raises several
        # unrelated types for a truncated, encrypted or malformed file, and an
        # inbound door that 500s on a malformed attachment hands the sender
        # control of the response. Every one of them means the same thing to a
        # person: this did not open.
        return Detected(
            UNKNOWN,
            f"{name} starts like a PDF but could not be opened as one.")

    hours = _hours_marker(rows)
    register = _register_marker(rows)

    # ⚠️ **BOTH IS REFUSED RATHER THAN RANKED.** One file carrying both reports'
    # markers is a file this does not understand, and picking the first branch
    # would turn "I cannot tell" into a confident wrong answer — which is the
    # defect this whole change exists to remove. It has never been seen; it
    # gets a branch anyway, because the cost of the branch is three lines and
    # the cost of guessing is a register parsed as hours.
    if hours and register:
        return Detected(
            UNKNOWN,
            f"{name} carries the markers of BOTH the Employee Hours report and "
            "the Payroll Register, so it cannot be identified. Send the two "
            "reports as separate files.")
    if hours:
        return Detected(EMPLOYEE_HOURS_PDF, "")
    if register:
        return Detected(PAYROLL_REGISTER_PDF, "")
    return Detected(
        UNKNOWN,
        f"{name} is a PDF, but not one Payentry's payroll exports produce. "
        "Expected the Employee Hours report or the Payroll Register.")


def detect(content: bytes, *, filename: str | None = None) -> Detected:
    """Classify an upload from its bytes alone."""
    name = filename or "the file"

    if not content:
        return Detected(UNKNOWN, f"{name} is empty.")

    if _starts_with(content, _PDF):
        # ⚠️ **NO LONGER A CONSTANT RETURN.** This branch said
        # `EMPLOYEE_HOURS_PDF` for every PDF ever handed to it. See the
        # module docstring.
        return _identify_pdf(content, name)

    if _starts_with(content, _OLE2) or _starts_with(content, _ZIP):
        return Detected(
            PUNCH_LOCATION_WORKBOOK,
            f"{name} is a spreadsheet. The hours for a week come from "
            "Payentry's Employee Hours PDF; the Punch Location workbook is a "
            "separate, optional file and is not the hours export.",
        )

    if _looks_like_text(content):
        return Detected(DELIMITED_TEXT, "")

    return Detected(
        UNKNOWN,
        f"{name} is not a file this can read. Expected Payentry's Employee "
        "Hours export, which is a PDF.",
    )
