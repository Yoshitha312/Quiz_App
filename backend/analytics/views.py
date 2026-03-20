from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import permissions
from django.shortcuts import get_object_or_404
from django.db.models import Avg, Count, Max, Min, Sum
from django.contrib.auth import get_user_model

from quizzes.models import Quiz, QuizAttempt
from core.permissions import IsAdminUser
from .models import QuizAnalytics

User = get_user_model()


class UserDashboardView(APIView):
    """Personal performance dashboard for the logged-in user."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        user = request.user
        attempts = QuizAttempt.objects.filter(user=user)
        completed = attempts.filter(status='completed')

        stats = completed.aggregate(
            avg_score=Avg('percentage'),
            best_score=Max('percentage'),
            total_time=Sum('time_taken_seconds'),
        )

        # Topic breakdown
        topic_stats = (
            completed
            .values('quiz__topic')
            .annotate(
                count=Count('id'),
                avg=Avg('percentage'),
                passed=Count('id', filter=__import__('django.db.models', fromlist=['Q']).Q(passed=True))
            )
            .order_by('-count')[:5]
        )

        # Recent attempts
        recent = attempts.select_related('quiz').order_by('-started_at')[:5]
        recent_data = [
            {
                'quiz_title': a.quiz.title,
                'topic': a.quiz.topic,
                'status': a.status,
                'percentage': a.percentage,
                'passed': a.passed,
                'date': a.started_at
            }
            for a in recent
        ]

        return Response({
            'success': True,
            'data': {
                'summary': {
                    'total_attempts': attempts.count(),
                    'completed': completed.count(),
                    'passed': completed.filter(passed=True).count(),
                    'failed': completed.filter(passed=False).count(),
                    'average_score': round(stats['avg_score'] or 0, 2),
                    'best_score': round(stats['best_score'] or 0, 2),
                    'total_time_minutes': round((stats['total_time'] or 0) / 60, 1),
                },
                'topic_breakdown': [
                    {
                        'topic': t['quiz__topic'],
                        'attempts': t['count'],
                        'average_score': round(t['avg'] or 0, 2),
                        'passed': t['passed']
                    }
                    for t in topic_stats
                ],
                'recent_attempts': recent_data,
            }
        })


class QuizAnalyticsView(APIView):
    """Analytics for a specific quiz (creator or admin)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, quiz_id):
        quiz = get_object_or_404(Quiz, id=quiz_id)

        if not request.user.is_staff and quiz.created_by != request.user:
            return Response({'success': False, 'message': 'Permission denied.'}, status=403)

        analytics, _ = QuizAnalytics.objects.get_or_create(quiz=quiz)
        analytics.refresh_from_attempts()

        # Score distribution buckets
        completed = QuizAttempt.objects.filter(quiz=quiz, status='completed')
        distribution = {'0-20': 0, '21-40': 0, '41-60': 0, '61-80': 0, '81-100': 0}
        for attempt in completed:
            pct = attempt.percentage or 0
            if pct <= 20:
                distribution['0-20'] += 1
            elif pct <= 40:
                distribution['21-40'] += 1
            elif pct <= 60:
                distribution['41-60'] += 1
            elif pct <= 80:
                distribution['61-80'] += 1
            else:
                distribution['81-100'] += 1

        return Response({
            'success': True,
            'data': {
                'quiz_id': quiz.id,
                'quiz_title': quiz.title,
                'total_attempts': analytics.total_attempts,
                'completed_attempts': analytics.completed_attempts,
                'completion_rate': analytics.completion_rate,
                'pass_rate': analytics.pass_rate,
                'pass_count': analytics.pass_count,
                'fail_count': analytics.fail_count,
                'average_score': round(analytics.average_score, 2),
                'highest_score': round(analytics.highest_score, 2),
                'lowest_score': round(analytics.lowest_score, 2),
                'average_time_minutes': round(analytics.average_time_seconds / 60, 1),
                'score_distribution': distribution,
            }
        })


class AdminDashboardView(APIView):
    """Platform-wide admin analytics."""
    permission_classes = [IsAdminUser]

    def get(self, request):
        total_users = User.objects.count()
        total_quizzes = Quiz.objects.count()
        total_attempts = QuizAttempt.objects.count()
        completed_attempts = QuizAttempt.objects.filter(status='completed').count()

        stats = QuizAttempt.objects.filter(status='completed').aggregate(
            avg_score=Avg('percentage'),
            pass_count=Count('id', filter=__import__('django.db.models', fromlist=['Q']).Q(passed=True))
        )

        # Most popular quizzes
        popular = (
            Quiz.objects.annotate(attempt_count=Count('attempts'))
            .order_by('-attempt_count')[:5]
        )

        # Top performers
        from django.db.models import Q
        top_users = (
            User.objects.annotate(
                completed=Count('quiz_attempts', filter=Q(quiz_attempts__status='completed')),
                avg_score=Avg('quiz_attempts__percentage', filter=Q(quiz_attempts__status='completed'))
            )
            .filter(completed__gt=0)
            .order_by('-avg_score')[:5]
        )

        return Response({
            'success': True,
            'data': {
                'overview': {
                    'total_users': total_users,
                    'total_quizzes': total_quizzes,
                    'total_attempts': total_attempts,
                    'completed_attempts': completed_attempts,
                    'platform_avg_score': round(stats['avg_score'] or 0, 2),
                    'platform_pass_rate': round(
                        (stats['pass_count'] or 0) / completed_attempts * 100
                        if completed_attempts else 0, 2
                    ),
                },
                'popular_quizzes': [
                    {'id': q.id, 'title': q.title, 'topic': q.topic, 'attempts': q.attempt_count}
                    for q in popular
                ],
                'top_performers': [
                    {
                        'username': u.username,
                        'email': u.email,
                        'completed_quizzes': u.completed,
                        'average_score': round(u.avg_score or 0, 2)
                    }
                    for u in top_users
                ],
                'difficulty_breakdown': list(
                    Quiz.objects.values('difficulty').annotate(count=Count('id'))
                ),
            }
        })


class LeaderboardView(APIView):
    """Public leaderboard."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from django.db.models import Q
        topic = request.query_params.get('topic')
        quiz_id = request.query_params.get('quiz_id')

        qs = QuizAttempt.objects.filter(status='completed')
        if topic:
            qs = qs.filter(quiz__topic__iexact=topic)
        if quiz_id:
            qs = qs.filter(quiz_id=quiz_id)

        top = (
            qs.values('user__username', 'user__email')
            .annotate(
                best=Max('percentage'),
                attempts=Count('id'),
                avg=Avg('percentage')
            )
            .order_by('-best')[:20]
        )

        return Response({
            'success': True,
            'data': [
                {
                    'rank': i + 1,
                    'username': entry['user__username'],
                    'best_score': round(entry['best'], 2),
                    'average_score': round(entry['avg'], 2),
                    'attempts': entry['attempts'],
                }
                for i, entry in enumerate(top)
            ]
        })
