from django.conf import settings
from django.db import models


class PlagiarismTask(models.Model):
    assignment = models.ForeignKey("assignments.Assignment", on_delete=models.PROTECT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    threshold = models.FloatField(default=0.8)
    status = models.CharField(max_length=20, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    error = models.CharField(max_length=255, blank=True)
    algorithm = models.CharField(max_length=80, default="jieba-tfidf-cosine-v1")


class TaskItem(models.Model):
    task = models.ForeignKey(PlagiarismTask, related_name="items", on_delete=models.CASCADE)
    version = models.ForeignKey("submissions.SubmissionVersion", on_delete=models.PROTECT)
    status = models.CharField(max_length=20, default="pending")
    error = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["task", "version"], name="unique_task_version")]


class SimilarityResult(models.Model):
    task = models.ForeignKey(PlagiarismTask, related_name="results", on_delete=models.CASCADE)
    left = models.ForeignKey(TaskItem, related_name="+", on_delete=models.CASCADE)
    right = models.ForeignKey(TaskItem, related_name="+", on_delete=models.CASCADE)
    score = models.FloatField()


class ReviewDecision(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "已认定抄袭"
        DISMISSED = "dismissed", "排除嫌疑"
        WITHDRAWN = "withdrawn", "已撤销"

    class Treatment(models.TextChoices):
        RESUBMIT = "resubmit", "要求重新提交"
        DEDUCT = "deduct", "扣除部分分数"
        ZERO = "zero", "作业记零分"
        MANUAL = "manual", "由教师另行处理"

    result = models.ForeignKey(SimilarityResult, on_delete=models.PROTECT, related_name="decisions")
    version = models.ForeignKey("submissions.SubmissionVersion", on_delete=models.PROTECT, related_name="plagiarism_decisions")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Status.choices)
    treatment = models.CharField(max_length=12, choices=Treatment.choices, blank=True)
    reason = models.TextField()
    resubmit_deadline = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["result", "version"], name="unique_pair_version_review")]


class ReviewAppeal(models.Model):
    class Outcome(models.TextChoices):
        UPHOLD = "uphold", "维持原处理"
        REVOKE = "revoke", "撤销认定"
        ADJUST = "adjust", "调整处理方式"

    decision = models.ForeignKey(ReviewDecision, on_delete=models.PROTECT, related_name="appeals")
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    reply = models.TextField(blank=True)
    outcome = models.CharField(max_length=12, choices=Outcome.choices, blank=True)
    outcome_detail = models.CharField(max_length=200, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["decision"], condition=models.Q(resolved_at__isnull=True), name="one_pending_review_appeal"),
        ]
