from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment, AssignmentRecipient, LatePolicy
from apps.submissions.models import Submission

from .models import Course, CourseMember
from .semesters import current_semester


class DashboardTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("dashboard_teacher")
        UserProfile.objects.create(user=self.teacher, role="teacher", display_name="测试教师")
        self.student = User.objects.create_user("dashboard_student")
        self.other = User.objects.create_user("dashboard_other")
        self.course = Course.objects.create(code="DASH", name="可见课程", semester=current_semester(), teacher=self.teacher)
        CourseMember.objects.create(course=self.course, user=self.student)
        self.published = Assignment.objects.create(course=self.course, created_by=self.teacher, title="已发布题目",
            status="published", deadline=timezone.now() + timedelta(days=1))
        self.draft = Assignment.objects.create(course=self.course, created_by=self.teacher, title="秘密草稿题目",
            deadline=timezone.now() + timedelta(days=1))

    def test_teacher_course_priority_and_status_colors(self):
        self.client.force_login(self.teacher)
        empty = Course.objects.create(code="AAA", name="空课程", semester=current_semester(), teacher=self.teacher)
        due = Course.objects.create(code="ZZZ", name="待批改课程", semester=current_semester(), teacher=self.teacher)
        Assignment.objects.create(course=due, created_by=self.teacher, title="待批改题目",
                                  status="published", deadline=timezone.now() - timedelta(days=1))
        rows = self.client.get("/home/").context["teacher_course_summaries"]
        self.assertEqual([row["course"] for row in rows], [due, self.course, empty])
        page = self.client.get("/assignments/")
        self.assertContains(page, '<span class="status-pill blue">已发布</span>', html=True)
        self.assertContains(page, '<span class="status-pill amber">草稿</span>', html=True)
        self.assertContains(page, '<span class="status-pill amber">待批改</span>', html=True)

    def test_login_required(self):
        for url in ("/home/", "/assignments/"):
            self.assertRedirects(self.client.get(url), "/login/?next=" + url)

    def test_student_only_sees_published_course_work(self):
        self.client.force_login(self.student)
        for url in ("/home/", "/assignments/"):
            response = self.client.get(url)
            self.assertContains(response, "已发布题目")
            self.assertNotContains(response, "秘密草稿题目")
        self.client.force_login(self.other)
        for url in ("/home/", "/assignments/"):
            self.assertNotContains(self.client.get(url), "已发布题目")

    def test_teacher_sees_drafts_and_search_filters_titles(self):
        self.client.force_login(self.teacher)
        home = self.client.get("/home/")
        self.assertContains(home, "各课程作业提交概览")
        self.assertContains(home, "可见课程")
        response = self.client.get("/assignments/", {"q": "秘密"})
        self.assertContains(response, "秘密草稿题目")
        self.assertNotContains(response, "已发布题目")

    def test_teacher_course_links_prefer_current_semester_over_newer_offering(self):
        year = int(self.course.semester[:4])
        future_term = f"{year}秋" if self.course.semester.endswith("春") else f"{year + 1}春"
        future = Course.objects.create(
            code=self.course.code, name=self.course.name, semester=future_term, teacher=self.teacher,
        )
        self.client.force_login(self.teacher)
        home = self.client.get("/home/")
        matching = [
            row["course"] for row in home.context["teacher_course_summaries"]
            if row["course"].code == self.course.code
        ]
        self.assertEqual(matching, [self.course])
        self.assertEqual(self.client.get("/courses/").context["courses"], [self.course])
        current_course = self.client.get(f"/courses/{self.course.pk}/")
        self.assertContains(current_course, f"/courses/{future.pk}/")

    def test_teacher_dashboard_opens_course_members_directly(self):
        url = f"/courses/{self.course.pk}/?tab=members"
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get("/home/"), url)
        self.assertContains(self.client.get(url), 'class="tab-pane fade show active" id="tab-members"')
        self.client.force_login(self.student)
        self.assertNotContains(self.client.get(url), 'id="tab-members"')

    def test_student_dashboard_lists_pending_work_and_hides_member_copy(self):
        Submission.objects.create(assignment=self.published, student=self.other, latest_version_no=1, status="submitted")
        self.client.force_login(self.student)
        response = self.client.get("/home/")
        self.assertEqual(response.context["pending_count"], 1)
        self.assertContains(response, "已发布题目")
        self.assertNotContains(response, "学习入口")
        self.assertNotContains(response, "继续学习")
        self.assertContains(response, "近期截止")
        self.assertEqual(response.context["student_unsubmitted_count"], 1)
        self.assertEqual(response.context["student_resubmit_count"], 0)
        self.assertNotContains(response, "已提交待公布成绩")
        for status in ("pending", "resubmit", "graded", "todo"):
            self.assertContains(response, f"/assignments/?status={status}")
        self.assertNotContains(response, "查看课程与成员")
        Submission.objects.create(assignment=self.published, student=self.student, latest_version_no=1, status="submitted")
        response = self.client.get("/home/")
        self.assertEqual(response.context["pending_count"], 0)
        self.assertNotContains(response, "暂无待提交作业")
        self.assertContains(response, "当前没有待完成作业")
        self.assertContains(response, "最近提交记录")
        self.assertContains(response, "未来 7 天暂无待交作业")

    def test_student_home_and_todo_filter_use_open_deadlines(self):
        now = timezone.now()
        later = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="八天后截止", status="published",
            deadline=now + timedelta(days=8),
        )
        Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="已截止仍可迟交", status="published",
            deadline=now - timedelta(hours=1), late_policy=LatePolicy.ALLOW,
        )
        self.client.force_login(self.student)
        home = self.client.get("/home/")
        self.assertEqual(home.context["pending_count"], 2)
        self.assertEqual(home.context["student_pending_assignments"], [self.published, later])
        self.assertEqual(home.context["student_upcoming_assignments"], [self.published])
        self.assertNotContains(home, "已截止仍可迟交")
        todo = self.client.get("/assignments/", {"status": "todo"})
        self.assertEqual(todo.context["assignment_pending_count"], 2)
        self.assertCountEqual(list(todo.context["assignment_page"]), [self.published, later])

    def test_student_home_paginates_each_work_list_independently(self):
        self.client.force_login(self.student)
        def add_work(i):
            return Assignment.objects.create(
                course=self.course, created_by=self.teacher, title=f"练习{i}", status="published",
                deadline=self.published.deadline + timedelta(hours=i),
            )

        work = [self.published] + [add_work(i) for i in range(1, 5)]
        first = self.client.get("/home/")
        self.assertNotContains(first, "待完成作业分页")
        self.assertNotContains(first, "近期截止分页")
        work.extend(add_work(i) for i in range(5, 11))
        page = self.client.get("/home/", {"pending_page": 2})
        self.assertEqual(page.context["pending_count"], 11)
        self.assertEqual(page.context["student_pending_assignments"], work[5:10])
        self.assertEqual(page.context["student_upcoming_assignments"], work[:5])
        self.assertContains(page, "?upcoming_page=2&amp;pending_page=2#upcoming-work")
        last = self.client.get("/home/", {"pending_page": 2, "upcoming_page": 3})
        self.assertEqual(last.context["student_pending_assignments"], work[5:10])
        self.assertEqual(last.context["student_upcoming_assignments"], work[10:])
        self.assertContains(last, "?pending_page=1&amp;upcoming_page=3#pending-work")

    def test_teacher_submission_counts_are_separated_by_course(self):
        AssignmentRecipient.objects.create(assignment=self.published, student=self.student)
        Submission.objects.create(
            assignment=self.published,
            student=self.student,
            latest_version_no=1,
            status="submitted",
        )
        second_assignment = Assignment.objects.create(
            course=self.course,
            created_by=self.teacher,
            title="第二份课程作业",
            status="published",
            deadline=timezone.now() + timedelta(days=2),
        )
        AssignmentRecipient.objects.create(assignment=second_assignment, student=self.student)
        self.client.force_login(self.teacher)
        response = self.client.get("/home/")
        summaries = response.context["teacher_course_summaries"]
        self.assertEqual(len(summaries), 1)
        self.assertEqual(len(summaries[0]["assignments"]), 2)
        first, second = summaries[0]["assignments"]
        self.assertEqual(first["assignment"], self.published)
        self.assertEqual(first["received_count"], 1)
        self.assertEqual(first["required_count"], 1)
        self.assertEqual(second["assignment"], second_assignment)
        self.assertEqual(second["received_count"], 0)
        self.assertEqual(second["required_count"], 1)
        self.assertContains(response, "已发布题目")
        self.assertContains(response, "第二份课程作业")
        self.assertContains(response, "查看提交名单")
        self.assertNotContains(response, 'class="submission-progress"')

    def test_assignment_list_status_filter_for_teacher(self):
        self.client.force_login(self.teacher)
        response = self.client.get("/assignments/", {"status": "draft"})
        self.assertContains(response, "秘密草稿题目")
        self.assertNotContains(response, "已发布题目")
        response = self.client.get("/assignments/", {"status": "published"})
        self.assertContains(response, "已发布题目")
        self.assertNotContains(response, "秘密草稿题目")
        self.assertEqual(response.context["status_filter"], "published")

    def test_assignment_list_status_filter_for_student_hides_drafts_always(self):
        self.client.force_login(self.student)
        response = self.client.get("/assignments/", {"status": "draft"})
        self.assertEqual(response.context["status_filter"], "")
        self.assertNotContains(response, "秘密草稿题目")
        self.assertContains(response, "已发布题目")

    def test_assignment_list_shows_only_current_semester_newest_first(self):
        Assignment.objects.filter(pk=self.published.pk).update(deadline=timezone.now() - timedelta(days=1))
        newest = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="本学期新作业",
            status="published", deadline=timezone.now() + timedelta(days=7),
        )
        last_year = int(self.course.semester[:4]) - 1
        old_course = Course.objects.create(
            code=self.course.code, name=self.course.name, semester=f"{last_year}{self.course.semester[-1]}",
            teacher=self.teacher,
        )
        CourseMember.objects.create(course=old_course, user=self.student)
        old = Assignment.objects.create(
            course=old_course, created_by=self.teacher, title="往年作业",
            status="published", deadline=timezone.now() + timedelta(days=1),
        )
        for user in (self.teacher, self.student):
            self.client.force_login(user)
            response = self.client.get("/assignments/")
            items = list(response.context["assignment_page"].object_list)
            self.assertEqual(items[0], newest)
            self.assertIn(self.published, items)
            self.assertNotIn(old, items)
            self.assertEqual(self.client.get("/assignments/", {"q": old.title}).context["assignment_page"].paginator.count, 0)

    def test_assignment_list_distinguishes_open_late_submissions_and_hard_deadlines(self):
        deadline = timezone.now() - timedelta(days=1)
        late = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="仍可迟交",
            status="published", deadline=deadline, late_policy=LatePolicy.MARK_LATE,
        )
        overdue = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="停止提交",
            status="published", deadline=deadline, late_policy=LatePolicy.REJECT,
        )
        self.client.force_login(self.student)
        page = self.client.get("/assignments/")
        labels = {item.pk: (item.overview_key, item.overview_tone) for item in page.context["assignment_page"]}
        self.assertEqual(labels[self.published.pk], ("pending", "green"))
        self.assertEqual(labels[late.pk], ("late", "red"))
        self.assertEqual(labels[overdue.pk], ("overdue", "muted"))
        self.assertEqual(page.context["assignment_pending_count"], 1)
        filtered = self.client.get("/assignments/", {"status": "late"})
        self.assertEqual(list(filtered.context["assignment_page"]), [late])

    def test_invalid_status_filter_is_ignored(self):
        self.client.force_login(self.teacher)
        response = self.client.get("/assignments/", {"status": "bogus"})
        self.assertEqual(response.context["status_filter"], "")
        self.assertContains(response, "秘密草稿题目")

    def test_student_dashboard_grade_count_only_published_own(self):
        from apps.grading.models import Grade
        from apps.submissions.models import SubmissionVersion
        submission = Submission.objects.create(assignment=self.published, student=self.student, latest_version_no=1, status="submitted")
        version = SubmissionVersion.objects.create(submission=submission, version_no=1, original_name="a.txt",
                                                    file_path="a.txt", file_size=1, sha256="a" * 64, submitted_at=timezone.now())
        Grade.objects.create(version=version, graded_by=self.teacher, score=90, status="draft")
        self.client.force_login(self.student)
        response = self.client.get("/home/")
        self.assertEqual(response.context["student_published_grade_count"], 0)
        Grade.objects.filter(version=version).update(status="published", published_at=timezone.now())
        response = self.client.get("/home/")
        self.assertEqual(response.context["student_published_grade_count"], 1)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/home/").context["student_published_grade_count"], 0)

    def test_teacher_dashboard_pending_appeal_and_grade_counts(self):
        from apps.grading.models import Appeal, Grade
        from apps.plagiarism.models import ReviewAppeal, ReviewDecision, SimilarityResult, TaskItem, PlagiarismTask
        from apps.submissions.models import SubmissionVersion
        submission = Submission.objects.create(assignment=self.published, student=self.student, latest_version_no=1, status="submitted")
        version = SubmissionVersion.objects.create(submission=submission, version_no=1, original_name="a.txt",
                                                    file_path="a.txt", file_size=1, sha256="a" * 64, submitted_at=timezone.now())
        other_username = User.objects.create_user("dashboard_other_student")
        CourseMember.objects.create(course=self.course, user=other_username)
        other_sub = Submission.objects.create(assignment=self.published, student=other_username, latest_version_no=1, status="submitted")
        other_version = SubmissionVersion.objects.create(submission=other_sub, version_no=1, original_name="b.txt",
                                                          file_path="b.txt", file_size=1, sha256="b" * 64, submitted_at=timezone.now())
        grade = Grade.objects.create(version=version, graded_by=self.teacher, score=88, status="draft")
        Appeal.objects.create(grade=grade, reason="理由", original_score=88)
        task = PlagiarismTask.objects.create(assignment=self.published, created_by=self.teacher, status="completed")
        item = TaskItem.objects.create(task=task, version=version)
        other_item = TaskItem.objects.create(task=task, version=other_version)
        result = SimilarityResult.objects.create(task=task, left=item, right=other_item, score=0.95)
        decision = ReviewDecision.objects.create(result=result, version=version, reviewer=self.teacher,
                                                 status="confirmed", treatment="resubmit", reason="r")
        ReviewAppeal.objects.create(decision=decision, reason="申诉")
        Grade.objects.create(version=other_version, graded_by=self.teacher, score=82, status="draft")
        Assignment.objects.filter(pk=self.published.pk).update(deadline=timezone.now() - timedelta(days=1))
        self.client.force_login(self.teacher)
        response = self.client.get("/home/")
        self.assertEqual(response.context["teacher_pending_grade_count"], 1)
        self.assertEqual(response.context["teacher_pending_appeal_count"], 1)
        self.assertEqual(response.context["teacher_pending_review_appeal_count"], 1)
        self.assertNotContains(response, "成绩草稿")
        self.assertNotContains(response, "<h3>课程管理</h3>", html=True)
        self.assertNotContains(response, "<h3>作业管理</h3>", html=True)
        self.assertContains(response, "/home/tasks/pending-grades/")
        queue = self.client.get("/home/tasks/pending-grades/")
        self.assertEqual(list(queue.context["task_page"]), [self.published])
        self.assertContains(queue, f"/assignments/{self.published.pk}/?tab=submissions")
        pending_list = self.client.get("/assignments/", {"status": "pending-grades"})
        self.assertEqual(list(pending_list.context["assignment_page"]), [self.published])
        self.assertContains(pending_list, '<span class="status-pill amber">待批改</span>', html=True)
        self.assertContains(response, "个人主页")
        self.assertContains(response, "申诉处理")
        self.assertNotContains(response, "我的申诉")
        for kind, detail_url in (
            ("grade-appeals", f"/versions/{version.pk}/grade/"),
            ("review-appeals", f"/plagiarism-results/{result.pk}/review/"),
        ):
            with self.subTest(kind=kind):
                url = f"/home/tasks/{kind}/"
                self.assertContains(response, url)
                queue = self.client.get(url)
                self.assertContains(queue, self.published.title)
                self.assertContains(queue, detail_url)
                self.assertContains(queue, "/home/tasks/grade-appeals/")
                self.assertContains(queue, "/home/tasks/review-appeals/")
        self.assertEqual(self.client.get("/appeals/grade-appeals/").status_code, 403)
        Grade.objects.filter(pk=grade.pk).update(status=Grade.Status.PUBLISHED, published_at=timezone.now())
        self.assertEqual(self.client.get("/home/").context["teacher_pending_grade_count"], 1)
        self.assertEqual(list(self.client.get("/assignments/", {"status": "graded"}).context["assignment_page"]), [])
        Grade.objects.filter(version=other_version).update(status=Grade.Status.PUBLISHED, published_at=timezone.now())
        self.assertEqual(self.client.get("/home/").context["teacher_pending_grade_count"], 1)
        decision.status = "withdrawn"
        decision.save(update_fields=["status"])
        completed_home = self.client.get("/home/")
        self.assertEqual(completed_home.context["teacher_pending_grade_count"], 0)
        self.assertEqual(completed_home.context["teacher_course_summaries"][0]["assignments"], [])
        self.assertEqual(list(self.client.get("/home/tasks/pending-grades/").context["task_page"]), [])
        graded_list = self.client.get("/assignments/", {"status": "graded"})
        self.assertEqual(list(graded_list.context["assignment_page"]), [self.published])
        self.assertContains(graded_list, '<span class="status-pill muted">已批改</span>', html=True)
        SubmissionVersion.objects.create(
            submission=other_sub, version_no=2, original_name="updated.txt", file_path="updated.txt",
            file_size=1, sha256="c" * 64, submitted_at=timezone.now(),
        )
        Submission.objects.filter(pk=other_sub.pk).update(latest_version_no=2)
        reopened_home = self.client.get("/home/")
        self.assertEqual(reopened_home.context["teacher_pending_grade_count"], 1)
        reopened = reopened_home.context["teacher_course_summaries"][0]["assignments"]
        self.assertEqual([(row["assignment"].pk, row["assignment"].overview_status) for row in reopened],
                         [(self.published.pk, "待批改")])
        self.client.force_login(self.student)
        self.assertEqual(self.client.get("/home/tasks/pending-grades/").status_code, 403)
        self.assertEqual(self.client.get("/home/tasks/grade-appeals/").status_code, 403)
        Assignment.objects.filter(pk=self.published.pk).update(deadline=timezone.now() - timedelta(days=1))
        decision.status = "confirmed"
        decision.resubmit_deadline = timezone.now() + timedelta(days=2)
        decision.save(update_fields=["status", "resubmit_deadline"])
        student_home = self.client.get("/home/")
        self.assertEqual(student_home.context["student_unsubmitted_count"], 0)
        self.assertEqual(student_home.context["student_resubmit_count"], 1)
        self.assertEqual(student_home.context["student_published_grade_count"], 0)
        self.assertEqual(student_home.context["pending_count"], 1)
        for status, expected in (("pending", []), ("resubmit", [self.published]), ("graded", [])):
            page = self.client.get("/assignments/", {"status": status})
            self.assertEqual(list(page.context["assignment_page"]), expected)
        self.assertContains(student_home, "我的申诉")
        self.assertNotContains(student_home, "申诉处理")
        other_grade = Grade.objects.get(version=other_version)
        Appeal.objects.create(grade=other_grade, reason="另一位学生的理由", original_score=82)
        appeals = self.client.get("/appeals/")
        self.assertContains(appeals, "成绩申诉")
        self.assertContains(appeals, "查重申诉")
        record_key = next(row["record_key"] for row in appeals.context["appeal_rows"] if not row["is_review"])
        self.assertContains(self.client.get("/appeals/", {"record": record_key}), "理由")
        self.assertNotContains(self.client.get("/appeals/", {"record": record_key}), "另一位学生的理由")
        self.assertContains(self.client.get("/appeals/review-appeals/"), self.published.title)
        self.client.force_login(other_username)
        self.assertNotContains(self.client.get("/appeals/", {"record": record_key}), "理由")
        self.client.force_login(self.student)
        upcoming = student_home.context["student_upcoming_assignments"]
        self.assertEqual(upcoming, [self.published])
        self.assertEqual(upcoming[0].action_deadline, decision.resubmit_deadline)
        self.assertContains(student_home, "重交截止")
        self.assertEqual(list(self.client.get("/assignments/", {"status": "todo"}).context["assignment_page"]), [self.published])

    def test_dashboard_counts_do_not_leak_between_teachers(self):
        other_teacher = User.objects.create_user("dashboard_other_teacher")
        UserProfile.objects.create(user=other_teacher, role="teacher", display_name="另一教师")
        other_course = Course.objects.create(code="DASH2", name="别人的课", semester="2026", teacher=other_teacher)
        Assignment.objects.create(course=other_course, created_by=other_teacher, title="别人的作业",
                                  status="published", deadline=timezone.now() + timedelta(days=1))
        self.client.force_login(self.teacher)
        response = self.client.get("/home/")
        self.assertEqual(response.context["teacher_pending_grade_count"], 0)
        self.assertNotContains(response, "别人的作业")
