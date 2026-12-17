import json
import logging
import uuid
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from core import choices
from counselor.models import (
    Counselor,
    CounselorCourse,
    CounselorToolkitResource,
    CounselorToolkitSettings,
)
from counselor.toolkit import build_toolkit_index, toolkit_access_for_user, user_can_read_toolkit_file
from counselor.toolkit_offers import (
    SESSION_COUPON_KEY,
    resolve_checkout,
    validate_coupon,
)

logger = logging.getLogger(__name__)


def _counselor_course_offer():
    """Public course offer shown on the locked toolkit page (toolkit free with course)."""
    course = CounselorCourse.objects.order_by("id").first()
    if not course:
        return {
            "has_course_offer": False,
            "counselor_course": None,
            "counselor_course_title": "Career Counselor Course",
            "counselor_course_price": 0,
            "counselor_course_price_fmt": "0",
            "counselor_course_mrp": 0,
            "counselor_course_mrp_fmt": "",
            "counselor_course_has_discount": False,
            "counselor_course_buy_url": reverse("counselor:CounselorCoursepayment") + "?auto_pay=1",
            "counselor_course_detail_url": reverse("counselor:counselor_course_detail"),
        }
    charge = int(course.get_charge_amount_rupees())
    mrp = int(course.actual_price or charge or 0)
    title = (course.title or "").strip() or "Career Counselor Course"
    return {
        "has_course_offer": True,
        "counselor_course": course,
        "counselor_course_title": title,
        "counselor_course_price": charge,
        "counselor_course_price_fmt": "{:,}".format(charge),
        "counselor_course_mrp": mrp,
        "counselor_course_mrp_fmt": "{:,}".format(mrp) if mrp and mrp > charge else "",
        "counselor_course_has_discount": bool(mrp and charge and mrp > charge),
        "counselor_course_buy_url": reverse("counselor:CounselorCoursepayment") + "?auto_pay=1",
        "counselor_course_detail_url": reverse("counselor:counselor_course_detail"),
    }


def _owned_counselor(request, coun_id):
    counselor = get_object_or_404(Counselor, id=coun_id)
    user = request.user
    if getattr(user, "is_staff", False):
        return counselor
    if getattr(user, "user_type", None) != choices.UserType.COUNSELOR:
        raise Http404("Counselor toolkit is available after counselor login.")
    if counselor.coun_user_id != user.id:
        raise Http404("You don't have permission to open this counselor toolkit.")
    return counselor


def _safe_pdf_name(resource):
    name = (resource.original_filename or "").strip() or "toolkit.pdf"
    name = name.replace("\\", "/").split("/")[-1].replace('"', "")
    if not name.lower().endswith(".pdf"):
        name = f"{name}.pdf"
    ascii_name = name.encode("ascii", "ignore").decode() or "toolkit.pdf"
    return name, ascii_name


@never_cache
@login_required(login_url=reverse_lazy("users:login"))
def toolkit_buy_start(request):
    """
    Standalone toolkit Book Now entry:
    login → counselor toolkit page with checkout opened (?pay=1).
    """
    counselor = (
        Counselor.objects.filter(coun_user=request.user).order_by("id").first()
    )
    if not counselor:
        return redirect(reverse("counselor:CounselorCoursepayment") + "#pricing")
    has_access, _via = toolkit_access_for_user(request.user)
    dest = reverse("counselor:toolkit", args=[counselor.id])
    if not has_access:
        dest = f"{dest}?pay=1"
    return redirect(dest)


