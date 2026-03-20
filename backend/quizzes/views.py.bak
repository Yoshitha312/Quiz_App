from rest_framework import generics, status, permissions, filters
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.decorators import action
from rest_framework.viewsets import ModelViewSet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.db import transaction
from django_filters.rest_framework import DjangoFilterBackend
from django.core.cache import cache

from core.permissions import IsOwnerOrAdmin, IsAdminUser
from .models import Quiz, Question, QuizAttempt, UserAnswer, QuizGenerationRequest
from .serializers import (
    QuizListSerializer, QuizDetailSerializer, QuizCreateSerializer,
    QuestionCreateSerializer, QuestionSerializer,
    AttemptListSerializer, AttemptResultSerializer,
    SubmitAnswerSerializer, QuizGenerationRequestSerializer
)
from .ai_service import get_ai_service, AIQuizGenerationError
import logging

logger = logging.getLogger(__name__)


class QuizViewSet(ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['difficulty', 'status', 'is_ai_generated']
    search_fields = ['title', 'topic', 'description']
    ordering_fields = ['created_at', 'title', 'difficulty']

    def get_queryset(self):
        user = self.request.user
        if user.is_staff:
            return Quiz.objects.all().select_related('created_by')
        if self.action in ('list', 'retrieve'):
            return Quiz.objects.filter(status='published').select_related('created_by')
        return Quiz.objects.filter(created_by=user).select_related('created_by')

    def get_serializer_class(self):
        if self.action == 'list':
            return QuizListSerializer
        if self.action in ('create', 'update', 'partial_update'):
            return QuizCreateSerializer
        return QuizDetailSerializer

    def get_permissions(self):
        if self.action in ('update', 'partial_update', 'destroy'):
            return [permissions.IsAuthenticated(), IsOwnerOrAdmin()]
        return [permissions.IsAuthenticated()]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        quiz = serializer.save()
        return Response({
            'success': True,
            'message': 'Quiz created successfully.',
            'data': QuizDetailSerializer(quiz).data
        }, status=status.HTTP_201_CREATED)

    def list(self, request, *args, **kwargs):
        # Cache public quiz list for 5 minutes
        cache_key = f"quiz_list_{request.query_params.urlencode()}"
        cached = cache.get(cache_key)
        if cached:
            return Response(cached)
        response = super().list(request, *args, **kwargs)
        cache.set(cache_key, response.data, 300)
        return response

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        instance.delete()
        cache.delete_pattern("quiz_list_*")
        return Response({'success': True, 'message': 'Quiz deleted.'}, status=204)


class QuizQuestionsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, quiz_id):
        quiz = get_object_or_404(Quiz, id=quiz_id)
        questions = quiz.questions.prefetch_related('options').order_by('order')
        return Response({
            'success': True,
            'data': QuestionSerializer(questions, many=True).data
        })

    def post(self, request, quiz_id):
        quiz = get_object_or_404(Quiz, id=quiz_id, created_by=request.user)
        serializer = QuestionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        question = serializer.save(quiz=quiz)
        cache.delete_pattern("quiz_list_*")
        return Response({
            'success': True,
            'message': 'Question added.',
            'data': QuestionSerializer(question).data
        }, status=201)


class QuizAttemptView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, quiz_id):
        """Start a quiz attempt."""
        quiz = get_object_or_404(Quiz, id=quiz_id, status='published')

        # Check for existing in-progress attempt
        existing = QuizAttempt.objects.filter(
            user=request.user, quiz=quiz, status='in_progress'
        ).first()

        if existing:
            return Response({
                'success': True,
                'message': 'Resuming existing attempt.',
                'data': {'attempt_id': existing.id, 'started_at': existing.started_at}
            })

        attempt = QuizAttempt.objects.create(user=request.user, quiz=quiz)
        return Response({
            'success': True,
            'message': 'Quiz started.',
            'data': {
                'attempt_id': attempt.id,
                'quiz_id': quiz.id,
                'title': quiz.title,
                'time_limit_minutes': quiz.time_limit_minutes,
                'question_count': quiz.question_count,
                'started_at': attempt.started_at
            }
        }, status=201)


