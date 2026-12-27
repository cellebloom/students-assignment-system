from django.conf import settings
from django.db import models


class PlagiarismTask(models.Model):
    class HistoryRange(models.TextChoices):
        RECENT = "recent", "近 3 个学年"
        ALL = "all", "全部历史"
    assignment = models.ForeignKey("assignments.Assignment", on_delete=models.PROTECT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    threshold = models.FloatField(default=0.8)
    status = models.CharField(max_length=20, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    error = models.CharField(max_length=255, blank=True)
    algorithm = models.CharField(max_length=80, default="jieba-tfidf-cosine-v1")
    include_history = models.BooleanField(default=False)
    history_range = models.CharField(max_length=8, choices=HistoryRange.choices, blank=True, default="")
    # Execution ownership (P-A): the worker that holds execution_token owns the
    # running task; a stale claim can be taken over only via an atomic UPDATE.
    execution_token = models.CharField(max_length=64, blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)


class TaskItem(models.Model):
    class Scope(models.TextChoices):
        CURRENT = "current", "本次作业"
        HISTORY = "history", "往年提交"

    task = models.ForeignKey(PlagiarismTask, related_name="items", on_delete=models.CASCADE)
    version = models.ForeignKey("submissions.SubmissionVersion", on_delete=models.PROTECT)
    status = models.CharField(max_length=20, default="pending")
    error = models.CharField(max_length=255, blank=True)
    scope = models.CharField(max_length=10, choices=Scope.choices, default=Scope.CURRENT)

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


class WebCompareTask(models.Model):
    """One web-comparison run for a submission of an assignment."""

    class Status(models.TextChoices):
        PENDING = "pending", "待执行"
        RUNNING = "running", "执行中"
        COMPLETED = "completed", "已完成"
        FAILED = "failed", "失败"

    assignment = models.ForeignKey("assignments.Assignment", on_delete=models.PROTECT)
    version = models.ForeignKey("submissions.SubmissionVersion", on_delete=models.PROTECT, related_name="web_compare_tasks")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    threshold = models.FloatField(default=0.8)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    error = models.CharField(max_length=255, blank=True)
    checked_sentences = models.IntegerField(default=0)
    summary = models.TextField(blank=True, default="")
    # Execution ownership (P-A): same lease semantics as PlagiarismTask.
    execution_token = models.CharField(max_length=64, blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]


class WebCompareHit(models.Model):
    """One sentence of a submission matched against a search result snippet."""

    task = models.ForeignKey(WebCompareTask, related_name="hits", on_delete=models.CASCADE)
    sentence = models.TextField()
    query = models.CharField(max_length=255)
    title = models.CharField(max_length=300)
    url = models.CharField(max_length=500)
    snippet = models.TextField(blank=True)
    score = models.FloatField()
    flagged = models.BooleanField(default=False)


class CodeCompareTask(models.Model):
    """Local code-similarity comparison for the latest programming submissions.

    Evidence level is strictly Local Code Similarity: shared-code indicator
    between submissions of this system, never an automatic plagiarism finding.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "待执行"
        RUNNING = "running", "执行中"
        COMPLETED = "completed", "已完成"
        FAILED = "failed", "失败"

    assignment = models.ForeignKey("assignments.Assignment", on_delete=models.PROTECT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    threshold = models.FloatField(default=0.5)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    algorithm = models.CharField(max_length=80, default="token-gram-winnowing-v1")
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=255, blank=True)
    summary = models.TextField(blank=True, default="")
    execution_token = models.CharField(max_length=64, blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]


class CodeCompareItem(models.Model):
    """One submission version inside a code comparison task."""

    task = models.ForeignKey(CodeCompareTask, related_name="items", on_delete=models.CASCADE)
    version = models.ForeignKey("submissions.SubmissionVersion", on_delete=models.PROTECT)
    status = models.CharField(max_length=20, default="pending")   # pending/eligible/skipped/failed
    error = models.CharField(max_length=255, blank=True)
    language = models.CharField(max_length=20, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "version"], name="unique_code_task_version"),
        ]


class CodeSimilarityResult(models.Model):
    """One pairwise local code similarity outcome.

    evidence_level is always "local_code_similarity" for rows created by this
    pipeline; Potential Online Source and Verified Code Match live in other
    workflows and must never be recorded here.
    """

    task = models.ForeignKey(CodeCompareTask, related_name="results", on_delete=models.CASCADE)
    left = models.ForeignKey("submissions.SubmissionVersion", related_name="code_results_left", on_delete=models.PROTECT)
    right = models.ForeignKey("submissions.SubmissionVersion", related_name="code_results_right", on_delete=models.PROTECT)
    score = models.FloatField()
    jaccard = models.FloatField(default=0.0)
    evidence_level = models.CharField(max_length=40, default="local_code_similarity")
    fragments = models.JSONField(default=list)
    shared_fingerprints = models.IntegerField(default=0)
    left_fingerprints = models.IntegerField(default=0)
    right_fingerprints = models.IntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "left", "right"], name="unique_code_pair"),
        ]
