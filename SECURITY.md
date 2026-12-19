# Security

Please report vulnerabilities privately to the maintainers, rather than in a public issue.

- Analysis runs and their results require permission to view parts and stock. This is checked for every request, and again when a run is executed.
- Users can only access their own runs. Staff can access the runs of all users, but also need permission to view parts and stock.
- OAuth2 tokens require the general read scope for `status/` and `config/`, and the part and stock view scopes for analysis runs.
- Unexpected errors are recorded in the InvenTree error log. Only a generic message is returned by the API.
- The plugin makes no external requests, and does not modify parts, stock or orders.
