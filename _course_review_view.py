

@login_required
@teacher_required
def teacher_course_review(request):
    """Course-level performance analytics for a teacher's own courses/classrooms."""
    from django.db.models import Sum

    sessions = DailySession.objects.filter(teacher=request.user).select_related('course', 'classroom').order_by('course__name')
    seen = set()
    combos = []
    for s in sessions:
        key = (s.course_id, s.classroom_id)
        if key not in seen:
            seen.add(key)
            combos.append({'course': s.course, 'classroom': s.classroom})

    selected_course_id = request.GET.get('course_id')
    selected_classroom_id = request.GET.get('classroom_id')
    course_review = None

    if selected_course_id and selected_classroom_id:
        try:
            selected_course = Course.objects.get(id=selected_course_id)
            selected_classroom = Classroom.objects.get(id=selected_classroom_id)
        except (Course.DoesNotExist, Classroom.DoesNotExist):
            selected_course = selected_classroom = None

        if selected_course and selected_classroom:
            if DailySession.objects.filter(teacher=request.user, course=selected_course, classroom=selected_classroom).exists():
                assessments = AssessmentSegment.objects.filter(
                    course=selected_course,
                    classroom=selected_classroom,
                    teacher=request.user
                )
                total_max = sum(a.max_marks for a in assessments)
                passing_threshold = total_max / 2 if total_max > 0 else 0

                students = StudentProfile.objects.filter(classroom=selected_classroom, is_graduated=False).select_related('user')

                student_totals = []
                for student in students:
                    earned = Grade.objects.filter(
                        student=student,
                        assessment__in=assessments
                    ).aggregate(total=Sum('score'))['total'] or 0
                    student_totals.append({
                        'student': student,
                        'earned': float(earned),
                        'percentage': round(float(earned) / total_max * 100, 1) if total_max > 0 else 0,
                    })

                student_totals.sort(key=lambda x: x['earned'], reverse=True)

                total_students = len(student_totals)
                passed = [s for s in student_totals if s['earned'] >= passing_threshold]
                failed = [s for s in student_totals if s['earned'] < passing_threshold]
                avg_score = round(sum(s['earned'] for s in student_totals) / total_students, 1) if total_students > 0 else 0
                avg_percentage = round(avg_score / total_max * 100, 1) if total_max > 0 else 0

                course_review = {
                    'course': selected_course,
                    'classroom': selected_classroom,
                    'total_max': total_max,
                    'passing_threshold': passing_threshold,
                    'total_students': total_students,
                    'passed_count': len(passed),
                    'failed_count': len(failed),
                    'avg_score': avg_score,
                    'avg_percentage': avg_percentage,
                    'top10': student_totals[:10],
                    'failed_students': failed,
                    'assessment_count': assessments.count(),
                }

    return render(request, 'demo/teacher_course_review.html', {
        'combos': combos,
        'course_review': course_review,
        'selected_course_id': selected_course_id,
        'selected_classroom_id': selected_classroom_id,
    })
