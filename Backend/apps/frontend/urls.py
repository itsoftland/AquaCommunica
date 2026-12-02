from django.urls import path
from . import views as vw

urlpatterns = [
    path('login/', vw.login_page, name="login_page"),
    path('dashboard/', vw.dashboard, name="dashboard"),
    path('audit-logs/', vw.audit_log_page, name="audit_log_page"),
    path('error-logs/', vw.error_log_page, name="error_log_page"),
    path('customers/', vw.customer_page, name="customer_page"),
    path('dealers/', vw.dealer_Page, name="dealer_page"),
    path('devices/', vw.device_page, name="device_page"),
    path('users/', vw.user_page, name="user_page"),
    path('tanks/', vw.tank_page, name="tank_page"),
]