@never_cache
@ensure_csrf_cookie
@login_required(login_url=reverse_lazy("users:login"))
def counselor_toolkit(request, coun_id):
    counselor = _owned_counselor(request, coun_id)
    has_access, access_via = toolkit_access_for_user(request.user)
    # Staff can preview the library. Purchase is only for a counselor who is not included yet.
    offer_purchase = (
        not has_access
        and getattr(request.user, "user_type", None) == choices.UserType.COUNSELOR
    )
    toolkit_settings = CounselorToolkitSettings.load()
    outline = build_toolkit_index()
    if has_access:
        index = outline
    else:
        index = {
            "sections": [
                {
                    "id": section["id"],
                    "title": section["title"],
                    "objective": section["objective"],
                    "note": "",
                    "groups": [],
                    "resources": [],
                    "count": section["count"],
                }
                for section in outline["sections"]
            ],
            "resource_count": outline["resource_count"],
            "category_count": outline["category_count"],
        }

    payment = None
    payment_record_id = None
    payment_error = ""
    success_url = request.build_absolute_uri(
        reverse("counselor:toolkit", args=[counselor.id])
    )
    # Optional one-click apply via ?coupon=CODE (explicit apply, then celebrate).
    query_coupon = (request.GET.get("coupon") or "").strip()
    if query_coupon and (offer_purchase or not has_access):
        ok, _phase, _amt, _msg = validate_coupon(toolkit_settings, query_coupon)
        if ok:
            request.session[SESSION_COUPON_KEY] = query_coupon.strip().upper()
        else:
            request.session.pop(SESSION_COUPON_KEY, None)

    session_code = request.session.get(SESSION_COUPON_KEY)
    # UI shows MRP until the counselor taps Apply (session coupon). Do not
    # silently auto-apply on page view — that made Apply look like a no-op.
    offer = resolve_checkout(
        toolkit_settings,
        applied_code=session_code,
        auto_apply=False,
    )
    # Keep admin preference for checkout fallback even when UI waits for Apply.
    offer["auto_apply"] = bool(toolkit_settings.auto_apply_coupon)
    if not offer.get("coupon_applied"):
        request.session.pop(SESSION_COUPON_KEY, None)

    if offer_purchase:
        payment, payment_record_id, payment_error = _razorpay_order_for_toolkit(
            request.user,
            toolkit_settings,
            amount=int(offer["charge"]),
        )

    context = {
        "counselor": counselor,
        "coun_id": counselor.id,
        "has_toolkit_access": has_access,
        "toolkit_access_via": access_via,
        "offer_purchase": offer_purchase,
        "toolkit_price": int(offer["charge"]),
        "toolkit_price_fmt": offer["charge_fmt"],
        "toolkit_mrp": int(offer["mrp"]),
        "toolkit_mrp_fmt": offer["mrp_fmt"],
        "toolkit_offer": offer,
        "toolkit_index": index,
        "just_paid": request.GET.get("paid") == "1" and has_access,
        "payment": payment,
        "payment_record_id": payment_record_id,
        "payment_error": payment_error,
        "razorpay_key": getattr(settings, "RAZORPAY_API_KEY", "") or "",
        "toolkit_url": success_url,
        "toolkit_coupon_apply_url": reverse("counselor:apply_toolkit_coupon"),
        "toolkit_celebrate": request.GET.get("celebrate") == "1" and bool(offer.get("coupon_applied")),
        "toolkit_open_pay": request.GET.get("pay") == "1" and bool(payment),
    }
    if offer_purchase or not has_access:
        context.update(_counselor_course_offer())
    # Unlocked: focused learning layout (sidebar + content + My Dashboard), like course learning.
    # Locked: dashboard buy / marketing page.
    template_name = (
        "template_v2/counselor/toolkit_learning.html"
        if has_access
        else "template_v2/counselor/toolkit.html"
    )
    return render(request, template_name, context)


def _razorpay_order_for_toolkit(user, toolkit_settings, amount=None):
    from payments.models import Payment

    amount = int(amount if amount is not None else toolkit_settings.price)
    try:
        import razorpay

        client = razorpay.Client(auth=(settings.RAZORPAY_API_KEY, settings.RAZORPAY_API_SECRET))
    except Exception:
        logger.exception("Counselor toolkit checkout could not start")
        return None, None, "Checkout is unavailable right now. Please try again later."

    existing = (
        Payment.objects.filter(
            user=user,
            obj_type=choices.PaymentObjectType.COUNSELOR_TOOLKIT,
            obj_id=toolkit_settings.pk,
            is_success=choices.YesNoChoices.NO,
            amount=amount,
            gateway_order_id__isnull=False,
        )
        .exclude(gateway_order_id="")
        .order_by("-created")
        .first()
    )
    if existing and existing.gateway_order_id:
        try:
            order = client.order.fetch(existing.gateway_order_id)
            if order:
                return order, existing.id, ""
        except Exception:
            existing = None

    receipt = f"toolkit_{uuid.uuid4().hex[:12]}"
    payment_record = Payment.objects.create(
        user=user,
        amount=amount,
        currency=choices.Currency.IND,
        gateway_receipt=receipt,
        obj_type=choices.PaymentObjectType.COUNSELOR_TOOLKIT,
        obj_id=toolkit_settings.pk,
        is_success=choices.YesNoChoices.NO,
    )
    try:
        order = client.order.create(
            {
                "amount": amount * 100,
                "currency": "INR",
                "receipt": receipt,
            }
        )
    except Exception:
        logger.exception("Counselor toolkit Razorpay order failed")
        return None, payment_record.id, "Checkout is unavailable right now. Please try again later."
    payment_record.gateway_order_id = order.get("id")
    payment_record.save()
    return order, payment_record.id, ""


