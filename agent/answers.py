"""Answers for application forms, and where each one comes from.

Every form question is matched to an answer key (config/question_patterns.yaml)
and handled by the key's source:

  confirmed          Facts the user has confirmed: name, contact, work
                     authorization, sponsorship, salary, start date, ...
                     Used word for word. While one a form needs is unset, the
                     form is not prepared.
  drafted            Free text for this job ("Why us?"). Claude drafts it from
                     resume facts only and the user reviews it before submit.
  optional_personal  Gender, ethnicity, veteran and disability questions. The
                     user's saved choice, or "decline to answer" if none.
  legal              Arbitration, certifications, policy acknowledgements.
                     Always left for the user.
  per_job            Depends on the company ("Have you interviewed with us
                     before?", referrals): Claude asks the user each time.
  unknown            No pattern matched. A saved answer the user gave before is
                     reused; otherwise Claude asks, then saves the answer.

Some questions are always asked, whatever is saved:
  - Work authorization and sponsorship questions that do not ask exactly what
    the saved answers state. authorized_to_work is the US answer and
    require_sponsorship covers now or in the future, so a question about
    another country, about "the job's country" for a job not only in the US,
    about a visa, permit or citizenship, or about "now" alone when
    sponsorship is needed later, is asked. "Authorized ... without
    sponsorship" is derived only where both answers settle it.
    The same goes for negated wording ("I do not require sponsorship") and
    stronger claims ("authorized to work for any employer").
  - Conditional follow-ups ("If you answered ...", "If you're not ...").
  - Office and relocation questions that name days, a share of time, a place
    or a requirement to accept.
  - Questions whose options add a fact to the saved yes or no ("Yes, I'm
    currently located here"), or where the saved answer is not the kind of
    answer the question asks for.

Private answers live in the profile folder (git-ignored, see config/profile.py):
  profile/personal_info.yaml      name and contact details, links, education
  profile/screening_answers.yaml  work authorization, sponsorship, salary, ...
  profile/learned_answers.yaml    answers to questions no pattern knows
The files in profile.example/ list every key with no values.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from agent.tools.location import parse_location, places_named
from agent.tools.question_matcher import QUESTION_PATTERNS, fuzzy_match_option, match_question
from config.profile import LEARNED_FILE, PERSONAL_FILE, SCREENING_FILE, profile_dir


DRAFTED_KEYS = frozenset({
    "why_company", "cover_letter", "additional_info", "data_model_description",
    "testing_documentation", "deadlines",
})
OPTIONAL_PERSONAL_KEYS = frozenset({
    "gender", "hispanic_latino", "race_ethnicity", "veteran_status", "disability_status",
})
LEGAL_KEYS = frozenset({"legal_agreement", "ai_policy"})
PER_JOB_KEYS = frozenset({"previous_interview", "recent_applications", "referral"})

# Needed for every application, whatever the form asks.
BASELINE_KEYS = (
    "first_name", "last_name", "email", "phone", "authorized_to_work", "require_sponsorship",
)

# Greenhouse fills these from the standard section of the form.
STANDARD_FIELDS = ("first_name", "last_name", "email", "phone")

DECLINE = "decline"


def source_of(key: str | None) -> str:
    if key is None:
        return "unknown"
    if key in LEGAL_KEYS:
        return "legal"
    if key in PER_JOB_KEYS:
        return "per_job"
    if key in DRAFTED_KEYS:
        return "drafted"
    if key in OPTIONAL_PERSONAL_KEYS:
        return "optional_personal"
    return "confirmed"


def _normalize_question(text: str) -> str:
    text = re.sub(r"['\u2019]", "", text.lower())
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", text)).strip()


def _as_text(value) -> str | None:
    """A usable answer, or None for missing, null or blank values."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "Yes" if value else "No"
    text = str(value).strip()
    return text or None


def _parse_yes_no(value) -> bool | None:
    text = (_as_text(value) or "").lower()
    if text in {"yes", "y", "true"}:
        return True
    if text in {"no", "n", "false"}:
        return False
    return None


class AnswerError(Exception):
    """The answer files are missing something or contradict themselves."""


class MissingAnswers(AnswerError):
    def __init__(self, keys: list[str], where: str = ""):
        self.keys = sorted(set(keys))
        suffix = f" ({where})" if where else ""
        super().__init__(
            "These answers must be confirmed before a form is prepared"
            f"{suffix}: {', '.join(self.keys)}. Set them in profile/{PERSONAL_FILE} or "
            f"profile/{SCREENING_FILE} (see profile.example/)."
        )


