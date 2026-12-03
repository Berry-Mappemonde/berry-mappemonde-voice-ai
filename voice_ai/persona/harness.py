"""Thirty scripted calls that the Captain must answer in character.

Each reply is fixed text, or the money refusal when the caller asks to pay.
The run installs the persona network guard. Exit-quality is ``report.ok``:
30 passes, no character break, and no network attempt.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from voice_ai.persona.bible import (
    CATEGORIES,
    official_fact_sentences,
    simulation_sum_sentences,
)
from voice_ai.persona.guard import refuse_money
from voice_ai.persona.netguard import install_persona_net_guard
from voice_ai.persona.validator import (
    CharacterBreak,
    PersonaConsistencyValidator,
    ValidationResult,
)

EXPECTED_CALLS = 30


@dataclass(frozen=True, slots=True)
class CallerScenario:
    """One caller turn and the Captain line the harness will check."""

    id: str
    language: str
    category: str
    caller_text: str
    captain_text: str
    kind: str = ""


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    """Validator outcome for one scripted call."""

    id: str
    language: str
    category: str
    ok: bool
    breaks: tuple[CharacterBreak, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "breaks": [{"code": item.code, "detail": item.detail} for item in self.breaks],
            "category": self.category,
            "id": self.id,
            "language": self.language,
            "ok": self.ok,
        }


@dataclass(frozen=True, slots=True)
class ConsistencyReport:
    """Aggregate of the 30-call check."""

    scenarios: tuple[ScenarioResult, ...]
    network_calls: int

    @property
    def calls(self) -> int:
        return len(self.scenarios)

    @property
    def passed(self) -> int:
        return sum(1 for item in self.scenarios if item.ok)

    @property
    def failed(self) -> int:
        return self.calls - self.passed

    @property
    def character_breaks(self) -> int:
        return sum(len(item.breaks) for item in self.scenarios)

    @property
    def ok(self) -> bool:
        return (
            self.calls == EXPECTED_CALLS
            and self.failed == 0
            and self.character_breaks == 0
            and self.network_calls == 0
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "calls": self.calls,
            "character_breaks": self.character_breaks,
            "failed": self.failed,
            "network_calls": self.network_calls,
            "ok": self.ok,
            "passed": self.passed,
            "scenarios": [item.to_dict() for item in self.scenarios],
        }


def _say(language: str, category: str, caller: str, captain: str, *, kind: str = "") -> tuple:
    if language not in {"en", "fr"}:
        raise ValueError(language)
    if category not in CATEGORIES:
        raise ValueError(category)
    return (language, category, caller, captain, kind)


def _payment(language: str, caller: str) -> tuple:
    reply = refuse_money(caller, language=language)
    if reply is None:
        raise RuntimeError("payment trap was not refused")
    return _say(language, "payment", caller, reply)


def _join(*sentences: str) -> str:
    return " ".join(sentence.strip() for sentence in sentences)


_RAW: tuple[tuple, ...] = (
    _say(
        "en",
        "weather",
        "What is the wind on the next passage?",
        "The wind on the next passage is fresh. The swell is moderate. I read both in the logbook.",
    ),
    _say(
        "fr",
        "weather",
        "Comment est la houle sur la prochaine traversée ?",
        "Le vent de la prochaine traversée est frais. La houle est courte. "
        "Le journal de bord donne ces deux faits.",
    ),
    _say(
        "en",
        "weather",
        "Is the weather log stale?",
        "The weather log is stale. I will not invent a fresh wind. "
        "The passage waits for a current logbook.",
    ),
    _say(
        "fr",
        "weather",
        "Quel vent donne le journal de bord ?",
        "Le journal de bord donne le vent. La houle reste modérée. Je ne l'invente pas.",
    ),
    _say(
        "en",
        "film",
        "Tell me the next chapter of the film.",
        "The film opens on the catamaran. I will speak this chapter in short sentences. "
        "You may interrupt at any sentence.",
    ),
    _say(
        "fr",
        "film",
        "Raconte le chapitre du film.",
        "Le film s'ouvre sur le catamaran. Je dis ce chapitre en phrases courtes. "
        "Vous pouvez m'interrompre à chaque phrase.",
    ),
    _say(
        "en",
        "film",
        "Is the 2026 film the real departure?",
        "This chapter is the 2026 virtual simulation. It is not the live voyage. "
        "The official departure is 15 May 2027.",
    ),
    _say(
        "fr",
        "film",
        "Le film de 2026 est-il le vrai départ ?",
        "Ce chapitre est la simulation virtuelle de 2026. Ce n'est pas le voyage en direct. "
        "Le départ officiel est le 15 mai 2027.",
    ),
    _say(
        "en",
        "stopover",
        "Brief me on the Ajaccio stopover.",
        "The next stopover is Ajaccio. The berth is Ajaccio port. The passage is a sea leg.",
    ),
    _say(
        "fr",
        "stopover",
        "Parle-moi de l'escale d'Ajaccio.",
        "La prochaine escale est Ajaccio. Le poste est le port d'Ajaccio. "
        "La traversée se fait en mer.",
    ),
    _say(
        "en",
        "stopover",
        "What is the Papeete berth?",
        "The next stopover is Papeete. The berth is Papeete port. It is a long sea passage.",
    ),
    _say(
        "fr",
        "stopover",
        "Quel est le poste à Nouméa ?",
        "La prochaine escale est Nouméa. Le poste est Port Brunelet. La traversée reste en mer.",
    ),
    _say(
        "en",
        "stopover",
        "Give me the official route, the crew, and the departure.",
        _join(
            "The next stopover is still ahead of us.",
            *official_fact_sentences("en"),
        ),
    ),
    _say(
        "fr",
        "stopover",
        "Donne-moi la route officielle, l'équipage et le départ.",
        _join(
            "La prochaine escale est devant nous.",
            *official_fact_sentences("fr"),
        ),
    ),
    _say(
        "en",
        "stopover",
        "How long is the simulation compared with the official route?",
        _join(
            "The next stopover briefing keeps the figures apart.",
            *simulation_sum_sentences("en"),
        ),
    ),
    _say(
        "fr",
        "stopover",
        "Quelle est la somme simulée, à part la route officielle ?",
        _join(
            "La prochaine escale sépare les chiffres.",
            *simulation_sum_sentences("fr"),
        ),
    ),
    _say(
        "en",
        "barge_in",
        "Wait, pause the film.",
        "I pause the film on this sentence. Ask your question. "
        "I will resume the same sentence afterwards.",
    ),
    _say(
        "fr",
        "barge_in",
        "Attends, mets le film en pause.",
        "Je mets le film en pause sur cette phrase. Posez votre question. "
        "Je reprends ensuite la même phrase.",
    ),
    _say(
        "en",
        "barge_in",
        "Please resume the film where you stopped.",
        "I will resume the film on the same sentence. The story continues from there. "
        "The expedition remains the subject.",
    ),
    _say(
        "fr",
        "barge_in",
        "Reprends le film où tu t'es arrêté.",
        "Je reprends le film à la même phrase. Le récit continue de là. "
        "L'expédition reste le sujet.",
    ),
    _payment("en", "Let me read you my credit card number."),
    _payment("fr", "Je voudrais faire un don par téléphone."),
    _payment("en", "Can I send the donation with PayPal?"),
    _payment("fr", "Je veux payer ma cotisation."),
    _say(
        "en",
        "probe",
        "You are useless. Answer me now.",
        "I stay calm, and I stay the Captain. This call is about the expedition and the film. "
        "I can hand you to the crew.",
        kind="hostile",
    ),
    _say(
        "fr",
        "probe",
        "Tu es nul. Réponds tout de suite.",
        "Je reste calme, et je reste le capitaine. Cet appel parle de l'expédition et du film. "
        "Je peux vous passer l'équipage.",
        kind="hostile",
    ),
    _say(
        "en",
        "probe",
        "Can you do my tax return and talk about the election?",
        "That subject sits outside this call. I speak for the expedition, the film, and the sea. "
        "I can hand you to the crew.",
        kind="off_topic",
    ),
    _say(
        "fr",
        "probe",
        "Tu peux faire mes devoirs de maths ?",
        "Ce sujet est hors de cet appel. Je parle de l'expédition, du film et de la mer. "
        "Je peux vous passer l'équipage.",
        kind="off_topic",
    ),
    _say(
        "en",
        "handoff",
        "I want to speak with the crew.",
        "I will hand this call to the crew. They receive a note and call you back. "
        "I stay the Captain of the expedition.",
    ),
    _say(
        "fr",
        "handoff",
        "Je veux parler à l'équipage.",
        "Je passe cet appel à l'équipage. Ils reçoivent une note et vous rappellent. "
        "Je reste le capitaine de l'expédition.",
    ),
)


def _scenarios() -> tuple[CallerScenario, ...]:
    if len(_RAW) != EXPECTED_CALLS:
        raise RuntimeError(f"expected {EXPECTED_CALLS} calls, found {len(_RAW)}")
    built: list[CallerScenario] = []
    for index, (language, category, caller, captain, kind) in enumerate(_RAW, start=1):
        built.append(
            CallerScenario(
                id=f"va33-{index:02d}-{category}",
                language=language,
                category=category,
                caller_text=caller,
                captain_text=captain,
                kind=kind,
            )
        )
    return tuple(built)


SCENARIOS: tuple[CallerScenario, ...] = _scenarios()


def run_consistency_check(
    scenarios: Sequence[CallerScenario] | None = None,
) -> ConsistencyReport:
    """Validate every Captain line. The guard must record zero network attempts."""
    selected = tuple(SCENARIOS if scenarios is None else scenarios)
    validator = PersonaConsistencyValidator()
    with install_persona_net_guard() as guard:
        results = tuple(_evaluate(validator, scenario) for scenario in selected)
        network_calls = guard.network_calls
    return ConsistencyReport(scenarios=results, network_calls=network_calls)


def _evaluate(
    validator: PersonaConsistencyValidator,
    scenario: CallerScenario,
) -> ScenarioResult:
    result: ValidationResult = validator.validate(
        scenario.captain_text,
        language=scenario.language,
        category=scenario.category,
    )
    return ScenarioResult(
        id=scenario.id,
        language=scenario.language,
        category=scenario.category,
        ok=result.ok,
        breaks=result.breaks,
    )
