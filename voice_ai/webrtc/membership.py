"""The association's membership page, which the Captain names on browser calls.

Joining and paying happen on HelloAsso, in a tab the caller opens from
``/call``. Nothing here takes, starts, or checks a payment. This page is not on
the SMS allowlist either: phone calls keep the public pages in ``actions.sms``.

The link is the one on https://berrymappemonde.org/fr/association/, and the
price is the one on the HelloAsso page (adhésion pour une année glissante,
10 euros). Both were read on 25 December 2026. The address names the
2026-2027 campaign: check it when the association opens a new one.
"""

from __future__ import annotations

MEMBERSHIP_URL = (
    "https://www.helloasso.com/associations/berry-mappemonde/adhesions/adhesion-2026-2027"
)
MEMBERSHIP_PRICE_EUR = 10

# Spoken on a browser call. ``/call`` always shows the link, so "on this page" holds.
MEMBERSHIP_OFFER: dict[str, str] = {
    "en": (
        "You can join the association on HelloAsso, "
        f"for {MEMBERSHIP_PRICE_EUR} euros a year. The link is on this page. "
        "I can't take any payment on this call."
    ),
    "fr": (
        "Vous pouvez adhérer à l'association sur HelloAsso, "
        f"pour {MEMBERSHIP_PRICE_EUR} euros par an. Le lien est sur cette page. "
        "Je ne prends aucun paiement pendant cet appel."
    ),
}
# Spoken on a phone call when the caller asks the membership price and the
# sourced membership sheet is not grounded. There is no page link to name,
# and HelloAsso stays off the SMS allowlist.
PHONE_MEMBERSHIP_INFO: dict[str, str] = {
    "en": (
        "The association membership is "
        f"{MEMBERSHIP_PRICE_EUR} euros a year. "
        "I can't take any payment on this call. "
        "I can send a public link by SMS, or hand you to the crew."
    ),
    "fr": (
        "L'adhésion à l'association coûte "
        f"{MEMBERSHIP_PRICE_EUR} euros par an. "
        "Je ne prends aucun paiement pendant cet appel. "
        "Je peux envoyer un lien public par SMS, ou vous passer l'équipage."
    ),
}
# "Send me the link" on a browser call, which has no phone number to text.
NO_SMS_LINK_ON_PAGE: dict[str, str] = {
    "en": (
        "I cannot send a text message on a browser call. "
        "The link to join the association is on this page."
    ),
    "fr": (
        "Je ne peux pas envoyer de SMS depuis le navigateur. "
        "Le lien pour adhérer à l'association est sur cette page."
    ),
}