class SubmitAnswerView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, attempt_id):
        """Submit or update an answer for a question."""
        attempt = get_object_or_404(QuizAttempt, id=attempt_id, user=request.user, status='in_progress')
        serializer = SubmitAnswerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        question = get_object_or_404(attempt.quiz.questions, id=serializer.validated_data['question_id'])
        selected_option_id = serializer.validated_data.get('selected_option_id')

        answer_data = {
            'attempt': attempt,
            'question': question,
            'text_answer': serializer.validated_data.get('text_answer', '')
        }

        if selected_option_id:
            from .models import QuestionOption
            option = get_object_or_404(QuestionOption, id=selected_option_id, question=question)
            answer_data['selected_option'] = option

        answer, created = UserAnswer.objects.update_or_create(
            attempt=attempt,
            question=question,
            defaults={k: v for k, v in answer_data.items() if k not in ('attempt', 'question')}
        )

        return Response({
            'success': True,
            'message': 'Answer saved.',
            'data': {'question_id': question.id, 'is_correct': answer.is_correct}
        })


class CompleteAttemptView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, attempt_id):
        """Complete the quiz attempt and calculate results."""
        attempt = get_object_or_404(QuizAttempt, id=attempt_id, user=request.user, status='in_progress')

        with transaction.atomic():
            attempt.calculate_results()
            # Update user profile stats
            try:
                profile = request.user.profile
                profile.update_stats(attempt.percentage)
                profile.last_activity = timezone.now()
                profile.save()
            except Exception as e:
                logger.warning(f"Could not update user profile stats: {e}")

        return Response({
            'success': True,
            'message': 'Quiz completed!',
            'data': AttemptResultSerializer(attempt).data
        })


class AttemptDetailView(generics.RetrieveAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = AttemptResultSerializer

    def get_queryset(self):
        if self.request.user.is_staff:
            return QuizAttempt.objects.all()
        return QuizAttempt.objects.filter(user=self.request.user)


class UserAttemptHistoryView(generics.ListAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = AttemptListSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['status', 'passed']
    ordering_fields = ['started_at', 'percentage']

    def get_queryset(self):
        return QuizAttempt.objects.filter(
            user=self.request.user
        ).select_related('quiz').order_by('-started_at')


class GenerateQuizView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        """Generate a quiz using AI."""
        serializer = QuizGenerationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        gen_request = QuizGenerationRequest.objects.create(
            user=request.user,
            **serializer.validated_data
        )

        try:
            gen_request.status = 'processing'
            gen_request.save()

            ai_service = get_ai_service()
            questions_data = ai_service.generate_quiz_questions(
                topic=gen_request.topic,
                num_questions=gen_request.num_questions,
                difficulty=gen_request.difficulty,
                additional_instructions=gen_request.additional_instructions
            )

            with transaction.atomic():
                quiz = Quiz.objects.create(
                    title=f"AI Quiz: {gen_request.topic.title()}",
                    description=f"AI-generated quiz about {gen_request.topic}",
                    topic=gen_request.topic,
                    difficulty=gen_request.difficulty,
                    created_by=request.user,
                    is_ai_generated=True,
                    status='published'
                )

                for i, q_data in enumerate(questions_data):
                    question = Question.objects.create(
                        quiz=quiz,
                        question_text=q_data['question'],
                        explanation=q_data.get('explanation', ''),
                        order=i + 1
                    )
                    for j, opt in enumerate(q_data['options']):
                        from .models import QuestionOption
                        QuestionOption.objects.create(
                            question=question,
                            option_text=opt['text'],
                            is_correct=opt.get('is_correct', False),
                            order=j
                        )

                gen_request.status = 'completed'
                gen_request.generated_quiz = quiz
                gen_request.completed_at = timezone.now()
                gen_request.save()

            return Response({
                'success': True,
                'message': f'Quiz generated with {len(questions_data)} questions!',
                'data': {
                    'request_id': gen_request.id,
                    'quiz_id': quiz.id,
                    'quiz_title': quiz.title,
                    'question_count': len(questions_data)
                }
            }, status=201)

        except AIQuizGenerationError as e:
            gen_request.status = 'failed'
            gen_request.error_message = str(e)
            gen_request.save()
            return Response({
                'success': False,
                'message': str(e)
            }, status=503)
        except Exception as e:
            logger.exception("Unexpected error during quiz generation")
            gen_request.status = 'failed'
            gen_request.error_message = str(e)
            gen_request.save()
            return Response({
                'success': False,
                'message': 'An unexpected error occurred.'
            }, status=500)


class GenerationRequestListView(generics.ListAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = QuizGenerationRequestSerializer

    def get_queryset(self):
        return QuizGenerationRequest.objects.filter(user=self.request.user).order_by('-created_at')


class AdminQuizListView(generics.ListAPIView):
    permission_classes = [IsAdminUser]
    serializer_class = QuizListSerializer
    queryset = Quiz.objects.all().select_related('created_by')
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['difficulty', 'status', 'is_ai_generated']
    search_fields = ['title', 'topic']
