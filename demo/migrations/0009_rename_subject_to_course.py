from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):

    dependencies = [
        ('demo', '0008_subject_examsession_dailysession'),
    ]

    operations = [
        migrations.RenameModel(
            old_name='Subject',
            new_name='Course',
        ),
        migrations.RenameField(
            model_name='DailySession',
            old_name='subject',
            new_name='course',
        ),
        migrations.RenameField(
            model_name='ExamSession',
            old_name='subject',
            new_name='course',
        ),
        migrations.AlterField(
            model_name='Course',
            name='department',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='courses', to='demo.department'),
        ),
        migrations.AlterField(
            model_name='Course',
            name='level',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='courses', to='demo.level'),
        ),
    ]
