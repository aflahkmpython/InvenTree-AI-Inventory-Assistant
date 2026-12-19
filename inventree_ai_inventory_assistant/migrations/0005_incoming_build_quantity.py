from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventree_ai_inventory_assistant", "0004_recommended_action"),
    ]

    operations = [
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="incoming_build_quantity",
            field=models.DecimalField(decimal_places=6, max_digits=25, null=True),
        ),
    ]
