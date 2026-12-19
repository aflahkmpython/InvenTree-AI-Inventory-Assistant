from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventree_ai_inventory_assistant", "0005_incoming_build_quantity"),
    ]

    operations = [
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="suggested_supplier_id",
            field=models.PositiveBigIntegerField(null=True),
        ),
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="suggested_supplier_name",
            field=models.CharField(max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="suggested_supplier_part_sku",
            field=models.CharField(max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="price_source",
            field=models.CharField(
                choices=[
                    ("price_break", "Price break"),
                    ("last_purchase", "Last purchase"),
                    ("default_supplier", "Default supplier"),
                ],
                max_length=16,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="unit_price",
            field=models.DecimalField(decimal_places=6, max_digits=25, null=True),
        ),
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="total_price",
            field=models.DecimalField(decimal_places=6, max_digits=25, null=True),
        ),
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="currency",
            field=models.CharField(max_length=3, null=True),
        ),
        migrations.AddField(
            model_name="inventoryanalysisresult",
            name="currency_conversion_failed",
            field=models.BooleanField(null=True),
        ),
    ]
