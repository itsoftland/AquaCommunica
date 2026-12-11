from django.urls import path
from .views.apk import auth
from .views.apk.customer import user
from .views.apk.customer import device as customer_device
from .views.apk.customer import tank as customer_tank
from .views.apk.production import device


urlpatterns = [
    # APK login
    path('login/', auth.ApkLoginView.as_view(), name="apk-login"),
    path('login/verify-otp/', auth.ApkLoginOtpVerifyView.as_view(), name="apk-login-verify-otp"),
    path('logout/', auth.ApkLogoutView.as_view(), name="apk-logout"),
    path(
        'create-parent-user/',
        user.CreateParentUserView.as_view(),
        name="apk-create-parent-user",
    ),
    path(
        'dashboard/',
        user.ApkDashboardView.as_view(),
        name="apk-dashboard",
    ),
    path(
        'create-tank/',
        customer_tank.ApkCreateTankView.as_view(),
        name="apk-create-tank",
    ),
    path(
        'tank-device-config/<int:pk>/',
        customer_tank.ApkTankDeviceConfigView.as_view(),
        name="apk-tank-device-config",
    ),
    path(
        'tank-device-config/<int:pk>/update/',
        customer_tank.ApkTankDeviceConfigView.as_view(),
        name="apk-update-tank-device-config",
    ),
    path(
        'check-device-serial/',
        customer_device.CheckDeviceSerialView.as_view(),
        name="apk-check-device-serial",
    ),
    path(
        'device-config-details/',
        customer_device.DeviceConfigDetailsView.as_view(),
        name="apk-device-config",
    ),

    # device
    path('register-device/', device.RegisterDeviceView.as_view(), name='register_device'),
]
