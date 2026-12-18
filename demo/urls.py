from django.urls import path
from . import views, views_dean, views_teacher, views_student, views_assistance_dean, views_profile
from .views_dean import dean_dashboard, manage_sessions, manage_exams
from .views_profile import profile_view, mark_notifications_read, view_notification, verify_email, resend_verification_code, student_id_card_view

urlpatterns = [
    path('', views.login_view, name='login'),
    path('profile/', profile_view, name='profile'),
    path('profile/verify/', verify_email, name='verify_email'),
    path('profile/verify/resend/', resend_verification_code, name='resend_verification_code'),
    path('profile/id-card/', student_id_card_view, name='student_id_card'),
    path('notifications/read/', mark_notifications_read, name='mark_notifications_read'),
    path('notifications/<int:notification_id>/', view_notification, name='view_notification'),
    path('logout/', views.logout_view, name='logout'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('change-password/', views.change_password, name='change_password'),
    path('forgot-password/', views.forgot_password, name='forgot_password'),
    path('chatbot/ask/', views.chatbot_response, name='chatbot_response'),
    
    # Developer
    path('developer/', views.developer_dashboard, name='developer_dashboard'),
    path('developer/users/', views.dev_users, name='dev_users'),
    path('developer/config/', views.dev_config, name='dev_config'),
    path('developer/departments/', views.dev_departments, name='dev_departments'),
    
    # Dean
    path('dean/', views_dean.dean_dashboard, name='dean_dashboard'),
    path('dean/users/', views_dean.manage_users, name='manage_users'),
    path('dean/users/<int:user_id>/edit/', views_dean.edit_user_admin, name='edit_user_admin'),
    path('dean/levels/', views_dean.manage_levels, name='manage_levels'),
    path('dean/classes/', views_dean.manage_classes, name='manage_classes'),
    path('dean/register/', views_dean.register_student, name='register_student'),
    path('dean/register/template/', views_dean.download_student_template, name='download_student_template'),
    path('dean/register/bulk/', views_dean.bulk_register_students, name='bulk_register_students'),
    path('dean/students/', views_dean.student_list, name='student_list'),
    path('dean/staff/', views_dean.manage_staff, name='manage_staff'),
    path('dean/academic-config/', views_dean.academic_config, name='academic_config'),
    path('dean/shift-management/', views_dean.shift_management, name='shift_management'),
    path('dean/courses/', views_dean.manage_courses, name='manage_courses'),
    path('dean/sessions/', views_dean.manage_sessions, name='manage_sessions'),
    path('dean/exams/', views_dean.manage_exams, name='manage_exams'),
    path('dean/exam-config/', views_dean.dean_exam_config, name='dean_exam_config'),
    path('dean/attendance/', views_dean.dean_attendance, name='dean_attendance'),
    path('dean/attendance/missed/', views_dean.dean_missed_attendance, name='dean_missed_attendance'),
    path('dean/attendance/edit/<int:session_id>/<str:date_str>/', views_dean.dean_edit_attendance, name='dean_edit_attendance'),
    path('dean/attendance/unlock/<int:session_id>/<str:date_str>/', views_dean.dean_unlock_attendance, name='dean_unlock_attendance'),
    path('dean/attendance/permit-late/<int:session_id>/<str:date_str>/', views_dean.dean_permit_late, name='dean_permit_late'),
    path('dean/attendance/deny-late/<int:session_id>/<str:date_str>/', views_dean.dean_deny_late, name='dean_deny_late'),
    path('dean/attendance/lock/<int:att_session_id>/', views_dean.dean_lock_attendance, name='dean_lock_attendance'),
    path('attendance/scan/', views_dean.mark_attendance_scan, name='mark_attendance_scan'),
    path('dean/staff-attendance/', views_dean.dean_staff_attendance, name='dean_staff_attendance'),
    path('dean/lookup-student/', views_dean.lookup_student, name='lookup_student'),
    path('dean/attendance/freeze-global/', views_dean.dean_toggle_global_freeze, name='dean_toggle_global_freeze'),
    path('dean/assessments/', views_dean.dean_assessment_list, name='dean_assessment_list'),
    path('dean/graduates/', views_dean.manage_graduates, name='manage_graduates'),
    path('dean/courses/outline/<int:course_id>/', views_dean.view_course_outline_dean, name='view_course_outline_dean'),
    path('dean/announcements/', views_dean.send_notification, name='send_notification'),
    path('dean/assistant-permissions/', views_dean.manage_assistant_permissions, name='manage_assistant_permissions'),
    
    # Teacher
    path('teacher/', views_teacher.teacher_dashboard, name='teacher_dashboard'),
    path('teacher/schedule/', views_teacher.teacher_schedule, name='teacher_schedule'),
    path('teacher/courses/', views_teacher.teacher_courses, name='teacher_courses'),
    path('teacher/attendance/<int:session_id>/<str:date_str>/', views_teacher.take_attendance, name='take_attendance'),
    path('teacher/assessments/', views_teacher.manage_assessments, name='manage_assessments'),
    path('teacher/assessments/<int:assessment_id>/grades/', views_teacher.enter_grades, name='enter_grades'),
    path('teacher/assessments/<int:assessment_id>/submissions/', views_teacher.view_submissions, name='view_submissions'),
    path('teacher/class-grades/<int:course_id>/<int:classroom_id>/', views_teacher.view_class_grades, name='view_class_grades'),
    path('teacher/outlines/', views_teacher.manage_outlines, name='manage_outlines'),
    path('teacher/outlines/<int:course_id>/edit/', views_teacher.edit_outline, name='edit_outline'),
    path('teacher/attendance/request-unlock/<int:session_id>/<str:date_str>/', views_teacher.teacher_request_unlock, name='teacher_request_unlock'),
    path('teacher/course-review/', views_teacher.teacher_course_review, name='teacher_course_review'),
    path('staff/attendance/', views_teacher.staff_mark_attendance, name='staff_mark_attendance'),
    path('staff/my-attendance/', views_teacher.staff_my_attendance, name='staff_my_attendance'),
    
    # Assistance Dean
    path('assistance-dean/', views_assistance_dean.assistance_dean_dashboard, name='assistance_dean_dashboard'),
    
    # Holiday
    path('holiday/', views.holiday_page, name='holiday_page'),
    
    # Student
    path('student/', views_student.student_dashboard, name='student_dashboard'),
    path('student/courses/', views_student.my_courses, name='my_courses'),
    path('student/schedule/', views_student.my_schedule, name='my_schedule'),
    path('student/my-exams/', views_student.student_exams, name='my_exams'),
    path('student/attendance/', views_student.my_attendance, name='my_attendance'),
    path('student/grades/', views_student.my_grades, name='my_grades'),
    path('student/assessments/', views_student.my_assessments, name='my_assessments'),
    path('student/assessments/<int:assessment_id>/submit/', views_student.submit_assessment, name='submit_assessment'),
    path('student/segmented-assessments/', views_student.segmented_assessments, name='segmented_assessments'),
    path('student/segmented-assessments/<int:course_id>/', views_student.course_segmented_details, name='course_segmented_details'),
    path('student/courses/<int:course_id>/outline/', views_student.view_course_outline, name='view_course_outline'),
    path('student/search-student/', views_student.search_student_ajax, name='search_student_ajax'),
    path('student/shift-selection/', views_student.shift_selection, name='shift_selection'),
]
