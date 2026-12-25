from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("assignments", "0002_assignment_attachment_assignment_attachment_name_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="assignment",
            name="exact_match_treatment",
            field=models.CharField(
                blank=True,
                choices=[("zero", "作业记零分"), ("resubmit", "要求重新提交")],
                default="",
                max_length=12,
                verbose_name="全文相同自动处理",
            ),
        ),
    ]
