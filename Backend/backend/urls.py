"""
URL configuration for backend project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView

urlpatterns = [
    path('', RedirectView.as_view(pattern_name='login_page', permanent=False)),
    path('admin/', admin.site.urls),
    path('AQUACOMMUNICA/web/core/', include('apps.core.urls')),
    path('AQUACOMMUNICA/license-server/', include('apps.core.license_urls')),
    path('AQUACOMMUNICA/mqtt/', include('apps.mqtt.urls')),
    path('AQUACOMMUNICA/', include('apps.frontend.urls')),
    path('AQUACOMMUNICA/apk-1/', include('apps.production_apk.urls')),
]
