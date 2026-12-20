# Development

The forecasting and supplier choice tests only need Python 3.11 or later:

```sh
python -m unittest inventree_ai_inventory_assistant.tests.test_forecasting inventree_ai_inventory_assistant.tests.test_suppliers
```

The other tests need an InvenTree development environment (1.7.0 or later), with this plugin installed (`pip install -e .`). InvenTree only loads plugins if its main database has been migrated, so do that first. The tests themselves use a separate database.

```sh
export INVENTREE_PLUGINS_ENABLED=True
export INVENTREE_PLUGIN_TESTING=True
export INVENTREE_PLUGIN_TESTING_SETUP=True

invoke migrate
cd src/backend/InvenTree
python manage.py test inventree_ai_inventory_assistant.tests
```

`test_oauth2.py` checks access with OAuth2 tokens and their scopes, with API tokens, and without authentication.

No test contacts a provider of the assistant. `test_assistant.py` replaces the provider with a list of replies, and `test_providers.py` checks the requests which would be sent.

## Web interface

The web interface is in `frontend/`, and is written in TypeScript with React and [Mantine](https://mantine.dev). It needs Node.js 22 or later:

```sh
cd frontend
npm ci
npm run lint
npm test
npm run build
```

`npm test` runs the tests of the web interface, with [Vitest](https://vitest.dev) and [React Testing Library](https://testing-library.com/docs/react-testing-library/intro). They are in `src/*.test.tsx`. InvenTree provides React, Mantine and the plugin context to the plugin at runtime: `src/test/setup.ts` provides the libraries, and `src/test/context.tsx` a plugin context whose API answers from fixtures. `npx vitest` runs them again on each change.

This writes to `inventree_ai_inventory_assistant/static/`, which is not stored in git but is included in the Python packages. Then run `invoke static` in the InvenTree environment, and reload the page.

Build the web interface before building the Python packages. `python .github/check_dist.py` checks that the packages in `dist/` include it. The release workflow does both.

`@inventreedb/ui` should have the version which is used by the oldest supported version of InvenTree.

## Migrations

`manage.py makemigrations` does not load plugins. Run it from `python manage.py shell` instead, with the variables above:

```python
from django.core.management import call_command
call_command("makemigrations", "inventree_ai_inventory_assistant")
```

## Continuous integration

GitHub Actions runs every test against PostgreSQL and each InvenTree version which is supported: `MIN_VERSION` in `plugin.py`, and the latest release of each minor version since then. `.github/inventree_versions.py` chooses them from the releases of InvenTree, so a new release is tested without a change here, and a weekly run tests it even if nothing changes in this repository.

To support an older version of InvenTree, lower `MIN_VERSION`: the tests then run against it too.

## Performance

`perf/` contains a script which generates a large inventory, and one which measures the analysis, the API and the assistant tools on it. Use a separate, empty database, never a production one:

```sh
createdb inventree_perf
export INVENTREE_DB_NAME=inventree_perf  # and the other variables above
invoke migrate
cd src/backend/InvenTree
python manage.py shell < /path/to/plugin/perf/generate_dataset.py
python manage.py shell < /path/to/plugin/perf/benchmark.py
```

By default it generates 5,000 parts and a year of stock usage (about 440,000 audit log entries), and a year of daily analysis runs (about 1.8 million results). `PERF_PARTS`, `PERF_DAYS` and `PERF_RUNS` change the size. The results of version 0.8.0 are in the [changelog](../CHANGELOG.md).