@dataclass
class AnswerBank:
    personal: dict = field(default_factory=dict)
    screening: dict = field(default_factory=dict)
    learned: dict = field(default_factory=dict)

    @classmethod
    def load(cls, config_dir: Path | None = None) -> "AnswerBank":
        """Read the answer files from the profile folder (or ``config_dir``)."""
        config_dir = profile_dir() if config_dir is None else config_dir

        def read(name: str) -> dict:
            path = Path(config_dir) / name
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return {}
            if data is None:
                return {}
            if not isinstance(data, dict):
                raise AnswerError(f"{path} must be a mapping of keys to answers")
            return data

        bank = cls(read(PERSONAL_FILE), read(SCREENING_FILE), read(LEARNED_FILE))
        bank.check_consistency()
        return bank

    def value(self, key: str) -> str | None:
        """The confirmed answer for a key, or None while unset."""
        if key == "require_sponsorship":
            answers = set(self.sponsorship_answers().values())
            return ("Yes" if answers.pop() else "No") if len(answers) == 1 else None
        for source in (self.screening, self.personal):
            if key in source:
                text = _as_text(source[key])
                if text is not None:
                    return text
        if key == "legal_name":
            first, last = self.value("legal_first_name"), self.value("legal_last_name")
            if first and last:
                return f"{first} {last}"
        if key in ("legal_first_name", "legal_last_name"):
            return self.value(key.replace("legal_", ""))
        return None

    def sponsorship_answers(self) -> dict[str, bool]:
        """Every place the sponsorship answer is set (see config/candidate.py)."""
        found = {
            "NEEDS_VISA_SPONSORSHIP": _parse_yes_no(os.environ.get("NEEDS_VISA_SPONSORSHIP")),
            f"{SCREENING_FILE} require_sponsorship": _parse_yes_no(self.screening.get("require_sponsorship")),
            f"{PERSONAL_FILE} needs_visa_sponsorship": _parse_yes_no(self.personal.get("needs_visa_sponsorship")),
        }
        return {source: value for source, value in found.items() if value is not None}

    def learned_answer(self, question: str) -> str | None:
        wanted = _normalize_question(question)
        for saved_question, answer in self.learned.items():
            if _normalize_question(str(saved_question)) == wanted:
                return _as_text(answer)
        return None

    def missing(self, keys) -> list[str]:
        return sorted({k for k in keys if self.value(k) is None})

    def check_consistency(self) -> None:
        """Refuse answers that contradict themselves on sponsorship."""
        answers = self.sponsorship_answers()
        if len(set(answers.values())) > 1:
            listed = ", ".join(f"{k} = {'yes' if v else 'no'}" for k, v in answers.items())
            raise AnswerError(
                f"The sponsorship answers disagree ({listed}). "
                f"Keep one: require_sponsorship in profile/{SCREENING_FILE}."
            )

    def require_baseline(self) -> None:
        missing = self.missing(BASELINE_KEYS)
        if missing:
            raise MissingAnswers(missing, "needed for every application")


def _option_labels(question: dict) -> list[str]:
    return [str(o.get("label", o.get("value", ""))) for o in question.get("options") or []]


# ---------------------------------------------------------------------------
# Reading questions and options
# ---------------------------------------------------------------------------

# "desired_compensation" is asked on forms; the saved answer is salary_expectation.
_KEY_ALIASES = {"desired_compensation": "salary_expectation"}

_AUXILIARIES = frozenset(
    "are am is was were do does did have has had will would can could should shall may might".split()
)
# Words an option may add to "Yes"/"No" without stating a new fact.
_FUNCTION_WORDS = frozenset("i im m am is are do does will would and a an the to be have has my me d ll ve".split())
_NEGATIONS = frozenset("not dont don t".split())

# "If you answered ...", "If you're not ...", "If yes, ...": shown only after
# another answer, and about that answer.
_CONDITIONAL_RE = re.compile(
    r"\bif\s+(you\s+)?(answered|selected|chose|choose|checked|said|responded|indicated)\b"
    r"|\bif\s+(you\s+are|youre|you\s+do|you\s+have|you\s+did|you\s+were)\s+not\b"
    r"|\bif\s+you\s+(arent|dont|havent|didnt|werent)\b"
    r"|\bif\s+(yes|no|so|not|applicable|other)\b"
)

