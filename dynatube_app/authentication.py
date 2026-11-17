from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q
from rest_framework.authentication import SessionAuthentication

User = get_user_model()


class EmailOrUsernameModelBackend(ModelBackend):
    """
    Backend de autenticación nativo de Django que permite iniciar sesión
    usando tanto el username como el correo electrónico (case-insensitive).
    """
    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get(User.USERNAME_FIELD)
        if not username or not password:
            return None

        user = (
            User.objects.filter(Q(username__iexact=username) | Q(email__iexact=username))
            .order_by('id')
            .first()
        )
        if user and user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None


class DjangoSessionAuthentication(SessionAuthentication):
    """
    Autenticación basada en el sistema nativo de sesiones de Django (django.contrib.sessions)
    para los endpoints REST, manteniendo compatibilidad sin bloqueo CSRF redundante en la SPA.
    """
    def enforce_csrf(self, request):
        return
