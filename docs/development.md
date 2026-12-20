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

No test contacts a provider of the assistant. `test_assistant.py` replaces the provider with a list of replies, and `test_providers.py` checks the requests which would be sent.

## Web interface

The web interface is in `frontend/`, and is written in TypeScript with React and [Mantine](https://mantine.dev). It needs Node.js 22 or later:

```sh
cd frontend
npm ci
npm run lint
npm run build
```

This writes to `inventree_ai_inventory_assistant/static/`, which is not stored in git but is included in the Python packages. Then run `invoke static` in the InvenTree environment, and reload the page.

Build the web interface before building the Python packages. `python .github/check_dist.py` checks that the packages in `dist/` include it. The release workflow does both.

`@inventreedb/ui` should have the version which is used by the oldest supported version of InvenTree.

## Migrations

`manage.py makemigrations` does not load plugins. Run it from `python manage.py shell` instead, with the variables above:

```python
from django.core.management import call_command
call_command("makemigrations", "inventree_ai_inventory_assistant")
```
