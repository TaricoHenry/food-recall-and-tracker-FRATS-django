from django.urls import path

from accounts import views as accounts
from catalog import views as catalog
from core import views as core
from orders import views as orders
from recalls import views as recalls
from reports import views as reports
from stock import views as stock

handler403 = "core.views.permission_denied"
handler404 = "core.views.not_found"
handler500 = "core.views.server_error"

urlpatterns = [
    path("", reports.dashboard, name="dashboard"),
    path("login/", accounts.Login.as_view(), name="login"),
    path("logout/", accounts.Logout.as_view(), name="logout"),
    path("password/", accounts.PasswordChange.as_view(), name="password_change"),
    path("users/", accounts.users, name="users"),
    path("users/new/", accounts.user_form, name="user_new"),
    path("users/<int:pk>/", accounts.user_detail, name="user_detail"),
    path("users/<int:pk>/edit/", accounts.user_form, name="user_edit"),
    path("users/<int:pk>/grant/", accounts.user_grant, name="user_grant"),
    path("users/<int:pk>/unlock/", accounts.user_unlock, name="user_unlock"),
    path("history/", core.history, name="history"),
    path("stock/", stock.stock, name="stock"),
    path("batches/", stock.batches, name="batches"),
    path("batches/<int:pk>/", stock.batch_detail, name="batch_detail"),
    path("batches/<int:pk>/dates/", stock.batch_dates, name="batch_dates"),
    path("batches/<int:pk>/transfer/", stock.transfer_new, name="transfer_new"),
    path("batches/<int:pk>/adjust/", stock.adjustment_new, name="adjustment_new"),
    path("batches/<int:pk>/withhold/", stock.withhold, name="withhold"),
    path("batches/<int:pk>/flag/", recalls.flag, name="flag"),
    path("batches/<int:pk>/trace/", recalls.trace, name="batch_trace"),
    path("batches/<int:pk>/notes/", recalls.note_add, name="note_add"),
    path("batches/<int:pk>/report/", recalls.report_generate, name="report_generate"),
    path("receipts/new/", stock.receipt_new, name="receipt_new"),
    path("receipts/unit/", stock.product_unit, name="product_unit"),
    path("receipts/<int:pk>/", stock.receipt_detail, name="receipt_detail"),
    path("transfers/", stock.transfers, name="transfers"),
    path("transfers/<int:pk>/", stock.transfer_detail, name="transfer_detail"),
    path("transfers/<int:pk>/receive/", stock.transfer_receive, name="transfer_receive"),
    path("transfers/<int:pk>/resolve/", stock.transfer_resolve, name="transfer_resolve"),
    path("adjustments/", stock.adjustments, name="adjustments"),
    path("adjustments/<int:pk>/", stock.adjustment_detail, name="adjustment_detail"),
    path("withheld/", stock.restrictions, name="restrictions"),
    path("withheld/<int:pk>/", stock.restriction_detail, name="restriction_detail"),
    path("withheld/<int:pk>/decide/", stock.restriction_decide, name="restriction_decide"),
    path("reconciliation/", stock.reconciliation, name="reconciliation"),
    path("orders/", orders.orders, name="orders"),
    path("orders/new/", orders.order_form, name="order_new"),
    path("orders/line/", orders.order_line_row, name="order_line_row"),
    path("orders/available/", orders.availability, name="availability"),
    path("orders/<int:pk>/", orders.order_detail, name="order_detail"),
    path("orders/<int:pk>/edit/", orders.order_form, name="order_edit"),
    path("orders/<int:pk>/confirm/", orders.order_confirm, name="order_confirm"),
    path("orders/<int:pk>/reallocate/", orders.order_reallocate, name="order_reallocate"),
    path("orders/<int:pk>/cancel/", orders.order_cancel, name="order_cancel"),
    path("orders/<int:pk>/delete/", orders.order_delete, name="order_delete"),
    path("orders/<int:pk>/trace/", orders.order_trace, name="order_trace"),
    path("orders/<int:pk>/dispatch/", orders.dispatch_new, name="dispatch_new"),
    path("orders/lines/<int:pk>/", orders.line_quantity, name="line_quantity"),
    path("dispatches/", orders.dispatches, name="dispatches"),
    path("dispatches/<int:pk>/", orders.dispatch_detail, name="dispatch_detail"),
    path("dispatches/lines/<int:pk>/return/", orders.return_new, name="return_new"),
    path("recalls/", recalls.recalls, name="recalls"),
    path("recalls/flag/", recalls.flag, name="flag_start"),
    path("recalls/<int:pk>/", recalls.recall_detail, name="recall_detail"),
    path("recalls/<int:pk>/decide/", recalls.recall_decide, name="recall_decide"),
    path("recalls/<int:pk>/reverse/", recalls.recall_reverse, name="recall_reverse"),
    path("recalls/<int:pk>/retry/", recalls.recall_retry, name="recall_retry"),
    path("notes/<int:pk>/delete/", recalls.note_archive, name="note_archive"),
    path("recall-reports/", recalls.recall_reports, name="recall_reports"),
    path("recall-reports/<int:pk>/", recalls.report_detail, name="report_detail"),
    path("recall-reports/<int:pk>/confirm/", recalls.report_confirm, name="report_confirm"),
    path("recall-reports/<int:pk>/pdf/", recalls.report_pdf, name="report_pdf"),
    path("recall-reports/<int:pk>/delete/", recalls.report_archive, name="report_archive"),
    path("archive/", recalls.archive, name="archive"),
    path("reports/", reports.reports, name="reports"),
    path("reports/saved/<int:pk>/", reports.saved_open, name="saved_open"),
    path("reports/saved/<int:pk>/edit/", reports.saved_form, name="saved_edit"),
    path("reports/saved/<int:pk>/delete/", reports.saved_delete, name="saved_delete"),
    path("reports/<slug:key>/", reports.report_table, name="report_table"),
    path("reports/<slug:key>/save/", reports.saved_form, name="saved_new"),
]

for kind in catalog.KINDS:
    extra = {"kind": kind}
    urlpatterns += [
        path(f"{kind}s/", catalog.record_list, extra, name=f"{kind}_list"),
        path(f"{kind}s/new/", catalog.record_form, extra, name=f"{kind}_new"),
        path(f"{kind}s/<int:pk>/", catalog.record_detail, extra, name=f"{kind}_detail"),
        path(f"{kind}s/<int:pk>/edit/", catalog.record_form, extra, name=f"{kind}_edit"),
        path(f"{kind}s/<int:pk>/delete/", catalog.record_delete, extra, name=f"{kind}_delete"),
    ]
