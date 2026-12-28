"""The Help page: guides for whoever is signed in.

Not part of apps.service_desk, because its pages are switched off for plans without
the service desk, and everyone needs help.
"""
from django.conf import settings
from django.db.models import F
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import ReadOnlyModelViewSet

from apps.accounts.permissions import IsInternalUser
from apps.service_desk.models import KnowledgeArticle


class GuideSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source='category.name', read_only=True)

    class Meta:
        model = KnowledgeArticle
        fields = ['id', 'slug', 'title', 'category_name', 'updated_at']


class GuideDetailSerializer(GuideSerializer):
    class Meta(GuideSerializer.Meta):
        fields = [*GuideSerializer.Meta.fields, 'content']


class GuideViewSet(ReadOnlyModelViewSet):
    permission_classes = [IsInternalUser]
    lookup_field = 'slug'
    pagination_class = None
    search_fields = ['title', 'content']

    def get_serializer_class(self):
        return GuideDetailSerializer if self.action == 'retrieve' else GuideSerializer

    def get_queryset(self):
        guides = KnowledgeArticle.objects.select_related('category').order_by('category__name', 'title')
        if getattr(self, 'swagger_fake_view', False):
            return guides
        guides = guides.readable_by(self.request.user)
        if settings.ENABLED_MODULES:
            guides = guides.exclude(module__in=settings.GATEABLE_MODULES - settings.ENABLED_MODULES)
        return guides

    @action(detail=True, methods=['post'])
    def viewed(self, request, slug=None):
        KnowledgeArticle.objects.filter(pk=self.get_object().pk).update(views_count=F('views_count') + 1)
        return Response(status=204)
