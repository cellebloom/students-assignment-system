from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0004_uppercase_course_codes"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="course",
            name="join_policy",
            field=models.CharField(
                "学生加入方式", choices=[("approval", "教师审批"), ("direct", "直接加入")],
                default="approval", max_length=12,
            ),
        ),
        migrations.CreateModel(
            name="CourseJoinRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("status", models.CharField(
                    "申请状态", choices=[("pending", "待教师审批"), ("approved", "已通过"), ("rejected", "未通过")],
                    default="pending", max_length=12,
                )),
                ("created_at", models.DateTimeField("申请时间", auto_now_add=True)),
                ("course", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="join_requests",
                    to="courses.course", verbose_name="课程",
                )),
                ("student", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL, verbose_name="学生",
                )),
            ],
            options={
                "db_table": "course_join_request",
                "verbose_name": "加入课程申请",
                "verbose_name_plural": "加入课程申请",
                "constraints": [models.UniqueConstraint(fields=("course", "student"), name="uk_course_join_request")],
            },
        ),
    ]
