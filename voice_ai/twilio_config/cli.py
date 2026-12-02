"""Offline CLI for the Conversation Relay dry-run."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace

from voice_ai.twilio_config.config import ConversationRelayConfig
from voice_ai.twilio_config.manifest import TacVsCrManifestBuilder
from voice_ai.twilio_config.validate import validate_config, validate_manifest, validate_twiml


def main(argv: list[str] | None = None) -> int:
    """Print TwiML or a JSON manifest. ``--validate`` exits 1 when checks fail.

    The command does not read credentials and does not open a socket.
    """
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code in (0, None):
            return 0
        return code if isinstance(code, int) else 2

    try:
        config = _config_from_args(args)
        manifest = TacVsCrManifestBuilder(config).build(args.mode)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    rendered = _render(manifest, args.output_format)
    if args.validate:
        errors = _errors(config, manifest)
        if errors:
            sys.stdout.write(rendered)
            for error in errors:
                print(error, file=sys.stderr)
            return 1
    sys.stdout.write(rendered)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.twilio_config",
        description=(
            "Print Conversation Relay TwiML or a CR/TAC manifest and optionally "
            "dry-run it. Offline: no Twilio call, no ElevenLabs call, no DNS. "
            "Exit 0 when valid, 1 when validation fails, 2 on usage errors."
        ),
    )
    parser.add_argument("--mode", required=True, choices=("cr", "tac"))
    parser.add_argument("--lang", required=True, choices=("en", "fr"))
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("twiml", "json"),
        default="twiml",
        help="twiml prints the XML document. json prints the deployment manifest.",
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Exit 1 when URLs, framing, secrets, domains, or money prompts fail.",
    )
    parser.add_argument("--websocket-url", default=None)
    parser.add_argument("--action-url", default=None)
    parser.add_argument("--status-url", default=None)
    parser.add_argument("--voice-id", default=None)
    parser.add_argument("--greeting", default=None)
    parser.add_argument("--fallback", default=None)
    return parser


def _config_from_args(args: argparse.Namespace) -> ConversationRelayConfig:
    config = ConversationRelayConfig.for_language(args.lang)
    changes: dict[str, str] = {}
    if args.websocket_url is not None:
        changes["websocket_url"] = args.websocket_url
    if args.action_url is not None:
        changes["action_url"] = args.action_url
    if args.status_url is not None:
        changes["status_url"] = args.status_url
    if args.voice_id is not None:
        changes["voice_id"] = args.voice_id
    if args.greeting is not None:
        changes["welcome_greeting"] = args.greeting
    if args.fallback is not None:
        changes["fallback_say"] = args.fallback
    if not changes:
        return config
    return replace(config, **changes)


def _render(manifest: dict[str, object], output_format: str) -> str:
    if output_format == "json":
        return json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    twiml = manifest["twiml"]
    if not isinstance(twiml, str):
        raise TypeError("manifest twiml is not text")
    return twiml


def _errors(config: ConversationRelayConfig, manifest: dict[str, object]) -> tuple[str, ...]:
    twiml = manifest.get("twiml")
    twiml_errors = validate_twiml(twiml).errors if isinstance(twiml, str) else ("manifest-twiml",)
    found = (
        *validate_config(config).errors,
        *twiml_errors,
        *validate_manifest(manifest).errors,
    )
    return tuple(dict.fromkeys(found))
