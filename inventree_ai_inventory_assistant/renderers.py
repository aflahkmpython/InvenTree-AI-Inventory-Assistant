import csv
import io

from InvenTree.helpers import escape_export_value
from rest_framework.renderers import BaseRenderer

from .reports import csv_rows


class ReportCSVRenderer(BaseRenderer):
    """Renders a purchasing report as CSV. Selected with '?format=csv'."""

    media_type = "text/csv"
    format = "csv"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        output = io.StringIO()
        # Names which look like a spreadsheet formula are escaped, as in InvenTree's own exports
        csv.writer(output).writerows(
            [escape_export_value(value) for value in row] for row in csv_rows(data)
        )
        return output.getvalue().encode(self.charset)
