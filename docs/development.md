# Development

The forecasting and supplier choice tests only need Python 3.11 or later:

```sh
python -m unittest inventree_ai_inventory_assistant.tests.test_forecasting inventree_ai_inventory_assistant.tests.test_suppliers
```

The other tests need an InvenTree 1.7.7 development environment, with this plugin installed (`pip install -e .`). InvenTree only loads plugins if its main database has been migrated, so do that first. The tests themselves use a separate database.

```sh
export INVENTREE_PLUGINS_ENABLED=True
export INVENTREE_PLUGIN_TESTING=True
export INVENTREE_PLUGIN_TESTING_SETUP=True

invoke migrate
cd src/backend/InvenTree
python manage.py test inventree_ai_inventory_assistant.tests
```

## Migrations

`manage.py makemigrations` does not load plugins. Run it from `python manage.py shell` instead, with the variables above:

```python
from django.core.management import call_command
call_command("makemigrations", "inventree_ai_inventory_assistant")
```
