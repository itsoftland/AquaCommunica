from django.shortcuts import render


def login_page(request):
    return render(request, "Authentication/login.html")

def dashboard(request):
    return render(request, "Dashboard/dashboard.html")

def audit_log_page(request):
    return render(request, "AuditLog/audit_log.html")

def error_log_page(request):
    return render(request, "ErrorLog/error_logs.html")

def customer_page(request):
    return render(request, "Users/customer.html")

def dealer_Page(request):
    return render(request, "Users/dealer.html")

def user_page(request):
    return render(request, "Users/users.html")


def device_page(request):
    return render(request, "Devices/devices.html")


def tank_page(request):
    return render(request, "Tanks/tanks.html")
