import logging

from topteens.celery import app
from communication.com_service import ComService
from io import BytesIO
from django.template.loader import get_template
from .models import User
# from xhtml2pdf import pisa

logger = logging.getLogger(__name__)


@app.task()
def grab_user_avatar(user_id):
    """Fetch the generated avatar after bulk student create so the upload request stays fast."""
    user = User.objects.filter(id=user_id).first()
    if not user or user.image:
        return
    try:
        user._grab_avatar()
    except Exception:
        logger.exception("grab_user_avatar failed for user_id=%s", user_id)


def enqueue_user_avatar(user):
    """Best-effort avatar fetch; never block the caller if Celery/Redis is down."""
    if not user or getattr(user, "id", None) is None or getattr(user, "image", None):
        return
    try:
        grab_user_avatar.delay(user.id)
    except Exception:
        logger.warning("Could not enqueue avatar fetch for user_id=%s", getattr(user, "id", None))

@app.task()
def send_otp_mail(username,otp_type):
    print()
    print(f"From Task",">"*30,username)
    print()
    cs=ComService()
    cs.send_otp(username,otp_type)
    print("Otp mail send successfully") 

@app.task()
def send_referral_mail(user_id,to):
    cs=ComService()
    return cs.send_referral(user_id,to)

# @app.task()
# def send_resume_mail(user_id):
#     cs=ComService()
#     user=User.objects.get(id=user_id)
#     template = get_template("mail/user/userresumepdf.html")
#     html  = template.render({})
#     result = BytesIO()
#     pdf = pisa.pisaDocument(BytesIO(html.encode("ISO-8859-1")), result)
#     pdf = result.getvalue()
#     filename="Resume.pdf"
#     cs.send_resume_builder_resume_mail(user,pdf,filename,'application/pdf')