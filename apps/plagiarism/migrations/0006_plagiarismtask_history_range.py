from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("plagiarism", "0005_task_execution_ownership")]

    operations = [
        migrations.AddField(
            model_name="plagiarismtask",
            name="history_range",
            field=models.CharField(
                max_length=8,
                blank=True,
                default="",
                choices=[("recent", "近 3 个学年"), ("all", "全部历史")],
            ),
        ),
    ]
