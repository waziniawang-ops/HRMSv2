from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register('faces', views.FaceDescriptorViewSet, basename='face-descriptor')
router.register('records', views.AttendanceRecordViewSet, basename='attendance-record')

urlpatterns = [
    path('', include(router.urls)),
    path('kiosk/activate/', views.KioskActivateView.as_view(), name='kiosk-activate'),
    path('kiosk/revoke-all/', views.KioskRevokeAllView.as_view(), name='kiosk-revoke-all'),
    path('verify/', views.FaceVerifyView.as_view(), name='face-verify'),
]
