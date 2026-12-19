"""Background tasks. These are called by name, from the InvenTree background worker."""


def run_inventory_analysis(run_id):
    from .analysis import execute_run

    execute_run(run_id)
