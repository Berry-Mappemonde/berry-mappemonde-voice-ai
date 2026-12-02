"""Voice quiz grounded in the official Berry-Mappemonde logbook.

Three short questions, in English or French. Callers and school classes
answer with words or with keypad digits 1, 2, and 3. Every spoken segment
is checked with ``spoken_guard.filter_numbers`` before it can be said.
The function is the one ``voice_ai.naviguide_ext.guard`` uses for Captain
speech. A sentence whose figures are not in that segment's facts is dropped.

Sessions are stored by a 64-character lowercase SHA-256 digest. Raw phone
numbers are rejected and are never copied into an error or a reply.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

# P0-3 official logbook. 2026 is the virtual-simulation film, not the departure.
DEPARTURE_DATE = "2027-05-15"
ROUTE_NM = 38747
CREW_COUNT = 6
SIMULATION_YEAR = 2026
QUESTION_COUNT = 3

_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_UTTERANCE = 480
_DAY = 15
_MONTH = 5
_YEAR = 2027

_DTMF_RE = re.compile(
    r"^(?:please\s+)?"
    r"(?:(?:press|keypad|key|dtmf|touche|tapez|tape|choice|choix|appuyez sur|appuyer sur)\s+)?"
    r"([123])"
    r"(?:\s+please)?$"
)
_ORDINALS = (
    ("1", ("first", "premier", "premiere")),
    ("2", ("second", "deuxieme", "seconde")),
    ("3", ("third", "troisieme")),
)
_START_EXACT = {
    "start",
    "begin",
    "commencer",
    "commence",
    "commencez",
    "demarrer",
    "demarre",
    "demarrez",
}
_START_PHRASES = (
    "start the quiz",
    "begin the quiz",
    "commencer le quiz",
    "demarrer le quiz",
)
_QUIT_EXACT = {"quit", "pause", "stop", "quitter"}
_QUIT_PHRASES = (
    "stop the quiz",
    "pause the quiz",
    "quit the quiz",
    "arrete le quiz",
    "arreter le quiz",
    "quitte le quiz",
    "quitter le quiz",
)
_RESUME_EXACT = {"resume", "reprendre", "reprends", "reprenez"}
_RESUME_PHRASES = (
    "continue the quiz",
    "continuer le quiz",
    "on reprend",
)
_LANGUAGE_PHRASES = (
    (
        "fr",
        (
            "speak french",
            "switch to french",
            "parlez francais",
            "parle francais",
            "parler francais",
            "en francais",
            "passe en francais",
            "passe au francais",
        ),
    ),
    (
        "en",
        (
            "speak english",
            "switch to english",
            "parlez anglais",
            "parle anglais",
            "parler anglais",
            "en anglais",
            "passe en anglais",
            "passe a l anglais",
        ),
    ),
)

_FALLBACK = {
    "en": "I will stay with the figures in the logbook.",
    "fr": "Je reste sur les chiffres du journal.",
}

_LINES: dict[str, dict[str, str]] = {
    "en": {
        "welcome": (
            "Welcome to the Berry-Mappemonde expedition quiz for callers and school classes. "
            "Answers come only from the official logbook."
        ),
        "reprompt": "I did not catch that answer. Please say first, second, or third.",
        "paused": "The quiz is paused. Say resume when you want to continue.",
        "no_pause": "There is no quiz to pause. Say start to begin.",
        "no_resume": "There is no quiz to resume. Say start to begin.",
        "resume": "We resume the quiz.",
        "already_running": "The quiz is already running.",
        "idle": "Say start to begin the expedition quiz.",
        "continue": "We continue in English.",
        "will_use": "The quiz will continue in English. Say start to begin.",
        "complete": "The quiz is complete.",
        "already_complete": "The quiz is already complete.",
        "yes": "Yes.",
        "no": "Not this time.",
    },
    "fr": {
        "welcome": (
            "Bienvenue au quiz de l'expédition Berry-Mappemonde, pour les appelants et les classes. "
            "Les réponses viennent seulement du journal officiel."
        ),
        "reprompt": "Je n'ai pas compris la réponse. Dites premier, deuxième, ou troisième.",
        "paused": "Le quiz est en pause. Dites reprendre pour continuer.",
        "no_pause": "Il n'y a pas de quiz à mettre en pause. Dites commencer pour lancer.",
        "no_resume": "Il n'y a pas de quiz à reprendre. Dites commencer pour lancer.",
        "resume": "Nous reprenons le quiz.",
        "already_running": "Le quiz est déjà en cours.",
        "idle": "Dites commencer pour lancer le quiz de l'expédition.",
        "continue": "Nous continuons en français.",
        "will_use": "Le quiz continuera en français. Dites commencer pour lancer.",
        "complete": "Le quiz est terminé.",
        "already_complete": "Le quiz est déjà terminé.",
        "yes": "Oui.",
        "no": "Pas cette fois.",
    },
}

_PROMPTS: dict[str, dict[str, str]] = {
    "departure": {
        "en": (
            "When does the official Berry-Mappemonde expedition depart? "
            "The first choice is that the date is still open. "
            "The second choice is 15 May 2027. "
            "The third choice is the 2026 virtual simulation, which is not the real departure."
        ),
        "fr": (
            "Quand part l'expédition officielle Berry-Mappemonde ? "
            "Le premier choix est une date encore ouverte. "
            "Le deuxième choix est le 15 mai 2027. "
            "Le troisième choix est la simulation virtuelle de 2026, qui n'est pas le vrai départ."
        ),
    },
    "route": {
        "en": (
            "How long is the official Berry-Mappemonde route? "
            "The first choice is a short coastal passage. "
            "The second choice is that the distance is not in the logbook. "
            "The third choice is 38747 nautical miles."
        ),
        "fr": (
            "Quelle est la longueur de la route officielle Berry-Mappemonde ? "
            "Le premier choix est une courte navigation côtière. "
            "Le deuxième choix est une distance absente du journal. "
            "Le troisième choix est 38747 milles nautiques."
        ),
    },
    "crew": {
        "en": (
            "How large is the crew, and what do the stopovers support? "
            "The first choice is a crew of 6, with marine conservation at the stopovers. "
            "The second choice is a solo passage with no conservation work. "
            "The third choice is that the crew size is unknown."
        ),
        "fr": (
            "Combien de personnes compte l'équipage, et que soutiennent les escales ? "
            "Le premier choix est un équipage de 6, avec la conservation marine aux escales. "
            "Le deuxième choix est une navigation en solitaire, sans conservation. "
            "Le troisième choix est un effectif inconnu."
        ),
    },
}

_SCRIPTS_VALID = False


def normalize_quiz_language(language: str) -> str:
    """Return ``en`` or ``fr``. Tags such as ``en-US`` and ``fr-FR`` are accepted."""

    if not isinstance(language, str):
        raise TypeError("language must be en or fr")
    token = language.strip().lower().replace("_", "-")
    if len(token) > 32:
        raise ValueError("language must be en or fr")
    if token in {"en", "english", "anglais"} or token.startswith("en-"):
        return "en"
    if token in {"fr", "french", "francais", "français"} or token.startswith("fr-"):
        return "fr"
    raise ValueError("language must be en or fr")


def _require_caller_hash(value: object) -> str:
    """Accept a lowercase SHA-256 digest. Never echo the rejected text."""

    if isinstance(value, str) and _HASH_RE.fullmatch(value):
        return value
    raise ValueError("caller_hash must be a 64-character lowercase sha256 digest")


def _freeze(facts: Mapping[str, Any]) -> Mapping[str, Any]:
    return MappingProxyType(dict(facts))


def _departure_facts() -> dict[str, Any]:
    return {
        "departure_date": DEPARTURE_DATE,
        "departure_day": _DAY,
        "departure_month": _MONTH,
        "departure_year": _YEAR,
        "simulation_year": SIMULATION_YEAR,
        "simulation_role": "2026_virtual_simulation",
    }


def _route_facts() -> dict[str, Any]:
    return {
        "route_nm": ROUTE_NM,
        "distance_unit": "nautical_miles",
        "route_role": "official_naviguide_route",
    }


def _crew_facts() -> dict[str, Any]:
    return {
        "crew_count": CREW_COUNT,
        "stopover_theme": "marine-conservation",
    }


def _score_facts(score: int) -> dict[str, Any]:
    return {
        "score": score,
        "question_count": QUESTION_COUNT,
        "possible_scores": (0, 1, 2, QUESTION_COUNT),
    }


DEPARTURE_FACTS = _freeze(_departure_facts())
ROUTE_FACTS = _freeze(_route_facts())
CREW_FACTS = _freeze(_crew_facts())


def _filter_numbers(text: str, facts: Mapping[str, Any], *, spelled: bool) -> tuple[str, int]:
    """Call ``spoken_guard.filter_numbers`` through the Captain's guard module.

    ``voice_ai.naviguide_ext.guard`` binds that function for spoken replies.
    Looking it up on each call honors a test patch on the guard module.
    """

    from voice_ai.naviguide_ext.guard import filter_numbers

    return filter_numbers(text, dict(facts), spelled=spelled)


def guard_quiz_speech(text: str, facts: Mapping[str, Any], *, lang: str) -> tuple[str, int]:
    """Return speech whose figures survive ``filter_numbers``.

    Spelled numbers and plain digits are both checked. A sentence that fails
    either pass is removed. When nothing remains, a line with no figures is
    returned instead of silence.
    """

    language = lang if lang in {"en", "fr"} else "en"
    cleaned = " ".join(text.split())
    if not cleaned:
        return _FALLBACK[language], 0
    payload = dict(facts)
    kept, dropped = _filter_numbers(cleaned, payload, spelled=True)
    kept = " ".join(kept.split())
    plain, plain_dropped = _filter_numbers(kept, payload, spelled=False)
    plain = " ".join(plain.split())
    dropped += plain_dropped
    if not plain:
        fallback = _FALLBACK[language]
        plain, extra = _filter_numbers(fallback, payload, spelled=True)
        plain = " ".join(plain.split()) or fallback
        dropped += extra
    if dropped == 0 and plain == cleaned:
        return cleaned, 0
    return plain, dropped


def fold(text: str) -> str:
    """Case-fold, strip accents, and collapse punctuation to single spaces."""

    normalized = unicodedata.normalize("NFKD", text.casefold())
    without_marks = "".join(char for char in normalized if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", without_marks).split())


def _contains(folded: str, phrase: str) -> bool:
    return f" {phrase} " in f" {folded} "


def _matches(folded: str, exact: set[str], phrases: tuple[str, ...]) -> bool:
    if folded in exact:
        return True
    candidates = {folded}
    if folded.startswith("please "):
        candidates.add(folded.removeprefix("please "))
    if folded.endswith(" please"):
        candidates.add(folded.removesuffix(" please"))
    if candidates & exact:
        return True
    return any(phrase in candidates for phrase in phrases)


def _language_command(folded: str) -> str | None:
    hits: list[str] = []
    for language, phrases in _LANGUAGE_PHRASES:
        if _matches(folded, set(phrases), ()):
            hits.append(language)
    if len(set(hits)) == 1:
        return hits[0]
    return None


def _command(utterance: str) -> str | None:
    folded = fold(utterance)
    if not folded:
        return None
    if _matches(folded, _START_EXACT, _START_PHRASES):
        return "start"
    if _matches(folded, _QUIT_EXACT, _QUIT_PHRASES):
        return "quit"
    if _matches(folded, _RESUME_EXACT, _RESUME_PHRASES):
        return "resume"
    language = _language_command(folded)
    if language is not None and not re.search(r"\d", folded):
        return f"lang:{language}"
    return None


def _digit_text(folded: str) -> str:
    from voice_ai.naviguide.spoken_guard import spelled_numbers_to_digits

    converted = spelled_numbers_to_digits(folded)
    return re.sub(r"(?<=\d)[\s,]+(?=\d)", "", converted)


def _dtmf_choice(folded: str) -> str | None:
    match = _DTMF_RE.fullmatch(folded)
    if match is None:
        return None
    return match.group(1)


def _ordinal_hits(folded: str) -> set[str]:
    hits: set[str] = set()
    for digit, phrases in _ORDINALS:
        if any(_contains(folded, phrase) for phrase in phrases):
            hits.add(digit)
    return hits


def _only(hits: set[str]) -> str | None:
    if len(hits) == 1:
        return next(iter(hits))
    return None


def _official_date(folded: str, digits: str) -> bool:
    has_day = bool(re.search(r"\b15(?:st|th|e|eme)?\b", digits)) or "fifteenth" in folded
    has_year = bool(re.search(r"\b2027\b", digits))
    tokens = set(folded.split())
    has_month = "may" in tokens or "mai" in tokens
    return has_day and has_year and has_month


def _departure_content(folded: str, digits: str) -> str | None:
    hits: set[str] = set()
    official = _official_date(folded, digits) or (
        "official departure" in folded or "depart officiel" in folded
    )
    simulation = bool(re.search(r"\b2026\b", digits)) or (
        "simulation" in folded or _contains(folded, "film")
    )
    open_date = any(
        phrase in folded
        for phrase in (
            "still open",
            "not set",
            "unknown date",
            "encore ouverte",
            "date ouverte",
            "date inconnue",
            "pas fixee",
        )
    )
    if official:
        hits.add("2")
    elif simulation:
        hits.add("3")
    if open_date:
        hits.add("1")
    return _only(hits)


def _route_content(folded: str, digits: str) -> str | None:
    hits: set[str] = set()
    if (
        re.search(r"\b38747\b", digits)
        or "official route" in folded
        or "route officielle" in folded
    ):
        hits.add("3")
    other_distances = {item for item in re.findall(r"\b\d{4,6}\b", digits) if item != "38747"}
    if other_distances or any(
        phrase in folded for phrase in ("coastal", "cotiere", "courte navigation", "short coastal")
    ):
        hits.add("1")
    if any(
        phrase in folded
        for phrase in (
            "not in the logbook",
            "absente du journal",
            "distance inconnue",
            "unknown distance",
        )
    ):
        hits.add("2")
    return _only(hits)


def _crew_content(folded: str, digits: str) -> str | None:
    hits: set[str] = set()
    tokens = set(folded.split())
    negative = (
        "no conservation" in folded
        or "sans conservation" in folded
        or "solo" in tokens
        or "solitaire" in folded
    )
    if negative:
        hits.add("2")
    elif "conservation" in folded:
        hits.add("1")
    if re.search(r"\b6\b", digits):
        hits.add("1")
    if "unknown" in folded or "inconnu" in folded or "inconnue" in folded:
        hits.add("3")
    return _only(hits)


def _content_choice(question_id: str, folded: str, digits: str) -> str | None:
    if question_id == "departure":
        return _departure_content(folded, digits)
    if question_id == "route":
        return _route_content(folded, digits)
    if question_id == "crew":
        return _crew_content(folded, digits)
    return None


def parse_quiz_choice(question_id: str, utterance: str) -> str | None:
    """Return ``1``, ``2``, or ``3`` when the utterance selects one choice."""

    if question_id not in _PROMPTS or not isinstance(utterance, str):
        return None
    folded = fold(utterance)
    if not folded:
        return None
    dtmf = _dtmf_choice(folded)
    ordinals = _ordinal_hits(folded)
    content = _content_choice(question_id, folded, _digit_text(folded))
    if dtmf is not None:
        if content is not None and content != dtmf:
            return None
        if ordinals and dtmf not in ordinals:
            return None
        return dtmf
    if content is not None:
        if ordinals and content not in ordinals:
            return None
        return content
    if len(ordinals) == 1:
        return next(iter(ordinals))
    return None


def spoken_line(lang: str, key: str) -> str:
    """One fixed line with no caller text in it."""

    return _LINES[normalize_quiz_language(lang)][key]


def official_departure_sentence(lang: str) -> str:
    """Official departure, spoken as 15 May 2027."""

    if normalize_quiz_language(lang) == "fr":
        return "L'expédition officielle part le 15 mai 2027."
    return "The official expedition departs on 15 May 2027."


def simulation_sentence(lang: str) -> str:
    """Frame 2026 as the virtual-simulation film, not the departure."""

    if normalize_quiz_language(lang) == "fr":
        return "La simulation virtuelle de 2026 est un film, pas ce départ."
    return "The 2026 virtual simulation is a film, not that departure."


def official_route_sentence(lang: str) -> str:
    """Official route length. Digits stay ungrouped so the number guard can match them."""

    if normalize_quiz_language(lang) == "fr":
        return "La route officielle fait 38747 milles nautiques."
    return "The official route is 38747 nautical miles."


def crew_sentence(lang: str) -> str:
    """Official crew size."""

    if normalize_quiz_language(lang) == "fr":
        return "L'équipage compte 6 personnes."
    return "The crew is 6."


def conservation_sentence(lang: str) -> str:
    """Stopovers support marine conservation. This line has no figures."""

    if normalize_quiz_language(lang) == "fr":
        return "Les escales soutiennent la conservation marine."
    return "The stopovers support marine conservation."


def score_sentence(lang: str, score: int) -> str:
    """Score out of three. The digits are the quiz result, not a route figure."""

    if normalize_quiz_language(lang) == "fr":
        return f"Votre score est {score} sur {QUESTION_COUNT}."
    return f"Your score is {score} out of {QUESTION_COUNT}."


def feedback_speech(question_id: str, correct: bool, lang: str) -> str:
    """Short correction. The official figure is spoken either way."""

    language = normalize_quiz_language(lang)
    prefix = spoken_line(language, "yes" if correct else "no")
    if question_id == "departure":
        body = f"{official_departure_sentence(language)} {simulation_sentence(language)}"
    elif question_id == "route":
        body = official_route_sentence(language)
    elif question_id == "crew":
        body = f"{crew_sentence(language)} {conservation_sentence(language)}"
    else:
        raise ValueError("unknown question")
    return f"{prefix} {body}"


@dataclass(frozen=True, slots=True)
class SpeechSegment:
    """One spoken piece and the facts that were allowed to justify its figures."""

    kind: str
    question_id: str | None
    speech: str
    facts: Mapping[str, Any]
    dropped: int


@dataclass(frozen=True, slots=True)
class QuizQuestion:
    """One quiz item. ``correct_digit`` follows the spoken order, first to third."""

    id: str
    correct_digit: str
    facts: Mapping[str, Any]
    prompt: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class QuizTurn:
    """What the caller hears, plus the session counters after this turn."""

    caller_hash: str
    language: str
    speech: str
    phase: str
    question_id: str | None
    question_index: int | None
    score: int
    total: int
    answered: int
    finished: bool
    paused: bool
    correct: bool | None
    choice: str | None
    scored_id: str | None
    facts: Mapping[str, Any]
    dropped: int
    segments: tuple[SpeechSegment, ...]


def _questions() -> tuple[QuizQuestion, ...]:
    # Spoken order is the keypad order. The correct choice is not always first.
    return (
        QuizQuestion(
            id="departure",
            correct_digit="2",
            facts=DEPARTURE_FACTS,
            prompt=_freeze(_PROMPTS["departure"]),
        ),
        QuizQuestion(
            id="route",
            correct_digit="3",
            facts=ROUTE_FACTS,
            prompt=_freeze(_PROMPTS["route"]),
        ),
        QuizQuestion(
            id="crew",
            correct_digit="1",
            facts=CREW_FACTS,
            prompt=_freeze(_PROMPTS["crew"]),
        ),
    )


QUESTIONS: tuple[QuizQuestion, ...] = _questions()
_BY_ID = {question.id: question for question in QUESTIONS}


def _raw_segment(
    kind: str,
    question_id: str | None,
    speech: str,
    facts: Mapping[str, Any],
) -> SpeechSegment:
    frozen = facts if isinstance(facts, MappingProxyType) else _freeze(facts)
    return SpeechSegment(
        kind=kind,
        question_id=question_id,
        speech=speech,
        facts=frozen,
        dropped=0,
    )


def iter_static_speeches() -> Iterator[tuple[str, Mapping[str, Any], str]]:
    """Every authored line, with the facts that line is allowed to use."""

    for language in ("en", "fr"):
        for speech in _LINES[language].values():
            yield speech, {}, language
        yield official_departure_sentence(language), DEPARTURE_FACTS, language
        yield simulation_sentence(language), DEPARTURE_FACTS, language
        yield official_route_sentence(language), ROUTE_FACTS, language
        yield crew_sentence(language), CREW_FACTS, language
        yield conservation_sentence(language), {}, language
        for score in range(QUESTION_COUNT + 1):
            yield score_sentence(language, score), _score_facts(score), language
        for question in QUESTIONS:
            yield question.prompt[language], question.facts, language
            yield feedback_speech(question.id, True, language), question.facts, language
            yield feedback_speech(question.id, False, language), question.facts, language


def validate_quiz_scripts() -> None:
    """Fail closed when an authored line would be changed by the number guard."""

    global _SCRIPTS_VALID
    if _SCRIPTS_VALID:
        return
    for speech, facts, language in iter_static_speeches():
        kept, dropped = guard_quiz_speech(speech, facts, lang=language)
        if dropped or kept != " ".join(speech.split()):
            raise RuntimeError(f"quiz speech is not grounded ({language}, dropped={dropped})")
    _SCRIPTS_VALID = True


@dataclass(slots=True)
class _Session:
    caller_hash: str
    language: str
    status: str
    index: int
    score: int
    answered: int


class ExpeditionQuizEngine:
    """In-memory quiz sessions, one per hashed caller.

    ``start`` begins at question 1. ``answer`` accepts a voice phrase or a
    keypad digit. ``quit`` pauses. ``resume`` repeats the open question.
    ``switch_language`` keeps the score and the question index.
    """

    def __init__(self) -> None:
        validate_quiz_scripts()
        self._sessions: dict[str, _Session] = {}

    def start(self, caller_hash: str, *, lang: str | None = None) -> QuizTurn:
        """Reset this caller to question 1 and speak the welcome plus that question."""

        caller = _require_caller_hash(caller_hash)
        previous = self._sessions.get(caller)
        if lang is None:
            language = previous.language if previous is not None else "en"
        else:
            language = normalize_quiz_language(lang)
        session = _Session(
            caller_hash=caller,
            language=language,
            status="active",
            index=0,
            score=0,
            answered=0,
        )
        self._sessions[caller] = session
        question = QUESTIONS[0]
        segments = [
            _raw_segment("welcome", None, spoken_line(language, "welcome"), {}),
            _raw_segment("prompt", question.id, question.prompt[language], question.facts),
        ]
        return self._turn(
            session,
            phase="question",
            segments=segments,
            correct=None,
            choice=None,
            scored_id=None,
        )

    def answer(self, caller_hash: str, utterance: str) -> QuizTurn:
        """Score a voice phrase or keypad digit, or run quit, resume, or a language switch."""

        caller = _require_caller_hash(caller_hash)
        if not isinstance(utterance, str):
            raise TypeError("utterance must be a string")
        heard = "" if len(utterance) > _MAX_UTTERANCE else utterance
        command = _command(heard)
        if command == "start":
            return self.start(caller)
        if command == "quit":
            return self.quit(caller)
        if command == "resume":
            return self.resume(caller)
        if command is not None and command.startswith("lang:"):
            return self.switch_language(caller, command.removeprefix("lang:"))
        session = self._sessions.get(caller)
        if session is None or session.status == "idle":
            language = session.language if session is not None else "en"
            return self._status_turn(caller, language, "idle", "idle", store=session is not None)
        if session.status == "paused":
            return self._status_turn(caller, session.language, "paused", "paused", store=True)
        if session.status == "finished":
            return self._summary(
                session, lead="already_complete", prefix=[], correct=None, choice=None
            )
        question = QUESTIONS[session.index]
        choice = parse_quiz_choice(question.id, heard)
        if choice is None:
            segments = [
                _raw_segment(
                    "reprompt", question.id, spoken_line(session.language, "reprompt"), {}
                ),
                _raw_segment(
                    "prompt",
                    question.id,
                    question.prompt[session.language],
                    question.facts,
                ),
            ]
            return self._turn(
                session,
                phase="question",
                segments=segments,
                correct=None,
                choice=None,
                scored_id=None,
            )
        correct = choice == question.correct_digit
        session.score += int(correct)
        session.answered += 1
        feedback = _raw_segment(
            "feedback",
            question.id,
            feedback_speech(question.id, correct, session.language),
            question.facts,
        )
        if session.index + 1 >= QUESTION_COUNT:
            session.status = "finished"
            session.index = QUESTION_COUNT
            return self._summary(
                session,
                lead="complete",
                prefix=[feedback],
                correct=correct,
                choice=choice,
                scored_id=question.id,
            )
        session.index += 1
        nxt = QUESTIONS[session.index]
        segments = [
            feedback,
            _raw_segment("prompt", nxt.id, nxt.prompt[session.language], nxt.facts),
        ]
        return self._turn(
            session,
            phase="feedback",
            segments=segments,
            correct=correct,
            choice=choice,
            scored_id=question.id,
        )

    def quit(self, caller_hash: str) -> QuizTurn:
        """Pause an open quiz. A finished quiz stays finished."""

        caller = _require_caller_hash(caller_hash)
        session = self._sessions.get(caller)
        if session is None or session.status == "idle":
            language = session.language if session is not None else "en"
            return self._status_turn(
                caller, language, "no_pause", "idle", store=session is not None
            )
        if session.status == "finished":
            return self._summary(
                session, lead="already_complete", prefix=[], correct=None, choice=None
            )
        if session.status == "active":
            session.status = "paused"
        return self._status_turn(caller, session.language, "paused", "paused", store=True)

    def resume(self, caller_hash: str) -> QuizTurn:
        """Continue a paused quiz at the same question."""

        caller = _require_caller_hash(caller_hash)
        session = self._sessions.get(caller)
        if session is None or session.status == "idle":
            language = session.language if session is not None else "en"
            return self._status_turn(
                caller, language, "no_resume", "idle", store=session is not None
            )
        if session.status == "finished":
            return self._summary(
                session, lead="already_complete", prefix=[], correct=None, choice=None
            )
        if session.status == "paused":
            session.status = "active"
            lead = "resume"
        else:
            lead = "already_running"
        question = QUESTIONS[session.index]
        segments = [
            _raw_segment("status", None, spoken_line(session.language, lead), {}),
            _raw_segment(
                "prompt",
                question.id,
                question.prompt[session.language],
                question.facts,
            ),
        ]
        return self._turn(
            session,
            phase="question",
            segments=segments,
            correct=None,
            choice=None,
            scored_id=None,
        )

    def switch_language(self, caller_hash: str, lang: str) -> QuizTurn:
        """Change EN/FR and repeat the current prompt, pause line, or score."""

        caller = _require_caller_hash(caller_hash)
        language = normalize_quiz_language(lang)
        session = self._sessions.get(caller)
        if session is None:
            session = _Session(
                caller_hash=caller,
                language=language,
                status="idle",
                index=0,
                score=0,
                answered=0,
            )
            self._sessions[caller] = session
            return self._status_turn(caller, language, "will_use", "idle", store=True)
        session.language = language
        if session.status == "idle":
            return self._status_turn(caller, language, "will_use", "idle", store=True)
        if session.status == "paused":
            segments = [
                _raw_segment("status", None, spoken_line(language, "continue"), {}),
                _raw_segment("status", None, spoken_line(language, "paused"), {}),
            ]
            return self._turn(
                session,
                phase="paused",
                segments=segments,
                correct=None,
                choice=None,
                scored_id=None,
            )
        if session.status == "finished":
            return self._summary(
                session, lead="already_complete", prefix=[], correct=None, choice=None
            )
        question = QUESTIONS[session.index]
        segments = [
            _raw_segment("status", None, spoken_line(language, "continue"), {}),
            _raw_segment("prompt", question.id, question.prompt[language], question.facts),
        ]
        return self._turn(
            session,
            phase="question",
            segments=segments,
            correct=None,
            choice=None,
            scored_id=None,
        )

    def snapshot(self, caller_hash: str) -> dict[str, Any] | None:
        """Session counters only. The caller's words are not stored."""

        caller = _require_caller_hash(caller_hash)
        session = self._sessions.get(caller)
        if session is None:
            return None
        open_quiz = session.status in {"active", "paused"} and session.index < QUESTION_COUNT
        index = session.index if open_quiz else None
        question_id = QUESTIONS[index].id if index is not None else None
        return {
            "caller_hash": session.caller_hash,
            "language": session.language,
            "status": session.status,
            "question_index": index,
            "question_id": question_id,
            "score": session.score,
            "answered": session.answered,
            "total": QUESTION_COUNT,
        }

    def _status_turn(
        self,
        caller: str,
        language: str,
        line_key: str,
        phase: str,
        *,
        store: bool,
    ) -> QuizTurn:
        session = self._sessions.get(caller)
        if session is None or not store:
            session = _Session(
                caller_hash=caller,
                language=language,
                status="idle",
                index=0,
                score=0,
                answered=0,
            )
        segments = [_raw_segment("status", None, spoken_line(language, line_key), {})]
        return self._turn(
            session,
            phase=phase,
            segments=segments,
            correct=None,
            choice=None,
            scored_id=None,
        )

    def _summary(
        self,
        session: _Session,
        *,
        lead: str,
        prefix: list[SpeechSegment],
        correct: bool | None,
        choice: str | None,
        scored_id: str | None = None,
    ) -> QuizTurn:
        language = session.language
        segments = list(prefix)
        segments.extend(
            (
                _raw_segment("status", None, spoken_line(language, lead), {}),
                _raw_segment(
                    "score",
                    None,
                    score_sentence(language, session.score),
                    _score_facts(session.score),
                ),
                _raw_segment(
                    "fact",
                    "departure",
                    official_departure_sentence(language),
                    DEPARTURE_FACTS,
                ),
                _raw_segment("fact", "route", official_route_sentence(language), ROUTE_FACTS),
                _raw_segment("fact", "crew", crew_sentence(language), CREW_FACTS),
                _raw_segment("fact", "crew", conservation_sentence(language), {}),
                _raw_segment(
                    "fact",
                    "departure",
                    simulation_sentence(language),
                    DEPARTURE_FACTS,
                ),
            )
        )
        return self._turn(
            session,
            phase="summary",
            segments=segments,
            correct=correct,
            choice=choice,
            scored_id=scored_id,
        )

    def _turn(
        self,
        session: _Session,
        *,
        phase: str,
        segments: list[SpeechSegment],
        correct: bool | None,
        choice: str | None,
        scored_id: str | None,
    ) -> QuizTurn:
        guarded = tuple(_guard_segment(segment, session.language) for segment in segments)
        speech = " ".join(segment.speech for segment in guarded if segment.speech)
        dropped = sum(segment.dropped for segment in guarded)
        merged: dict[str, Any] = {}
        for segment in guarded:
            merged.update(segment.facts)
        open_quiz = session.status in {"active", "paused"} and session.index < QUESTION_COUNT
        index = session.index if open_quiz else None
        question_id = QUESTIONS[index].id if index is not None else None
        return QuizTurn(
            caller_hash=session.caller_hash,
            language=session.language,
            speech=speech,
            phase=phase,
            question_id=question_id,
            question_index=index,
            score=session.score,
            total=QUESTION_COUNT,
            answered=session.answered,
            finished=session.status == "finished",
            paused=session.status == "paused",
            correct=correct,
            choice=choice,
            scored_id=scored_id,
            facts=_freeze(merged),
            dropped=dropped,
            segments=guarded,
        )


def _guard_segment(segment: SpeechSegment, lang: str) -> SpeechSegment:
    speech, dropped = guard_quiz_speech(segment.speech, segment.facts, lang=lang)
    return SpeechSegment(
        kind=segment.kind,
        question_id=segment.question_id,
        speech=speech,
        facts=segment.facts,
        dropped=dropped,
    )
