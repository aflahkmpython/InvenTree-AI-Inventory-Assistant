from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventree_ai_inventory_assistant", "0003_reorder_recommendations"),
    ]

    operations = [
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="needs_building",
            field=models.BooleanField(null=True),
        ),
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="recommended_action",
            field=models.CharField(
                choices=[("purchase", "Purchase"), ("build", "Build")], max_length=16, null=True
            ),
        ),
    ]
