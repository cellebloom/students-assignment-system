"""Read-only operation log page (NFR08). Admin-only, existing table only."""
from __future__ import annotations

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import CharField, Q
from django.db.models.functions import Cast
from django.utils import timezone
from django.views.generic import TemplateView

from apps.accounts.models import UserRole
from apps.accounts.services import get_display_name, get_role

from apps.courses.models import Course

from .models import OperationLog

ACTION_LABELS = {
    "course.delete": "删除课程",
    "course.restore": "恢复课程",
    "course.archive": "归档课程",
    "course.reopen": "重新启用课程",
    "semester.update": "调整当前学期",
    "user.import": "批量导入账号",
    "user.profile": "修改个人信息",
    "user.reset_password": "重置密码",
    "course.create": "创建课程",
    "course.update": "修改课程",
    "member.add": "添加成员",
    "member.remove": "移出成员",
    "member.restore": "恢复成员",
    "assignment.create": "新建作业",
    "assignment.copy": "复制往年作业",
    "assignment.update": "修改作业",
    "assignment.publish": "发布作业",
    "assignment.close": "关闭作业",
    "assignment.close_zero": "关闭提交并将未交作业记零分",
    "assignment.reopen": "重新开放作业提交",
    "submission.create_version": "上传提交版本",
    "grade.save": "保存成绩",
    "grade.publish": "发布成绩",
    "grade.withdraw": "撤回成绩",
    "appeal.create": "提交成绩申诉",
    "appeal.resolve": "处理成绩申诉",
    "plagiarism.appeal_reply": "处理查重申诉",
    "user.create": "创建账号",
    "user.update": "修改账号",
}


def attach_course_details(rows):
    """Use creation snapshots first. Resolve older code-only entries in one query."""
    entries = [row for row in rows if row.action == "course.create" and row.target_type == "course"]
    ids = {int(row.target_id) for row in entries
           if not (row.detail or {}).get("name") and row.target_id.isdecimal() and len(row.target_id) <= 18}
    courses = {str(pk): c for pk, c in Course.objects.in_bulk(ids).items()}
    for row in entries:
        detail = row.detail or {}
        course = courses.get(row.target_id)
        row.course_name = detail.get("name") or (course.name if course else "")
        code = detail.get("code") or (course.code if course else "")
        semester = detail.get("semester") or (course.semester if course else "")
        row.course_info = " · ".join(value for value in (code, semester) if value)


class AuditLogPageView(LoginRequiredMixin, TemplateView):
    template_name = "audit/log_list.html"
    login_url = "/login/"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and get_role(request.user) != UserRole.ADMIN:
            raise PermissionDenied("仅管理员可以查看操作日志")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        queryset = OperationLog.objects.select_related("user", "user__profile").order_by("-created_at", "-id")
        query = self.request.GET.get("q", "").strip()[:200]
        if query:
            matching_ids = Course.objects.filter(name__icontains=query).order_by().annotate(
                log_id=Cast("pk", CharField()),
            ).values("log_id")
            queryset = queryset.filter(
                Q(action__icontains=query) | Q(target_type__icontains=query) | Q(target_id=query)
                | Q(user__username__icontains=query)
                | (Q(action="course.create", target_type="course") & (
                    Q(detail__name__icontains=query) | Q(detail__code__icontains=query)
                    | (Q(detail__name__isnull=True) & Q(target_id__in=matching_ids))
                ))
            )
        action = self.request.GET.get("action", "").strip()
        if action:
            queryset = queryset.filter(action=action)
        date_from = self.request.GET.get("date_from", "").strip()
        date_to = self.request.GET.get("date_to", "").strip()
        if date_from:
            queryset = queryset.filter(created_at__date__gte=date_from)
        if date_to:
            queryset = queryset.filter(created_at__date__lte=date_to)
        page = Paginator(queryset, 20).get_page(self.request.GET.get("page"))
        rows = list(page.object_list)
        attach_course_details(rows)
        for row in rows:
            row.actor_name = get_display_name(row.user) if row.user else "系统/未知"
            row.actor_username = row.user.get_username() if row.user else ""
            row.action_label = ACTION_LABELS.get(row.action, row.action)
        context.update({
            "log_page": page,
            "log_rows": rows,
            "search_query": query,
            "action_filter": action,
            "date_from": date_from,
            "date_to": date_to,
            "action_options": sorted(ACTION_LABELS.items()),
            "generated_at": timezone.localtime(timezone.now()).strftime("%Y-%m-%d %H:%M"),
        })
        return context