@login_required(login_url=reverse_lazy("users:login"))
def apply_toolkit_coupon(request):
    if request.method != "POST":
        return JsonResponse({"success": False, "error": "Invalid request method"}, status=405)
    if getattr(request.user, "user_type", None) != choices.UserType.COUNSELOR and not getattr(
        request.user, "is_staff", False
    ):
        return JsonResponse({"success": False, "error": "Not allowed"}, status=403)
    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        data = request.POST
    code = (data.get("coupon_code") or data.get("code") or "").strip()
    clear = bool(data.get("clear"))
    settings_obj = CounselorToolkitSettings.load()
    if clear or not code:
        request.session.pop(SESSION_COUPON_KEY, None)
        offer = resolve_checkout(settings_obj, applied_code="", auto_apply=False)
        return JsonResponse({"success": True, "cleared": True, "offer": _offer_json(offer)})

    ok, phase, amount, message = validate_coupon(settings_obj, code)
    if not ok:
        return JsonResponse(
            {"success": False, "error": message, "phase": phase, "amount": amount},
            status=400,
        )
    request.session[SESSION_COUPON_KEY] = code.strip().upper()
    offer = resolve_checkout(settings_obj, applied_code=request.session[SESSION_COUPON_KEY])
    return JsonResponse(
        {
            "success": True,
            "message": message,
            "offer": _offer_json(offer),
        }
    )


def _offer_json(offer):
    return {
        "phase": offer.get("phase"),
        "mrp": offer.get("mrp"),
        "mrp_fmt": offer.get("mrp_fmt"),
        "charge": offer.get("charge"),
        "charge_fmt": offer.get("charge_fmt"),
        "savings": offer.get("savings"),
        "savings_fmt": offer.get("savings_fmt"),
        "active_coupon": offer.get("active_coupon"),
        "applied_coupon": offer.get("applied_coupon"),
        "coupon_applied": offer.get("coupon_applied"),
        "coupon_message": offer.get("coupon_message"),
        "headline": offer.get("headline"),
        "subcopy": offer.get("subcopy"),
        "ends_at_iso": offer.get("ends_at_iso"),
        "is_discounted": offer.get("is_discounted"),
        "auto_apply": offer.get("auto_apply"),
    }


@login_required(login_url=reverse_lazy("users:login"))
def counselor_toolkit_file(request, resource_id):
    resource = get_object_or_404(
        CounselorToolkitResource.objects.select_related("category"),
        pk=resource_id,
    )
    if not user_can_read_toolkit_file(request.user, resource):
        raise Http404("This toolkit document is not available.")
    try:
        handle = resource.document.open("rb")
    except Exception:
        logger.exception("Could not open counselor toolkit PDF %s", resource_id)
        raise Http404("This toolkit document is not available.")
    filename, ascii_name = _safe_pdf_name(resource)
    inline = request.GET.get("inline") == "1"
    disposition = "inline" if inline else "attachment"
    response = FileResponse(handle, content_type="application/pdf")
    response["Content-Disposition"] = (
        f'{disposition}; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(filename)}'
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required(login_url=reverse_lazy("users:login"))
def update_counselor_toolkit_payment(request):
    from payments.models import Payment

    if request.method != "POST":
        return JsonResponse({"success": False, "error": "Invalid request method"}, status=405)
    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid payment details"}, status=400)

    payment_id = data.get("payment_id")
    gateway_payment_id = data.get("gateway_payment_id")
    gateway_order_id = data.get("gateway_order_id")
    gateway_signature = data.get("gateway_signature")
    if not all([payment_id, gateway_payment_id, gateway_order_id, gateway_signature]):
        return JsonResponse({"success": False, "error": "Missing payment details"}, status=400)

    payment = get_object_or_404(
        Payment,
        id=payment_id,
        user=request.user,
        obj_type=choices.PaymentObjectType.COUNSELOR_TOOLKIT,
    )
    if payment.is_success == choices.YesNoChoices.YES:
        request.session.pop(SESSION_COUPON_KEY, None)
        return JsonResponse({"success": True, "already_paid": True})
    if not payment.update_payment(gateway_payment_id, gateway_order_id, gateway_signature):
        return JsonResponse({"success": False, "error": "Payment could not be verified."}, status=400)
    # Coupon only “counts” once payment succeeds; clear the preview session code.
    request.session.pop(SESSION_COUPON_KEY, None)
    return JsonResponse({"success": True})
