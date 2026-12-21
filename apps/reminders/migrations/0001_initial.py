
import django.core.validators
import django.db.models.deletion
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Reminder',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=100)),
                ('amount', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True, validators=[django.core.validators.MinValueValidator(Decimal('0.01'))])),
                ('due_date', models.DateField()),
                ('due_time', models.TimeField(blank=True, help_text='Optional. Defaults to 09:00.', null=True)),
                ('lead_hours', models.PositiveSmallIntegerField(choices=[(48, '2 days before'), (24, '1 day before'), (12, '12 hours before'), (6, '6 hours before'), (3, '3 hours before')], default=24)),
                ('is_done', models.BooleanField(default=False)),
                ('alerted_at', models.DateTimeField(blank=True, editable=False, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('finance_profile', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='reminders', to='accounts.financeprofile')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='reminders', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['is_done', 'due_date', 'id'],
                'indexes': [models.Index(fields=['user', 'is_done', 'due_date'], name='reminders_r_user_id_9755da_idx'), models.Index(fields=['finance_profile', 'is_done', 'due_date'], name='reminders_r_finance_1ea54a_idx')],
            },
        ),
    ]