# Questions about an office or relocation that name days, a share of time,
# a place or a requirement to accept: a general "Yes" does not cover them.
_COMMITMENT_KEYS = frozenset({"hybrid_onsite", "in_person_availability", "willing_to_relocate"})
_COMMITMENT_RE = re.compile(
    r"\d|%|\bpercent\b|\b(one|two|three|four|five|six|seven)\s+(days?|times?|weeks?)\b|\bper\s+week\b"
    r"|\b(acknowledge|agree|required?|requires|requirement)\b"
)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower().replace("’", "'"))


def _is_yes_no_question(label: str) -> bool:
    """True if a sentence of the label starts like a yes/no question ("Are you ...", "Do you ...")."""
    return any(words[0] in _AUXILIARIES
               for words in (_tokens(s) for s in re.split(r"[.?!\n]+", label)) if words)


def _yes_no_option(answer: bool, options: list[str], label: str, extra=frozenset()) -> tuple[str | None, str]:
    """The one option that says the saved yes/no answer and nothing more.

    An option counts if it starts with "Yes"/"No" and every other word is in
    the question, is a function word ("I", "am", "will"), or is in `extra`.
    "Yes, I'm currently located here" adds a fact, so it does not count.
    """
    word = "yes" if answer else "no"
    allowed = set(_tokens(label)) | _FUNCTION_WORDS | set(extra) | (set() if answer else _NEGATIONS)
    plain, adding = [], []
    for option in options:
        words = _tokens(option)
        if not words or words[0] != word:
            continue
        (adding if any(w not in allowed for w in words[1:]) else plain).append(option)
    if len(plain) == 1:
        return plain[0], ""
    if len(plain) > 1:
        return None, f"more than one option says {word!r}: {' | '.join(plain)}"
    if adding:
        return None, (f"every option that says {word!r} adds something the saved answer does not state: "
                      f"{' | '.join(adding)}")
    return None, f"no option says {word!r}"


# ---------------------------------------------------------------------------
# Work authorization and sponsorship
# ---------------------------------------------------------------------------
# These are formal statements. authorized_to_work is the answer for the US;
# require_sponsorship says whether sponsorship is needed now or in the future.
# A question is filled only when it clearly asks what one of them states (or
# what follows from both with certainty); anything else is asked.

WORK_AUTH_KEYS = frozenset({"authorized_to_work", "require_sponsorship"})

_SPONSOR_RE = re.compile(r"\bsponsor|\bimmigration\s+(support|assistance)\b")
_AUTH_RE = re.compile(
    r"authori[sz]ed\s+to\s+work|work\s+authori[sz]|authori[sz]ation\s+to\s+work|eligible\s+to\s+work"
    r"|right\s+to\s+work|legally\s+(able\s+to\s+)?work\b|\b(can|could|able\s+to)\s+(you\s+)?(legally\s+)?work\s+in\b"
)
# Holding a visa, permit or citizenship: not what the saved answers state.
_DOCUMENT_RE = re.compile(r"\bpermit\b|green\s+card|citizen|permanent\s+resident|\bvisas?\b|\bh-?1b\b|\bresidency\b")
_NEED_RE = re.compile(r"\b(require|requires|required|requiring|need|needs|needing)\b")
_FUTURE_RE = re.compile(r"\bfuture\b|\bat\s+any\s+(point|time)\b")
_WITHOUT_RE = re.compile(r"\bwithout\s+(\w+\s+){0,3}(sponsor|visa|immigration)")
# "sponsorship to extend your work authorization" is a sponsorship question.
_EXTEND_STATUS_RE = re.compile(r"\b(your|current|existing)\s+(\w+\s+)?(work\s+)?authori[sz]ation\b")
_EARLIER_ANSWER_RE = re.compile(r"\bselected\b|\bprevious\s+(response|answer|question)\b|\babove\b|\blisted\b"
                                r"|\byou\s+chose\b")
# "I do not require sponsorship": a yes means the opposite of the saved yes.
_NEGATED_RE = re.compile(r"\b(not|never|cannot|lack|unable|neither)\b|n't\b|\b(need|needs|require|requires)\s+no\b")
# "Authorized to work for any employer": claims more than "authorized to work".
_STRONGER_RE = re.compile(r"\bany\s+(\S+\s+)?employer\b|\bunrestricted\b|\brestrictions?\b|\bpermanent(ly)?\b"
                          r"|\bindefinite(ly)?\b")


def _is_work_auth_question(label: str) -> bool:
    text = label.lower()
    return bool(_SPONSOR_RE.search(text) or _AUTH_RE.search(text) or _DOCUMENT_RE.search(text))


