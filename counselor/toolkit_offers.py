"""Limited-time → full price → last-chance coupon cycle for toolkit purchase."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

PHASE_LIMITED = "limited"
PHASE_FULL = "full"
PHASE_LAST_CHANCE = "last_chance"
PHASE_ENDED = "ended"

# v2: coupon is only stored after Apply (or checkout auto-apply), not on page view.
SESSION_COUPON_KEY = "counselor_toolkit_coupon_v2"


def _norm_code(code):
    return (code or "").strip().upper()


def offer_windows(settings):
    """Return (limited_end, full_end, last_chance_end) datetimes."""
    limited_end = settings.limited_offer_ends_at
    if limited_end is None:
        limited_end = timezone.now() + timedelta(days=7)
    full_end = limited_end + timedelta(days=int(settings.full_price_days or 3))
    last_end = full_end + timedelta(days=int(settings.last_chance_days or 2))
    return limited_end, full_end, last_end


def current_phase(settings, now=None):
    now = now or timezone.now()
    limited_end, full_end, last_end = offer_windows(settings)
    if now < limited_end:
        return PHASE_LIMITED
    if now < full_end:
        return PHASE_FULL
    if now < last_end:
        return PHASE_LAST_CHANCE
    return PHASE_ENDED


def phase_coupon(settings, phase=None):
    phase = phase or current_phase(settings)
    if phase == PHASE_LIMITED:
        return _norm_code(settings.limited_coupon_code)
    if phase == PHASE_LAST_CHANCE:
        return _norm_code(settings.last_chance_coupon_code)
    return ""


def phase_offer_price(settings, phase=None):
    phase = phase or current_phase(settings)
    mrp = int(settings.price or 0)
    if phase == PHASE_LIMITED:
        return int(settings.limited_offer_price or mrp)
    if phase == PHASE_LAST_CHANCE:
        return int(settings.last_chance_price or mrp)
    return mrp


def validate_coupon(settings, code, now=None):
    """
    Return (ok, phase, charge_amount, message).
    ok is False when the code is invalid or not usable in the current window.
    """
    now = now or timezone.now()
    phase = current_phase(settings, now=now)
    mrp = int(settings.price or 0)
    code = _norm_code(code)
    if not code:
        return False, phase, mrp, "Enter a coupon code."

    limited_code = _norm_code(settings.limited_coupon_code)
    last_code = _norm_code(settings.last_chance_coupon_code)

    if phase == PHASE_LIMITED and limited_code and code == limited_code:
        return True, phase, int(settings.limited_offer_price or mrp), "Limited-time offer applied."
    if phase == PHASE_LAST_CHANCE and last_code and code == last_code:
        return True, phase, int(settings.last_chance_price or mrp), "Last-chance offer applied."

    if limited_code and code == limited_code and phase != PHASE_LIMITED:
        return False, phase, mrp, "This limited-time coupon has expired."
    if last_code and code == last_code and phase != PHASE_LAST_CHANCE:
        if phase in (PHASE_LIMITED, PHASE_FULL):
            return False, phase, mrp, "This last-chance coupon is not active yet."
        return False, phase, mrp, "This last-chance coupon has expired."
    return False, phase, mrp, "Invalid coupon code."


def resolve_checkout(settings, applied_code=None, auto_apply=None, now=None):
    """
    Resolve what the buy card should show and what Razorpay should charge.

    Returns a dict used by the toolkit view / payment order.
    """
    now = now or timezone.now()
    phase = current_phase(settings, now=now)
    limited_end, full_end, last_end = offer_windows(settings)
    mrp = int(settings.price or 0)
    auto = settings.auto_apply_coupon if auto_apply is None else bool(auto_apply)
    active_code = phase_coupon(settings, phase)
    offer_price = phase_offer_price(settings, phase)

    applied = _norm_code(applied_code)
    coupon_ok = False
    coupon_message = ""
    charge = mrp

    if applied:
        coupon_ok, _phase, charge, coupon_message = validate_coupon(settings, applied, now=now)
        if not coupon_ok:
            applied = ""
            charge = mrp
    elif auto and active_code and phase in (PHASE_LIMITED, PHASE_LAST_CHANCE):
        # Checkout-only fallback: discount without an explicit Apply click.
        # Page UI should pass auto_apply=False so MRP stays until Apply.
        applied = active_code
        coupon_ok = True
        charge = offer_price
        coupon_message = (
            "Limited-time offer applied."
            if phase == PHASE_LIMITED
            else "Last-chance offer applied."
        )

    if phase == PHASE_LIMITED:
        ends_at = limited_end
        headline = "Limited-time offer"
        subcopy = "Use the coupon below before it expires."
    elif phase == PHASE_FULL:
        ends_at = full_end
        headline = "Offer ended — full price"
        subcopy = "A last-chance coupon unlocks after this full-price window."
    elif phase == PHASE_LAST_CHANCE:
        ends_at = last_end
        headline = "Last chance offer"
        subcopy = "Final coupon window — apply before it expires."
    else:
        ends_at = None
        headline = "Standard price"
        subcopy = "Current promotional windows have ended."

    savings = max(0, mrp - int(charge or 0))
    return {
        "phase": phase,
        "mrp": mrp,
        "mrp_fmt": "{:,}".format(mrp),
        "charge": int(charge or mrp),
        "charge_fmt": "{:,}".format(int(charge or mrp)),
        "offer_price": offer_price,
        "offer_price_fmt": "{:,}".format(offer_price),
        "savings": savings,
        "savings_fmt": "{:,}".format(savings),
        "active_coupon": active_code,
        "applied_coupon": applied,
        "coupon_applied": bool(coupon_ok and applied),
        "coupon_message": coupon_message,
        "auto_apply": auto,
        "headline": headline,
        "subcopy": subcopy,
        "ends_at": ends_at,
        "ends_at_iso": ends_at.isoformat() if ends_at else "",
        "limited_end": limited_end,
        "full_end": full_end,
        "last_end": last_end,
        "is_discounted": int(charge or mrp) < mrp,
    }
