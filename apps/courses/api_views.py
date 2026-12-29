"""Course endpoints (FR03, 05 §2)."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from rest_framework.views import APIView

from apps.accounts.permissions import IsTeacherRole
from config.api import BusinessError, ErrorCode, NotFoundError, StandardPagination, success_response

from .serializers import CourseCreateSerializer, MemberCreateSerializer
from .services import (
    add_member,
    create_course,
    ensure_course_access,
    ensure_course_teacher,
    get_course_or_404,
    list_courses_for,
    list_members,
    remove_member,
    serialize_course,
    serialize_member,
)

User = get_user_model()


class CourseCollectionView(APIView):
    def get(self, request):
        queryset = list_courses_for(request.user).select_related("teacher", "teacher__profile").order_by("-created_at")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response([serialize_course(course) for course in page])

    def post(self, request):
        # FR03: the teacher who creates the course becomes its owner (05 §2).
        if not IsTeacherRole().has_permission(request, self):
            raise BusinessError("仅教师可以创建课程", ErrorCode.NO_PERMISSION, 403)
        serializer = CourseCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        course = create_course(actor=request.user, **serializer.validated_data)
        return success_response(serialize_course(course), 201, request)


class CourseDetailView(APIView):
    def get(self, request, course_id: int):
        course = get_course_or_404(course_id)
        ensure_course_access(request.user, course)
        return success_response(serialize_course(course), request=request)


class CourseMemberCollectionView(APIView):
    def get(self, request, course_id: int):
        course = get_course_or_404(course_id)
        ensure_course_teacher(request.user, course)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(list_members(course), request, view=self)
        return paginator.get_paginated_response([serialize_member(member) for member in page])

    def post(self, request, course_id: int):
        course = get_course_or_404(course_id)
        ensure_course_teacher(request.user, course)
        serializer = MemberCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            if data.get("user_id") is not None:
                user = User.objects.get(pk=data["user_id"])
            else:
                user = User.objects.get(username=data["username"])
        except User.DoesNotExist as exc:
            raise NotFoundError("待添加的账号不存在") from exc
        member = add_member(
            actor=request.user,
            course=course,
            user=user,
            member_role=serializer.validated_data["member_role"],
        )
        return success_response(serialize_member(member), 201, request)


class CourseMemberDetailView(APIView):
    def delete(self, request, course_id: int, user_id: int):
        course = get_course_or_404(course_id)
        member = remove_member(actor=request.user, course=course, user_id=user_id)
        return success_response({"user_id": user_id, "status": member.status}, request=request)
