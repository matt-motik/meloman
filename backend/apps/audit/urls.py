from rest_framework.routers import SimpleRouter

from apps.audit.views import JournalViewSet

router = SimpleRouter()
router.register("journal", JournalViewSet, basename="journal")

urlpatterns = router.urls
