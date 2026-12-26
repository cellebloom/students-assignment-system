"""Authentication endpoints (05 §2, §4.1)."""
from __future__ import annotations

from django.contrib.auth import authenticate, login, logout
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from config.api import BusinessError, ErrorCode, success_response

from .serializers import LoginSerializer
from .services import get_display_name, get_role


def build_redirect_url(role: str) -> str:
    """Landing page after login: role-aware teaching and learning overview."""
    return "/home/"


@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        username = serializer.validated_data["username"]
        password = serializer.validated_data["password"]

        user = authenticate(request, username=username, password=password)
        if user is None:
            # ModelBackend treats inactive accounts as invalid credentials, so
            # detect the disabled case here to honour FR01's exception flow.
            from django.contrib.auth import get_user_model
            from django.contrib.auth.hashers import check_password

            candidate = get_user_model().objects.filter(username=username).first()
            if candidate is not None and not candidate.is_active and candidate.check_password(password):
                raise BusinessError("账号已停用，请联系管理员", ErrorCode.ACCOUNT_DISABLED, 403)
            raise BusinessError("账号或密码不正确", ErrorCode.INVALID_CREDENTIALS, 401)
        if not user.is_active:
            raise BusinessError("账号已停用，请联系管理员", ErrorCode.ACCOUNT_DISABLED, 403)

        login(request, user)
        request.session.cycle_key()  # rotate the session identifier (ARCH §8)
        role = get_role(user)
        return success_response(
            {
                "user_id": user.pk,
                "display_name": get_display_name(user),
                "role": role,
                "redirect_url": build_redirect_url(role),
            },
            request=request,
        )


class LogoutView(APIView):
    def post(self, request):
        logout(request)
        return success_response({"logged_out": True}, request=request)


class MeView(APIView):
    def get(self, request):
        user = request.user
        return success_response(
            {
                "user_id": user.pk,
                "username": user.get_username(),
                "display_name": get_display_name(user),
                "role": get_role(user),
            },
            request=request,
        )
