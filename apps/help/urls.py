from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import GuideViewSet

router = DefaultRouter()
router.register('guides', GuideViewSet, basename='help-guide')

urlpatterns = [path('', include(router.urls))]
