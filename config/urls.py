"""Rotas raiz: autenticação, administração e o app Argus."""

from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

admin.site.site_header = "Argus Inspect — Administração"
admin.site.site_title = "Argus Inspect"
admin.site.index_title = "Tabelas de apoio e usuários"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("entrar/", auth_views.LoginView.as_view(template_name="argus/login.html"), name="login"),
    path("sair/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "senha/",
        auth_views.PasswordChangeView.as_view(template_name="argus/form.html", success_url="/"),
        name="password_change",
    ),
    path("", include("argus.urls")),
]