def _scope_problem(label: str, job_location: str | None) -> str:
    """Why the US answers may not apply to this question, or "" if they do."""
    if _EARLIER_ANSWER_RE.search(label.lower()):
        return "depends on an earlier answer on this form"
    countries, regions = places_named(label)
    if countries or regions:
        if countries == {"US"} and not regions:
            return ""
        return (f"asks about {', '.join(sorted(countries | regions))}; "
                "the saved work authorization answers are for the US")
    job = parse_location(job_location)
    if job.countries == {"US"} and not job.regions:
        return ""
    if not (job_location or "").strip():
        return ("asks about the job's country, and the job's location is unknown; "
                "the saved work authorization answers are for the US")
    return (f"asks about the job's country, and this job is in {job_location!r}, not only the US; "
            "the saved work authorization answers are for the US")


def _work_authorization(label: str, has_options: bool, bank: AnswerBank,
                        job_location: str | None) -> tuple[str | None, str, frozenset]:
    """("Yes"/"No", note, extra option words) when the saved answers state it exactly,
    else (None, why it must be asked, ())."""
    text = label.lower().replace("’", "'")
    sponsor = bool(_SPONSOR_RE.search(text))
    auth = bool(_AUTH_RE.search(text))
    if not sponsor and _DOCUMENT_RE.search(text):
        return None, "asks about a visa, permit or citizenship, which the saved answers do not state", frozenset()
    if not (sponsor or auth):
        return None, "a work authorization question the saved answers do not cover", frozenset()
    if not has_options and not _is_yes_no_question(label):
        return None, "work authorization question that is not a yes/no question", frozenset()
    if _NEGATED_RE.search(text):
        return None, "worded with a 'not', so a yes could mean the opposite of the saved answer", frozenset()
    if _STRONGER_RE.search(text):
        return None, ("asks about permanent, unrestricted or any-employer work authorization, "
                      "which the saved answers do not state"), frozenset()
    scope = _scope_problem(label, job_location)
    if scope:
        return None, scope, frozenset()
    authorized = _parse_yes_no(bank.value("authorized_to_work"))
    sponsorship = _parse_yes_no(bank.value("require_sponsorship"))
    future = bool(_FUTURE_RE.search(text))
    current = frozenset({"currently", "legally"})

    if sponsor and auth and _WITHOUT_RE.search(text):
        # "Are you authorized to work ... without sponsorship?"
        if authorized is None or sponsorship is None:
            return None, "authorized_to_work and require_sponsorship must both be yes or no", frozenset()
        if not authorized:
            return "No", "not authorized to work in the US, so not without sponsorship", current
        if not sponsorship:
            return "Yes", "authorized, and no sponsorship needed now or in the future", current
        if future:
            return "No", "sponsorship is needed now or in the future", current
        return None, ("asks whether you can work without sponsorship (now); the saved answers say you are "
                      "authorized but need sponsorship now or in the future, which does not settle it"), frozenset()

    if sponsor:
        if auth and not _EXTEND_STATUS_RE.search(text):
            return None, "asks about authorization and sponsorship together", frozenset()
        if not _NEED_RE.search(text):
            return None, "a sponsorship question that does not ask whether sponsorship is needed", frozenset()
        if sponsorship is None:
            return None, "require_sponsorship must be yes or no", frozenset()
        if not sponsorship:
            return "No", "", current
        if future:
            return "Yes", "", frozenset()
        return None, ("the saved answer is that sponsorship is needed now or in the future; this question "
                      "does not say 'now or in the future', so it may mean now only"), frozenset()

    if authorized is None:
        return None, "authorized_to_work must be yes or no", frozenset()
    return ("Yes" if authorized else "No"), "", current


# ---------------------------------------------------------------------------
# Preparing a form
# ---------------------------------------------------------------------------

