from zipfile import ZipFile

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.generic import TemplateView

from apps.audit.models import OperationLog
from apps.audit.services import log_operation
from apps.audit.views import ACTION_LABELS, attach_course_details
from apps.courses.models import Course, CourseStatus, SemesterSetting
from apps.courses.semesters import current_semester, is_valid_semester, semester_order
from apps.submissions.models import SubmissionVersion
from config.api import BusinessError

from .models import UserRole
from .services import create_user_account, ensure_profile, get_display_name, get_role, is_admin

User = get_user_model()


class AdminPage(LoginRequiredMixin, TemplateView):
    login_url = "/login/"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not is_admin(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


def dashboard_context():
    users = User.objects.filter(is_superuser=False)
    courses = Course.objects.all()
    term = current_semester()
    logs = OperationLog.objects.select_related("user__profile").order_by("-created_at", "-pk")[:7]
    attach_course_details(logs)
    for entry in logs:
        entry.actor = get_display_name(entry.user) if entry.user else "系统"
        entry.label = ACTION_LABELS.get(entry.action, entry.action)
    terms = courses.order_by().values_list("semester", flat=True).distinct()
    matching = [s for s in terms if semester_order(s) == semester_order(term)]
    return dict(
        term=term, logs=logs,
        students=users.filter(Q(profile__role="student") | Q(profile__isnull=True)).count(),
        teachers=users.filter(profile__role="teacher").count(),
        courses=courses.filter(status="active", semester__in=matching).count(),
        deleted=courses.filter(status="deleted").count(),
        submissions=SubmissionVersion.objects.filter(submitted_at__date=timezone.localdate()).count(),
        inactive=User.objects.filter(is_active=False).count(),
    )


class SemesterManagement(AdminPage):
    template_name = "accounts/semester.html"

    def get_context_data(self, **kwargs):
        setting = SemesterSetting.objects.filter(pk=1).first()
        return dict(term=current_semester(), auto=current_semester(timezone.localdate()),
                    manual=setting and setting.semester)

    @transaction.atomic
    def post(self, request):
        mode = request.POST.get("mode")
        term = request.POST.get("year", "") + request.POST.get("season", "")
        if mode == "auto":
            term = ""
        elif mode != "manual" or not is_valid_semester(term):
            messages.error(request, "请填写有效年份和学期。")
            return redirect("manage-semester")
        SemesterSetting.objects.update_or_create(pk=1, defaults={"semester": term})
        log_operation(request.user, action="semester.update", target_type="semester", target_id=1,
                      detail={"semester": term or "auto"})
        messages.success(request, f"当前学期已设为 {current_semester()}")
        return redirect("manage-semester")


class CourseManagement(AdminPage):
    template_name = "accounts/manage_courses.html"

    def get_context_data(self, **kwargs):
        params = self.request.GET
        status = params.get("status", "active")
        if status not in CourseStatus.values:
            status = "active"
        query = params.get("q", "").strip()[:120]
        term = params.get("term", "")
        terms = set(Course.objects.order_by().values_list("semester", flat=True).distinct())
        terms.add(current_semester())
        courses = Course.objects.filter(status=status).select_related("teacher__profile")
        if term:
            courses = courses.filter(semester__in=[t for t in terms if t == term or (
                semester_order(term) is not None and semester_order(t) == semester_order(term))])
        if query:
            courses = courses.filter(Q(name__icontains=query) | Q(code__icontains=query)
                                     | Q(teacher__username__icontains=query)
                                     | Q(teacher__profile__display_name__icontains=query))
        courses = courses.annotate(
            students=Count("members", filter=Q(members__status="active", members__member_role="student")),
        ).order_by("-created_at", "-pk")
        page = Paginator(courses, 20).get_page(params.get("page"))
        for course in page:
            course.owner = get_display_name(course.teacher)
        members = None
        selected = None
        if params.get("members", "").isdigit():
            selected = get_object_or_404(courses, pk=params["members"])
            people = selected.members.filter(status="active").select_related("user__profile").order_by("user__username")
            members = Paginator(people, 20).get_page(params.get("mp"))
        keep = params.copy()
        for key in ("page", "members", "mp"):
            keep.pop(key, None)
        return dict(page=page, status=status, terms=sorted(terms, key=lambda t: semester_order(t) or 0, reverse=True),
                    term=term, q=query, keep=keep.urlencode(), selected=selected, members=members)

    def post(self, request):
        transitions = {"restore": ("deleted", "active"), "archive": ("active", "archived"),
                       "reopen": ("archived", "active")}
        action = request.POST.get("action")
        if action not in transitions or not request.POST.get("course", "").isdigit():
            raise PermissionDenied
        before, after = transitions[action]
        try:
            with transaction.atomic():
                course = get_object_or_404(Course.objects.select_for_update(), pk=request.POST["course"], status=before)
                course.status = after
                course.save(update_fields=["status"])
                log_operation(request.user, action="course." + action, target_type="course",
                              target_id=course.pk, detail={"name": course.name, "semester": course.semester})
        except IntegrityError:
            messages.error(request, "该学期已有相同课程号，无法恢复。原记录已保留。")
        else:
            messages.success(request, f"{course.name} · {course.semester} 已{ACTION_LABELS['course.' + action].removesuffix('课程')}")
        return redirect(request.get_full_path())


class AccountForm(forms.Form):
    display_name = forms.CharField(label="姓名", max_length=60)
    college = forms.CharField(label="学院", max_length=100, required=False)
    email = forms.EmailField(label="邮箱", required=False, max_length=254)
    password = forms.CharField(label="重置密码（留空则不修改）", min_length=8, max_length=128, required=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))


