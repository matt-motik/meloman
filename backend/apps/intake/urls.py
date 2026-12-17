from django.urls import path
from rest_framework.routers import SimpleRouter

from apps.intake.views import CandidateViewSet, ScanView

router = SimpleRouter()
router.register("candidates", CandidateViewSet, basename="candidate")

urlpatterns = [
    path("scan/", ScanView.as_view(), name="scan"),
    *router.urls,
]
