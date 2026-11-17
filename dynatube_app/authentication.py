from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from .session_backend import SessionStore
from django.utils.crypto import constant_time_compare
from django.core.exceptions import ValidationError
from .models import TokenSession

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
    """Session authentication with CSRF checks for every browser write."""
    def authenticate(self, request):
        # Protect login and guest writes as well as authenticated sessions.
        self.enforce_csrf(request)
        return super().authenticate(request)


def token_user(token):
    binding = token.get('session_id')
    if not binding:
        raise AuthenticationFailed('La sesión del token ya no es válida')
    try:
        grant = TokenSession.objects.filter(pk=binding, user_id=token.get('user_id')).first()
    except (ValueError, ValidationError):
        grant = None
    if not grant:
        raise AuthenticationFailed('La sesión fue cerrada o revocada')
    session = SessionStore(session_key=grant.session_id)
    data = session.load()
    user = User.objects.filter(pk=token.get('user_id'), is_active=True).first()
    if not user or str(data.get('_auth_user_id')) != str(user.pk) or not constant_time_compare(
        data.get('_auth_user_hash', ''), user.get_session_auth_hash()
    ):
        raise AuthenticationFailed('La sesión fue cerrada o revocada')
    return user


class SessionBoundJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        return token_user(validated_token)
