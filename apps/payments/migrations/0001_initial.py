
import django.core.validators
import django.db.models.deletion
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('accounts', '0001_initial'),
        ('finance', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='RegularPayment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=80)),
                ('amount', models.DecimalField(decimal_places=2, max_digits=12, validators=[django.core.validators.MinValueValidator(Decimal('0.01'))])),
                ('frequency', models.CharField(choices=[('weekly', 'Weekly'), ('monthly', 'Monthly'), ('yearly', 'Yearly')], default='monthly', max_length=8)),
                ('next_due_date', models.DateField()),
                ('anchor_day', models.PositiveSmallIntegerField(default=1, editable=False)),
                ('reminder_lead_hours', models.PositiveSmallIntegerField(choices=[(48, '2 days before'), (24, '1 day before'), (12, '12 hours before'), (6, '6 hours before'), (3, '3 hours before')], default=24)),
                ('is_active', models.BooleanField(default=True)),
                ('last_paid_date', models.DateField(blank=True, editable=False, null=True)),
                ('last_alerted_due', models.DateField(blank=True, editable=False, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('category', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='regular_payments', to='finance.category')),
                ('finance_profile', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='regular_payments', to='accounts.financeprofile')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='regular_payments', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['next_due_date', 'name'],
                'indexes': [models.Index(fields=['finance_profile', 'is_active', 'next_due_date'], name='payments_re_finance_c586fd_idx'), models.Index(fields=['user', 'is_active', 'next_due_date'], name='payments_re_user_id_5c4806_idx')],
            },
        ),
    ]
