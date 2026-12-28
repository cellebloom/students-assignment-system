from django.core.validators import RegexValidator
from django.db import migrations, models
from django.db.models.functions import Upper


def normalize_course_codes(apps, schema_editor):
    course_model = apps.get_model("courses", "Course")
    courses = course_model.objects.using(schema_editor.connection.alias)
    seen = set()
    updates = []
    for course in courses.all().iterator():
        normalized = course.code.upper()
        key = (normalized, course.semester)
        if key in seen:
            raise RuntimeError(f"课程代码 {normalized} 在 {course.semester} 存在大小写冲突，请先处理重复课程。")
        seen.add(key)
        if course.code != normalized:
            course.code = normalized
            updates.append(course)
    courses.bulk_update(updates, ["code"])


class Migration(migrations.Migration):
    dependencies = [("courses", "0003_course_code_per_semester")]

    operations = [
        migrations.RunPython(normalize_course_codes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="course",
            name="code",
            field=models.CharField(
                max_length=30,
                validators=[RegexValidator(r"\A[A-Z0-9_-]{2,30}\Z", "课程代码须为 2—30 位大写字母、数字、短横线或下划线。")],
                verbose_name="课程代码",
            ),
        ),
        migrations.AddConstraint(
            model_name="course",
            constraint=models.CheckConstraint(check=models.Q(code=Upper("code")), name="ck_course_code_uppercase"),
        ),
    ]
