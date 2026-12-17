"""Deploy / load-balancer liveness. Intentionally avoids DB and cache."""

from django.http import HttpResponse
from django.views.decorators.http import require_GET


@require_GET
def health(request):
    return HttpResponse("ok\n", content_type="text/plain", status=200)
