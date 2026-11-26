"""
URL configuration for woodshop project.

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
from django.urls import path , include
from django.conf import settings #added this command.
from django.conf.urls.static import static #added this command.

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('mainapp.urls')),
    path('', include('userauths.urls')),
    path('', include('myblog.urls')),
    path('', include('payments.urls')),
    path('', include('notifications.urls')),
    path('', include('delivery.urls')),
    path('paypal-ipn/', include('paypal.standard.ipn.urls')),
]

if settings.DEBUG:
  urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT) #important when a user is uploading a picture.
  urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)  # important in loading stati files
