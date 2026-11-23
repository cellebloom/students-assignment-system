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
