from django.conf import settings
from django.db import models
from django.db.models import Q


class Grade(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "草稿"
        PUBLISHED = "published", "已发布"
        WITHDRAWN = "withdrawn", "已撤回"

    version = models.OneToOneField("submissions.SubmissionVersion", on_delete=models.PROTECT, related_name="grade")
    graded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    score = models.DecimalField(max_digits=5, decimal_places=2)
    comment = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    published_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    automatic_zero = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "grade"
        constraints = [
            models.CheckConstraint(check=Q(score__gte=0, score__lte=100), name="grade_score_range"),
            models.CheckConstraint(
                check=Q(status="published", published_at__isnull=False) | Q(status__in=["draft", "withdrawn"], published_at__isnull=True),
                name="grade_publication_state",
            ),
        ]


class Appeal(models.Model):
    grade = models.ForeignKey(Grade, on_delete=models.PROTECT, related_name="appeals")
    reason = models.TextField()
    original_score = models.DecimalField(max_digits=5, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)
    reply = models.TextField(blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["grade"], condition=Q(resolved_at__isnull=True), name="one_pending_grade_appeal"),
        ]
