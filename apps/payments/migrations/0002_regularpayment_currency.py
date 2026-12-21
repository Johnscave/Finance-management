
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('payments', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='regularpayment',
            name='currency',
            field=models.CharField(default='INR', max_length=3),
        ),
    ]
