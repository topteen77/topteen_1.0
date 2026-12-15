import json
import logging
import uuid
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from core import choices
from counselor.models import Counselor, CounselorToolkitResource, CounselorToolkitSettings
from counselor.toolkit import build_toolkit_index, toolkit_access_for_user, user_can_read_toolkit_file

logger = logging.getLogger(__name__)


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
    if offer_purchase:
        payment, payment_record_id, payment_error = _razorpay_order_for_toolkit(
            request.user, toolkit_settings
        )

    context = {
        "counselor": counselor,
        "coun_id": counselor.id,
        "has_toolkit_access": has_access,
        "toolkit_access_via": access_via,
        "offer_purchase": offer_purchase,
        "toolkit_price": int(toolkit_settings.price),
        "toolkit_price_fmt": "{:,}".format(int(toolkit_settings.price)),
        "toolkit_index": index,
        "just_paid": request.GET.get("paid") == "1" and has_access,
        "payment": payment,
        "payment_record_id": payment_record_id,
        "payment_error": payment_error,
        "razorpay_key": getattr(settings, "RAZORPAY_API_KEY", "") or "",
        "toolkit_url": success_url,
    }
    return render(request, "template_v2/counselor/toolkit.html", context)


def _razorpay_order_for_toolkit(user, toolkit_settings):
    from payments.models import Payment

    amount = int(toolkit_settings.price)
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
        return JsonResponse({"success": True, "already_paid": True})
    if not payment.update_payment(gateway_payment_id, gateway_order_id, gateway_signature):
        return JsonResponse({"success": False, "error": "Payment could not be verified."}, status=400)
    return JsonResponse({"success": True})
