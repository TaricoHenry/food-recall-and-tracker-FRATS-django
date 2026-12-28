from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone


def render_pdf(report, user):
    from weasyprint import HTML
    from weasyprint.text.fonts import FontConfiguration

    html = render_to_string("recalls/report_pdf.html", {
        "report": report, "content": report.content, "contacts": user.can("customers.contact"), "exported_by": user,
        "exported_at": timezone.now()})
    return HTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf(font_config=FontConfiguration())
