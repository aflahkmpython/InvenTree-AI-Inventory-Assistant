# Contributing

See [development](docs/development.md) for how to run the tests.

- Add a test for each change in behaviour, and run the full test suite against InvenTree 1.7.7.
- Include a migration with any change to the models.
- Keep access to InvenTree data read-only, and within `inventory_service.py`.
- Describe changes which affect users in `CHANGELOG.md`.