class AccountEdit(AdminPage):
    template_name = "accounts/admin_form.html"

    def get_context_data(self, **kwargs):
        account = get_object_or_404(User, pk=self.kwargs["pk"], is_staff=False, is_superuser=False)
        if is_admin(account):
            raise PermissionDenied
        profile = getattr(account, "profile", None)
        form = AccountForm(self.request.POST if self.request.method == "POST" else None, initial={
            "display_name": get_display_name(account), "college": profile.college if profile else "",
            "email": account.email,
        })
        return dict(form=form, account=account)

    @transaction.atomic
    def post(self, request, pk):
        context = self.get_context_data()
        form, account = context["form"], context["account"]
        if not form.is_valid():
            return self.render_to_response(context)
        data = form.cleaned_data
        profile = ensure_profile(account)
        profile.display_name, profile.college = data["display_name"], data["college"]
        profile.save(update_fields=["display_name", "college", "updated_at"])
        account.email = data["email"]
        fields = ["email"]
        if data["password"]:
            account.set_password(data["password"])
            fields.append("password")
            log_operation(request.user, action="user.reset_password", target_type="auth_user", target_id=pk)
        account.save(update_fields=fields)
        log_operation(request.user, action="user.profile", target_type="auth_user", target_id=pk)
        messages.success(request, "账号信息已更新")
        return redirect("admin-accounts")


HEADERS = ("账号", "姓名", "身份", "学院")


class ImportForm(forms.Form):
    file = forms.FileField(label="Excel 名单", widget=forms.FileInput(attrs={"accept": ".xlsx"}))
    password = forms.CharField(label="统一初始密码（至少 8 位）", min_length=8, max_length=128,
                               widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_file(self):
        from openpyxl import load_workbook

        upload = self.cleaned_data["file"]
        if upload.size > 2_000_000 or not upload.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("请选择 2 MB 以内的 .xlsx 文件。")
        try:
            with ZipFile(upload) as archive:
                if sum(item.file_size for item in archive.infolist()) > 12_000_000:
                    raise forms.ValidationError("工作簿过大，请使用导入模板。")
            book = load_workbook(upload, read_only=True, keep_links=False)
            try:
                sheet = book.worksheets[0]
                if (sheet.max_row or 0) > 501:
                    raise forms.ValidationError("每批最多 500 个账号。")
                sheet.reset_dimensions()
                rows = list(sheet.iter_rows(max_row=502, max_col=4, values_only=True))
            finally:
                book.close()
        except forms.ValidationError:
            raise
        except Exception as exc:
            raise forms.ValidationError("无法读取工作簿，请重新下载模板。") from exc
        if not rows or rows[0] != HEADERS:
            raise forms.ValidationError("表头不匹配，请使用下载的模板。")
        roles = {"学生": "student", "教师": "teacher", "助教": "assistant"}
        items = {}
        for n, row in enumerate(rows[1:], 2):
            if all(value is None for value in row):
                continue
            username, name, role, college = [str(v).strip() if v is not None else "" for v in row]
            username = User.normalize_username(username)
            if n > 501:
                raise forms.ValidationError("每批最多 500 个账号。")
            if not name or len(name) > 60 or role not in roles or len(college) > 100:
                raise forms.ValidationError(f"第 {n} 行姓名、身份或学院不正确。")
            if username in items:
                raise forms.ValidationError(f"第 {n} 行账号重复。")
            try:
                User._meta.get_field("username").clean(username, None)
            except forms.ValidationError as exc:
                raise forms.ValidationError(f"第 {n} 行账号格式不正确。") from exc
            items[username] = (name, roles[role], college)
        if not items:
            raise forms.ValidationError("名单中没有账号。")
        existing = User.objects.filter(username__in=items).values_list("username", flat=True).first()
        if existing:
            raise forms.ValidationError(f"账号 {existing} 已存在，本次未导入。")
        return items


class AccountImport(AdminPage):
    template_name = "accounts/admin_form.html"

    def get(self, request):
        if "template" in request.GET:
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill

            book = Workbook()
            sheet = book.active
            sheet.title = "账号名单"
            sheet.append(HEADERS)
            for cell in sheet[1]:
                sheet.column_dimensions[cell.column_letter].width = 25
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="36549D")
            sheet.column_dimensions["A"].number_format = "@"
            response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            response["Content-Disposition"] = 'attachment; filename="accounts.xlsx"'
            book.save(response)
            return response
        return self.render_to_response({"form": ImportForm()})

    def post(self, request):
        form = ImportForm(request.POST, request.FILES)
        if form.is_valid():
            items = form.cleaned_data["file"]
            try:
                with transaction.atomic():
                    for username, (name, role, college) in items.items():
                        user = create_user_account(actor=request.user, username=username, display_name=name,
                                                   password=form.cleaned_data["password"], role=role)
                        if college:
                            user.profile.college = college
                            user.profile.save(update_fields=["college"])
                    log_operation(request.user, action="user.import", target_type="auth_user", target_id="batch",
                                  detail={"count": len(items)})
            except (IntegrityError, BusinessError):
                form.add_error("file", "账号冲突，本次未导入。")
            else:
                messages.success(request, f"已导入 {len(items)} 个账号")
                return redirect("admin-accounts")
        return self.render_to_response({"form": form})
