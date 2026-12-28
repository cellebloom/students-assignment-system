from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment, AssignmentRecipient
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

    def test_student_dashboard_lists_pending_work_and_hides_member_copy(self):
        Submission.objects.create(assignment=self.published, student=self.other, latest_version_no=1, status="submitted")
        self.client.force_login(self.student)
        response = self.client.get("/home/")
        self.assertEqual(response.context["pending_count"], 1)
        self.assertContains(response, "已发布题目")
        self.assertContains(response, "<h3>我的课程</h3>", html=True)
        self.assertNotContains(response, "查看课程与成员")
        Submission.objects.create(assignment=self.published, student=self.student, latest_version_no=1, status="submitted")
        response = self.client.get("/home/")
        self.assertEqual(response.context["pending_count"], 0)
        self.assertContains(response, "最近提交记录")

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
        self.assertEqual(first["completion_rate"], 100)
        self.assertEqual(second["assignment"], second_assignment)
        self.assertEqual(second["received_count"], 0)
        self.assertEqual(second["required_count"], 1)
        self.assertContains(response, "已发布题目")
        self.assertContains(response, "第二份课程作业")
        self.assertContains(response, "查看提交名单")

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
        self.client.force_login(self.teacher)
        response = self.client.get("/home/")
        self.assertEqual(response.context["teacher_pending_grade_count"], 1)
        self.assertEqual(response.context["teacher_pending_appeal_count"], 1)
        self.assertEqual(response.context["teacher_pending_review_appeal_count"], 1)
        self.assertContains(response, "待批改（草稿成绩）")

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