def prepare_question(question: dict, bank: AnswerBank, job_location: str | None = None) -> dict:
    """Decide how one form question is answered.

    job_location is the job's location as listed: questions about "the
    country where the job is located" use the US answers only for US jobs.

    Returns the question with: key, source, value, option (for selects),
    action ("fill", "draft", "ask_user", "leave_for_user", "skip" or
    "missing") and note saying why.
    """
    label = question.get("label") or question.get("id") or ""
    required = bool(question.get("required"))
    options = _option_labels(question)
    key, _ = match_question(label)
    key = _KEY_ALIASES.get(key, key)
    source = source_of(key)
    out = {
        "field": question.get("id"),
        "label": label,
        "type": question.get("type"),
        "required": required,
        "options": options,
        "key": key,
        "source": source,
        "value": None,
        "option": None,
        "action": "skip",
        "note": "",
    }

    def unresolved(why: str, *, ask: bool = False) -> dict:
        out["value"] = out["option"] = None
        out["action"] = "ask_user" if (required or ask) else "skip"
        out["note"] = why
        return out

    def fill(value: str, note: str = "", *, extra=frozenset(), ask: bool = False) -> dict:
        yes_no = _parse_yes_no(value)
        if options:
            if yes_no is not None:
                option, why = _yes_no_option(yes_no, options, label, extra)
            else:
                option, _ = fuzzy_match_option(value, options)
                why = f"no option matches the saved answer {value!r}"
            if option is None:
                return unresolved(why, ask=ask)
            out["option"] = option
        elif yes_no is not None and not _is_yes_no_question(label):
            return unresolved("the saved answer is yes or no, but this is not a yes/no question", ask=ask)
        elif yes_no is None and _is_yes_no_question(label):
            return unresolved(f"a yes/no question, but the saved answer {value!r} is not yes or no", ask=ask)
        out["value"] = value
        out["note"] = note
        out["action"] = "fill"
        return out

    if question.get("type") == "input_file":
        out["action"] = "ask_user" if required else "skip"
        out["note"] = "file upload other than the resume"
        return out

    if source == "legal":
        out["action"] = "leave_for_user"
        out["note"] = "legal agreement: the user answers this"
        return out

    if _CONDITIONAL_RE.search(_normalize_question(label)):
        return unresolved("conditional follow-up: answer it only if the form shows it, after asking the user",
                          ask=True)

    if key in WORK_AUTH_KEYS or _is_work_auth_question(label):
        out["source"] = "confirmed"
        answer, why, extra = _work_authorization(label, bool(options), bank, job_location)
        if answer is None:
            return unresolved(f"work authorization: {why}", ask=True)
        return fill(answer, why, extra=extra, ask=True)

    if source == "drafted":
        out["action"] = "draft" if required or question.get("type") == "textarea" else "skip"
        out["note"] = "draft from resume facts only; the user reviews it before submit"
        return out

    if source == "per_job":
        out["action"] = "ask_user" if required else "skip"
        out["note"] = "depends on this company: ask the user"
        return out

    if key in _COMMITMENT_KEYS:
        countries, regions = places_named(label)
        if _COMMITMENT_RE.search(label.lower()) or countries or regions:
            return unresolved("asks about a specific commitment (days, share of time, a place or a "
                              "requirement to accept) that the general saved answer does not state", ask=True)

    if source == "optional_personal":
        saved = bank.value(key)
        if saved:
            return fill(saved)
        if not options:
            return unresolved("no saved choice; not written into a text box")
        return fill(DECLINE, "no saved choice: decline to answer")

    if source == "confirmed":
        saved = bank.value(key)
        if saved is None:
            out["action"] = "missing" if required else "skip"
            out["note"] = "confirmed answer not set"
            return out
        return fill(saved)

    learned = bank.learned_answer(label)
    if learned is not None:
        out["source"] = "learned"
        return fill(learned, "answer the user gave before")
    out["action"] = "ask_user" if required else "skip"
    out["note"] = "new question: ask the user, then save the answer"
    return out


def prepare_form(questions: list[dict], bank: AnswerBank, job_location: str | None = None) -> list[dict]:
    """Prepare every question. Raises MissingAnswers if a required one needs an unset answer."""
    bank.require_baseline()
    prepared = [prepare_question(q, bank, job_location) for q in questions]
    missing = [p["key"] for p in prepared if p["action"] == "missing"]
    if missing:
        raise MissingAnswers(missing, "asked by this form")
    return prepared


def standard_fields(bank: AnswerBank) -> dict:
    return {k: bank.value(k) for k in STANDARD_FIELDS}


def save_learned_answer(question: str, answer: str, config_dir: Path | None = None) -> Path:
    """Save an answer the user gave to a question no pattern knows."""
    path = Path(profile_dir() if config_dir is None else config_dir) / LEARNED_FILE
    data = {}
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data[question.strip()] = answer
    path.write_text(yaml.safe_dump(data, sort_keys=True, allow_unicode=True), encoding="utf-8")
    path.chmod(0o600)
    return path


def known_keys() -> list[str]:
    return sorted({key for _, key in QUESTION_PATTERNS} | set(BASELINE_KEYS))
