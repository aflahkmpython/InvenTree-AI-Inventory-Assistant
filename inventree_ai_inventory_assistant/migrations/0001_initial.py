from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name="InventoryAnalysisRun", fields=[
        ("id", models.BigAutoField(primary_key=True, serialize=False)),
        ("status", models.CharField(max_length=16, default="pending", choices=[("pending", "Pending"), ("running", "Running"), ("completed", "Completed"), ("failed", "Failed")])),
        ("created_at", models.DateTimeField(auto_now_add=True)),
        ("started_at", models.DateTimeField(null=True, blank=True)),
        ("completed_at", models.DateTimeField(null=True, blank=True)),
        ("configuration", models.JSONField(default=dict)),
        ("error_message", models.TextField(blank=True, default="")),
        ("created_by", models.ForeignKey(to=settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT)),
    ])]
