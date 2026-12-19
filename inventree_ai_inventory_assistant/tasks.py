"""Background tasks. These are called by name, from the InvenTree background worker."""


def run_inventory_analysis(run_id):
    from .analysis import execute_run

    execute_run(run_id)


def run_scheduled_analysis():
    """Called every day, whether or not scheduled runs are enabled."""
    from plugin.registry import registry

    from .analysis import PLUGIN_SLUG, start_scheduled_run

    if plugin := registry.get_plugin(PLUGIN_SLUG):
        start_scheduled_run(plugin)
